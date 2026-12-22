# -*- coding: utf-8 -*-
"""Cotisation patronale par branche et base cotisable.

Taux CLEISS au 1er janvier 2024 : pension 6,4 % employeur en regard de
3,6 % salarié, prestations familiales 9 %, risques professionnels de 1 à
4 % selon l'activité. Assiette : la totalité des revenus bruts, sans
plafond légal.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestCnssBranches(BeninPayrollCommon):

    # ------------------------------------------------------------------
    # Les trois branches
    # ------------------------------------------------------------------
    def test_shipped_rates_match_the_legal_ones(self):
        self.assertAlmostEqual(self.company.bj_cnss_pension_rate, 6.4, places=2)
        self.assertAlmostEqual(self.company.bj_cnss_family_rate, 9.0, places=2)
        self.assertAlmostEqual(self.company.bj_cnss_atmp_rate, 1.0, places=2)

    def test_total_is_the_sum_of_the_branches(self):
        """Le taux global est calculé : il ne peut pas diverger du détail."""
        self.assertAlmostEqual(
            self.company.bj_cnss_employer_rate, 16.4, places=2)

        self.company.bj_cnss_atmp_rate = 4.0
        self.assertAlmostEqual(
            self.company.bj_cnss_employer_rate, 19.4, places=2,
            msg="Le total n'a pas suivi le taux AT/MP.")

    def test_each_branch_is_computed_on_the_contribution_base(self):
        slip = self._new_payslip()
        base = slip._bj_base_cotisable()
        self.assertAlmostEqual(slip._bj_cnss_pension_amount(), base * 0.064, places=2)
        self.assertAlmostEqual(slip._bj_cnss_family_amount(), base * 0.09, places=2)
        self.assertAlmostEqual(slip._bj_cnss_atmp_amount(), base * 0.01, places=2)

    def test_employer_total_equals_the_three_branches(self):
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_cnss_employer_amount(),
            slip._bj_cnss_pension_amount()
            + slip._bj_cnss_family_amount()
            + slip._bj_cnss_atmp_amount(), places=2)

    def test_global_rule_is_disabled(self):
        """CNSS_P doit rester inactive : sinon l'employeur cotise deux fois."""
        rule = self.env.ref('paieBenin.hr_salary_rule_cnss_p')
        self.assertFalse(rule.active)

    # ------------------------------------------------------------------
    # Indemnité de transport exonérée
    # ------------------------------------------------------------------
    def test_no_exemption_by_default(self):
        """Le réglage livré ne modifie aucun bulletin existant."""
        self.assertEqual(self.company.bj_transport_exempt_ceiling, 0.0)
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        slip.invalidate_recordset()
        self.assertEqual(slip._bj_transport_exonere(), 0.0)
        self.assertAlmostEqual(
            slip._bj_base_cotisable(), slip._bj_brut_imposable(), places=2)

    def test_exemption_reduces_the_base_not_the_gross(self):
        """Le salarié perçoit son indemnité ; seule l'assiette diminue."""
        self.company.bj_transport_exempt_ceiling = 30000.0
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        slip.invalidate_recordset()

        gross = slip._bj_brut_imposable()
        self.assertAlmostEqual(gross, 230000.0, places=2)
        self.assertAlmostEqual(slip._bj_base_cotisable(), 200000.0, places=2)

    def test_exemption_is_capped(self):
        """Au-delà du plafond, l'excédent reste imposable."""
        self.company.bj_transport_exempt_ceiling = 30000.0
        slip = self._new_payslip()
        slip.prime_transport = 50000.0
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_transport_exonere(), 30000.0, places=2)

    def test_contributions_and_tax_follow_the_base(self):
        """CNSS, VPS et ITS reposent tous sur la base cotisable."""
        self.company.bj_transport_exempt_ceiling = 30000.0
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        slip.invalidate_recordset()

        base = slip._bj_base_cotisable()
        self.assertAlmostEqual(
            slip._bj_cnss_employee_amount(), base * 0.036, places=2)
        self.assertAlmostEqual(slip._bj_vps_amount(), base * 0.04, places=2)
        self.assertAlmostEqual(
            slip._bj_its_base(),
            (base - base * 0.036) * 0.90, places=2)

    def test_report_shows_gross_and_base_separately(self):
        """Le bulletin distingue le brut de la base cotisable."""
        self.company.bj_transport_exempt_ceiling = 30000.0
        slip = self._new_payslip()
        slip.prime_transport = 30000.0
        slip.invalidate_recordset()

        totals = slip._bj_totals()
        self.assertGreater(
            slip._bj_brut_imposable(), totals['base_cot'],
            "Le bulletin afficherait un brut égal à la base cotisable.")
