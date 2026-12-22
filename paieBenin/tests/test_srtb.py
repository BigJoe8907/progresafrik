# -*- coding: utf-8 -*-
"""Redevance audiovisuelle SRTB — CGI 2025, article 125-2.

Le texte : « L'impôt résultant de l'application du barème ci-dessus est
majoré d'une redevance au profit de l'office de radiodiffusion et
télévision du Bénin de : mille (1 000) francs CFA sur le salaire du mois
de mars ; trois mille (3 000) francs CFA sur le salaire du mois de juin.
Les personnes dont le montant du revenu imposable n'excède pas la
première tranche du barème de l'impôt sont exonérées du prélèvement de
trois mille (3 000) francs CFA. »
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestSrtb(BeninPayrollCommon):

    def _slip_for(self, month, employee=None):
        last = {3: 31, 6: 30, 1: 31, 7: 31}[month]
        return self._new_payslip(
            employee=employee,
            date_from='2026-%02d-01' % month,
            date_to='2026-%02d-%02d' % (month, last))

    # ------------------------------------------------------------------
    # Les deux prélèvements de l'année
    # ------------------------------------------------------------------
    def test_march_levy(self):
        self.assertEqual(self._slip_for(3)._bj_srtb_amount(), 1000.0)

    def test_june_levy(self):
        self.assertEqual(self._slip_for(6)._bj_srtb_amount(), 3000.0)

    def test_no_levy_the_other_months(self):
        """Ce n'est pas une retenue mensuelle : rien les dix autres mois."""
        for month in (1, 7):
            with self.subTest(mois=month):
                self.assertEqual(self._slip_for(month)._bj_srtb_amount(), 0.0)

    # ------------------------------------------------------------------
    # L'exonération ne porte que sur juin
    # ------------------------------------------------------------------
    def test_low_income_exempt_in_june_only(self):
        """Un petit salaire est exonéré des 3 000 F, pas des 1 000 F.

        La presse résume souvent l'article par « exonéré de la redevance » ;
        le texte n'exonère que du prélèvement de juin.
        """
        small = self.env['hr.employee'].create({
            'name': 'Salarié première tranche',
            'company_id': self.company.id,
            'salaire_base_categoriel': 50000.0,
        })
        first_bracket = self.company._bj_get_its_brackets()[0][0]
        self.assertLessEqual(
            self._slip_for(6, small)._bj_its_base(), first_bracket)

        self.assertEqual(self._slip_for(6, small)._bj_srtb_amount(), 0.0)
        self.assertEqual(self._slip_for(3, small)._bj_srtb_amount(), 1000.0)

    def test_threshold_follows_the_scale(self):
        """Le seuil est la première tranche du barème, pas une constante."""
        slip = self._slip_for(6)
        self.assertEqual(slip._bj_srtb_amount(), 3000.0)

        bracket = self.company.bj_its_bracket_ids.filtered(
            lambda b: b.upper_bound == 60000.0)
        bracket.upper_bound = 900000.0
        self.company.invalidate_recordset(['bj_its_bracket_ids'])

        self.assertEqual(
            self._slip_for(6)._bj_srtb_amount(), 0.0,
            "Le seuil d'exonération n'a pas suivi le barème.")

    # ------------------------------------------------------------------
    # Paramétrage et cas particuliers
    # ------------------------------------------------------------------
    def test_amounts_are_configurable(self):
        self.company.bj_srtb_march_amount = 1500.0
        self.assertEqual(self._slip_for(3)._bj_srtb_amount(), 1500.0)

    def test_levied_once_when_the_gratification_rides_along(self):
        """La gratification ne redouble pas la redevance, et ne l'annule pas.

        Elle était exclue du temps où elle faisait bulletin à part : deux
        bulletins de mars auraient prélevé deux fois. Portée par le bulletin
        du mois, il n'y a qu'un bulletin — donc un seul prélèvement, et il
        reste dû.
        """
        run = self.env['hr.payslip.run'].create({
            'name': 'Paie de mars',
            'date_start': '2026-03-01',
            'date_end': '2026-03-31',
            'is_13th_month': True,
        })
        slip = self._slip_for(3)
        slip.payslip_run_id = run
        self.assertEqual(slip._bj_srtb_amount(),
                         self.company.bj_srtb_march_amount)
