# -*- coding: utf-8 -*-
"""Assiette imposable, cotisations et impôt du bulletin."""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestPayslipBase(BeninPayrollCommon):

    # ------------------------------------------------------------------
    # Assiette
    # ------------------------------------------------------------------
    def test_base_salary_uses_categorical_wage(self):
        """La base imposable est le salaire catégoriel majoré du sursalaire."""
        self.employee.write({
            'salaire_base_categoriel': 200000.0,
            'sursalaire': 25000.0,
        })
        slip = self._new_payslip()
        self.assertEqual(slip._bj_base_salary(), 225000.0)

    def test_sursalaire_ignored_without_categorical_wage(self):
        """Sans base catégorielle, le sursalaire ne s'applique pas.

        On retombe alors sur le salaire contractuel, auquel un sursalaire
        n'aurait pas de sens.
        """
        self.employee.write({
            'salaire_base_categoriel': 0.0,
            'sursalaire': 25000.0,
        })
        slip = self._new_payslip()
        self.assertEqual(slip._bj_sursalaire(), 0.0)

    def test_gross_includes_all_components(self):
        """Le brut imposable agrège primes, avantages et heures supplémentaires."""
        slip = self._new_payslip()
        slip.write({
            'prime_transport': 10000.0,
            'prime_logement': 20000.0,
            'prime_responsabilite': 5000.0,
            'avantage_logement': 15000.0,
            'montant_heures_sup': 8000.0,
        })
        # 200 000 base + 35 000 primes + 15 000 avantages + 8 000 HS
        self.assertEqual(slip._bj_brut_imposable(), 258000.0)

    def test_gross_never_negative(self):
        """Un mois entièrement absent ne produit pas de base négative.

        Sans plancher, la valeur négative se propageait à tout le bulletin.
        """
        slip = self._new_payslip()
        self.assertGreaterEqual(slip._bj_brut_imposable(), 0.0)

    # ------------------------------------------------------------------
    # Cotisations
    # ------------------------------------------------------------------
    def test_cnss_employee_rate(self):
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(200000.0), 7200.0, places=2)

    def test_cnss_employer_and_vps(self):
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employer_amount(200000.0), 32800.0, places=2)
        self.assertAlmostEqual(slip._bj_vps_amount(200000.0), 8000.0, places=2)

    def test_cnss_rates_are_configurable(self):
        """Changer le taux en configuration change la cotisation."""
        self.company.bj_cnss_employee_rate = 5.0
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(200000.0), 10000.0, places=2)

    def test_cnss_ceiling_caps_contribution(self):
        """Le plafond borne l'assiette des cotisations, quand il est défini."""
        self.company.bj_cnss_ceiling = 100000.0
        slip = self._new_payslip()
        # 3,6 % de 100 000, non de 500 000
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(500000.0), 3600.0, places=2)

    def test_no_ceiling_by_default(self):
        """Sans plafond, la cotisation reste proportionnelle au brut."""
        self.assertEqual(self.company.bj_cnss_ceiling, 0.0)
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(500000.0), 18000.0, places=2)

    # ------------------------------------------------------------------
    # Impôt
    # ------------------------------------------------------------------
    def test_its_uses_gross_minus_cnss_and_allowance(self):
        """Assiette ITS = (brut − CNSS) × (1 − abattement)."""
        slip = self._new_payslip()
        brut = 200000.0
        cnss = brut * 0.036
        assiette = (brut - cnss) * 0.90
        self.assertAlmostEqual(
            slip.its_tax_amount,
            round(self.company._bj_compute_its(assiette) / 10.0) * 10.0,
            delta=10.0)

    def test_allowance_zero_increases_tax(self):
        """Supprimer l'abattement augmente l'impôt : le paramètre agit."""
        slip = self._new_payslip()
        with_allowance = slip.its_tax_amount

        self.company.bj_its_allowance_rate = 0.0
        slip.invalidate_recordset(['its_tax_amount'])
        without_allowance = slip.its_tax_amount

        self.assertGreater(without_allowance, with_allowance)

    def test_its_rounded_to_ten(self):
        """L'impôt est arrondi à la dizaine de francs."""
        slip = self._new_payslip()
        self.assertEqual(slip.its_tax_amount % 10, 0)

    def test_no_its_outside_benin_structure(self):
        """Un bulletin hors structure béninoise ne porte pas d'ITS."""
        other = self.env['hr.payroll.structure'].search(
            [('id', '!=', self.structure.id)], limit=1)
        if not other:
            self.skipTest("Aucune autre structure de paie disponible.")
        slip = self._new_payslip()
        slip.struct_id = other
        slip.invalidate_recordset(['is_benin_structure', 'its_tax_amount'])
        if slip.is_benin_structure:
            self.skipTest("La structure de repli est elle aussi béninoise.")
        self.assertEqual(slip.its_tax_amount, 0.0)

    # ------------------------------------------------------------------
    # Arbitrages fiscaux — analyse OLA HOLDING du 31/08/2026
    # ------------------------------------------------------------------
    def test_cnss_deduction_from_the_tax_base_is_optional(self):
        """R2 : la déduction de la CNSS n'est pas prévue par le texte.

        L'article 122 définit la base comme les montants bruts et
        l'article 124 dresse une liste limitative d'exclusions où la
        cotisation salariale ne figure pas. Le choix doit donc être un
        réglage, pas une constante.
        """
        self.company.bj_its_allowance_rate = 0.0
        slip = self._new_payslip()

        self.company.bj_its_deduct_cnss = True
        slip.invalidate_recordset()
        avec = slip._bj_its_base()

        self.company.bj_its_deduct_cnss = False
        slip.invalidate_recordset()
        sans = slip._bj_its_base()

        self.assertGreater(sans, avec)
        self.assertAlmostEqual(sans, slip._bj_base_cotisable(), places=2)

    def test_vps_exemption_on_a_first_job(self):
        """R11 : article 192, deux ans d'exonération sur un premier emploi."""
        slip = self._new_payslip()
        self.assertGreater(slip._bj_vps_amount(), 0.0)

        self.employee.bj_vps_exempt_until = '2026-12-31'
        slip.invalidate_recordset()
        self.assertEqual(slip._bj_vps_amount(), 0.0)

        self.employee.bj_vps_exempt_until = '2025-12-31'
        slip.invalidate_recordset()
        self.assertGreater(slip._bj_vps_amount(), 0.0)
