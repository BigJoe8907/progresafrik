# -*- coding: utf-8 -*-
"""Atténuation d'imposition des rémunérations exceptionnelles.

CGI 2025, article 126-3 : « il est calculé un impôt sur le salaire moyen
des douze (12) derniers mois précédant le versement des rémunérations
exceptionnelles [...] ; il est multiplié cet impôt moyen par le rapport
entre le total des rémunérations perçues au cours du mois [...] et le
salaire moyen. Les rémunérations exceptionnelles du paragraphe 2 point a
bénéficient d'un abattement de 25%. »
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestArticle126(BeninPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Sans abattement ni déduction : on isole la mécanique de l'article 126.
        cls.company.write({
            'bj_its_allowance_rate': 0.0,
            'bj_its_deduct_cnss': False,
        })
        cls.employee.salaire_base_categoriel = 350000.0

    # ------------------------------------------------------------------
    # Déclenchement
    # ------------------------------------------------------------------
    def test_ordinary_payslip_uses_the_scale(self):
        """Sans rémunération exceptionnelle, rien ne change."""
        slip = self._new_payslip()
        self.assertFalse(slip._bj_is_exceptional())
        expected = self.company._bj_compute_its(slip._bj_its_base())
        self.assertAlmostEqual(slip.its_tax_amount, expected, delta=10.0)

    def test_a_rupture_indemnity_triggers_the_relief(self):
        slip = self._new_payslip()
        slip.bj_indemnite_preavis = 100000.0
        self.assertTrue(slip._bj_is_exceptional())

    def test_a_13th_month_run_triggers_the_relief(self):
        run = self.env['hr.payslip.run'].create({
            'name': 'Lot 13ème mois',
            'date_start': '2026-12-01', 'date_end': '2026-12-31',
            'is_13th_month': True,
        })
        slip = self._new_payslip(date_from='2026-12-01', date_to='2026-12-31')
        slip.payslip_run_id = run
        self.assertTrue(slip._bj_is_exceptional())

    # ------------------------------------------------------------------
    # Le calcul
    # ------------------------------------------------------------------
    def test_relief_is_lighter_than_the_direct_scale(self):
        """Tout l'objet de l'article : ne pas frapper au taux marginal.

        350 000 de salaire et 350 000 de 13ème mois. Le barème direct sur
        700 000 donnerait 131 500 ; l'atténuation donne l'impôt de 350 000
        multiplié par deux, soit 86 000.
        """
        slip = self._new_payslip()
        slip.bj_indemnite_preavis = 350000.0
        slip.invalidate_recordset()

        attenue = slip._bj_its_article_126()
        direct = self.company._bj_compute_its(slip._bj_its_base())
        self.assertIsNotNone(attenue)
        self.assertLess(attenue, direct)
        self.assertAlmostEqual(attenue, 2 * self.company._bj_compute_its(350000.0), delta=50.0)

    def test_the_25_percent_abatement_applies_to_2a_only(self):
        """Fin de carrière et départ volontaire sont abattus ; pas le préavis."""
        base = self._new_payslip()
        base.bj_indemnite_preavis = 200000.0
        base.invalidate_recordset()
        sans_abattement = base._bj_its_article_126()

        autre = self._new_payslip()
        autre.bj_indemnite_fin_carriere = 200000.0
        autre.invalidate_recordset()
        avec_abattement = autre._bj_its_article_126()

        self.assertLess(avec_abattement, sans_abattement)

    def test_average_uses_the_twelve_previous_payslips(self):
        """Le salaire moyen se prend sur l'historique, pas sur le mois."""
        slip = self._new_payslip()
        moyen = slip._bj_salaire_moyen()
        self.assertGreater(moyen, 0.0)
        # Sans historique, on retombe sur la part ordinaire du mois.
        slip.bj_indemnite_preavis = 500000.0
        slip.invalidate_recordset()
        self.assertAlmostEqual(
            slip._bj_salaire_moyen(),
            slip._bj_its_base() - 500000.0, delta=1.0)

    def test_no_relief_without_a_positive_average(self):
        """Une moyenne nulle ne peut pas servir de diviseur."""
        empty = self.env['hr.employee'].create({
            'name': 'Salarié sans salaire', 'company_id': self.company.id})
        slip = self._new_payslip(employee=empty)
        slip.bj_indemnite_preavis = 0.0
        slip.invalidate_recordset()
        self.assertIsNone(slip._bj_its_article_126())

    def test_indemnities_enter_the_gross(self):
        """Elles sont imposables : c'est leur imposition qui est atténuée."""
        slip = self._new_payslip()
        avant = slip._bj_brut_imposable()
        slip.bj_indemnite_fin_carriere = 120000.0
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_brut_imposable() - avant, 120000.0, places=2)
