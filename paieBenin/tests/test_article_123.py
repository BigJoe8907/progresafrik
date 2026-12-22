# -*- coding: utf-8 -*-
"""Évaluation forfaitaire des avantages en nature — CGI 2025, article 123.

123-3 : logement et domesticité à 15 % du salaire de base pour les deux
catégories ; électricité 50 000 / 20 000 ; eau 10 000 / 5 000 ; téléphone
15 000 / 5 000 ; nourriture 50 000 / 30 000 ; véhicules 30 000 / 15 000 et
10 000 / 5 000.
123-4 : pour le personnel de maison, ces tarifs sont divisés par deux.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestArticle123(BeninPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company._bj_ensure_avantage_forfaits()

    def _forfait(self, code):
        return self.company.bj_avantage_forfait_ids.filtered(
            lambda f: f.code == code)[:1]

    # ------------------------------------------------------------------
    # Le barème livré
    # ------------------------------------------------------------------
    def test_the_scale_matches_the_article(self):
        self.assertEqual(len(self.company.bj_avantage_forfait_ids), 8)
        for code, cadre, employe in (('electricite', 50000, 20000),
                                     ('eau', 10000, 5000),
                                     ('telephone', 15000, 5000),
                                     ('nourriture', 50000, 30000),
                                     ('vehicule4', 30000, 15000),
                                     ('vehicule2', 10000, 5000)):
            with self.subTest(avantage=code):
                f = self._forfait(code)
                self.assertFalse(f.is_percent)
                self.assertAlmostEqual(f.amount_cadre, cadre, places=2)
                self.assertAlmostEqual(f.amount_employe, employe, places=2)

    def test_housing_is_a_percentage_for_both_categories(self):
        """La ligne du texte couvre les deux colonnes : 15 % dans les deux cas."""
        for code in ('logement', 'domesticite'):
            with self.subTest(avantage=code):
                f = self._forfait(code)
                self.assertTrue(f.is_percent)
                self.assertAlmostEqual(f.percent_rate, 15.0, places=2)
                self.assertAlmostEqual(f._bj_amount(200000.0, 'cadre'), 30000.0, places=2)
                self.assertAlmostEqual(f._bj_amount(200000.0, 'employe'), 30000.0, places=2)

    def test_household_staff_pays_half(self):
        """Article 123-4 : les tarifs sont divisés par deux."""
        f = self._forfait('electricite')
        self.assertAlmostEqual(f._bj_amount(0.0, 'maison'), 10000.0, places=2)
        g = self._forfait('logement')
        self.assertAlmostEqual(g._bj_amount(200000.0, 'maison'), 15000.0, places=2)

    # ------------------------------------------------------------------
    # Application au bulletin
    # ------------------------------------------------------------------
    def test_ticking_a_benefit_feeds_the_gross(self):
        slip = self._new_payslip()
        avant = slip._bj_brut_imposable()

        self.employee.write({'bj_avantage_categorie': 'employe',
                             'bj_av_electricite': True})
        slip.invalidate_recordset()

        self.assertAlmostEqual(slip._bj_avantages_forfaitaires(), 20000.0, places=2)
        self.assertAlmostEqual(slip._bj_brut_imposable() - avant, 20000.0, places=2)

    def test_category_changes_the_amount(self):
        self.employee.bj_av_nourriture = True
        slip = self._new_payslip()

        self.employee.bj_avantage_categorie = 'employe'
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_avantages_forfaitaires(), 30000.0, places=2)

        self.employee.bj_avantage_categorie = 'cadre'
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_avantages_forfaitaires(), 50000.0, places=2)

    def test_the_forfait_supersedes_the_real_value(self):
        """Un avantage ne doit jamais être compté deux fois."""
        slip = self._new_payslip()
        slip.avantage_repas = 99000.0
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_avantages_reels(), 99000.0, places=2)

        self.employee.write({'bj_avantage_categorie': 'employe',
                             'bj_av_nourriture': True})
        slip.invalidate_recordset()
        self.assertEqual(slip._bj_avantages_reels(), 0.0)
        self.assertAlmostEqual(slip._bj_total_avantages(), 30000.0, places=2)

    def test_untouched_real_values_still_count(self):
        """Cocher la nourriture ne fait pas disparaître le logement réel."""
        slip = self._new_payslip()
        slip.avantage_vehicule = 12000.0
        self.employee.bj_av_nourriture = True
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_avantages_reels(), 12000.0, places=2)

    def test_housing_follows_the_base_salary(self):
        self.employee.write({'bj_avantage_categorie': 'cadre',
                             'bj_av_logement': True})
        slip = self._new_payslip()
        self.assertAlmostEqual(
            slip._bj_avantages_forfaitaires(),
            slip._bj_base_salary() * 0.15, places=2)

    def test_scale_is_editable(self):
        """Une loi de finances se traduit par une saisie, pas par du code."""
        self.employee.write({'bj_avantage_categorie': 'employe',
                             'bj_av_eau': True})
        slip = self._new_payslip()
        self.assertAlmostEqual(slip._bj_avantages_forfaitaires(), 5000.0, places=2)

        self._forfait('eau').amount_employe = 8000.0
        self.company.invalidate_recordset(['bj_avantage_forfait_ids'])
        slip.invalidate_recordset()
        self.assertAlmostEqual(slip._bj_avantages_forfaitaires(), 8000.0, places=2)
