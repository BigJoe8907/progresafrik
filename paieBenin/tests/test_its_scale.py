# -*- coding: utf-8 -*-
"""Barème progressif de l'ITS.

Le barème ne dépend d'aucun bulletin : il est testé directement sur la
société, ce qui isole la mécanique de calcul du reste de la paie.
"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestItsScale(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company._bj_ensure_its_brackets()

    # ------------------------------------------------------------------
    # Barème livré : 0 % / 10 % / 15 % / 19 % / 30 %
    # ------------------------------------------------------------------
    def test_default_scale_matches_benin(self):
        """Le barème installé est bien celui en vigueur au Bénin."""
        brackets = self.company._bj_get_its_brackets()
        self.assertEqual(
            [(limit, round(rate, 4)) for limit, rate in brackets],
            [(60000.0, 0.0), (150000.0, 0.10), (250000.0, 0.15),
             (500000.0, 0.19), (float('inf'), 0.30)])

    def test_exempt_bracket(self):
        """Rien n'est dû jusqu'à la limite d'exonération."""
        self.assertEqual(self.company._bj_compute_its(0.0), 0.0)
        self.assertEqual(self.company._bj_compute_its(59999.0), 0.0)
        self.assertEqual(self.company._bj_compute_its(60000.0), 0.0)

    def test_first_taxable_franc(self):
        """Le premier franc au-delà de la limite est taxé à 10 %."""
        self.assertAlmostEqual(self.company._bj_compute_its(60001.0), 0.10, places=2)

    def test_progressive_brackets(self):
        """Chaque tranche ne s'applique qu'à la fraction qui la concerne."""
        cases = [
            (100000.0, 4000.0),     # 40 000 à 10 %
            (150000.0, 9000.0),     # haut de la tranche à 10 %
            (200000.0, 16500.0),    # 9 000 + 50 000 à 15 %
            (250000.0, 24000.0),    # haut de la tranche à 15 %
            (500000.0, 71500.0),    # 24 000 + 250 000 à 19 %
            (1000000.0, 221500.0),  # 71 500 + 500 000 à 30 %
        ]
        for amount, expected in cases:
            with self.subTest(assiette=amount):
                self.assertAlmostEqual(
                    self.company._bj_compute_its(amount), expected, places=2)

    def test_negative_base_is_not_taxed(self):
        """Une assiette négative — mois entièrement absent — ne produit pas d'impôt."""
        self.assertEqual(self.company._bj_compute_its(-50000.0), 0.0)

    # ------------------------------------------------------------------
    # Paramétrage
    # ------------------------------------------------------------------
    def test_scale_is_editable(self):
        """Modifier une tranche change l'impôt : le barème n'est plus figé."""
        before = self.company._bj_compute_its(100000.0)
        bracket = self.company.bj_its_bracket_ids.filtered(
            lambda b: b.upper_bound == 150000.0)
        bracket.rate = 20.0
        self.company.invalidate_recordset(['bj_its_bracket_ids'])
        after = self.company._bj_compute_its(100000.0)
        self.assertEqual(before, 4000.0)
        self.assertEqual(after, 8000.0)

    def test_falls_back_when_no_bracket(self):
        """Sans barème en base, on retombe sur les valeurs par défaut.

        Un barème vide renverrait un impôt nul pour tout le monde, ce qui
        passerait totalement inaperçu.
        """
        self.company.bj_its_bracket_ids.unlink()
        self.assertAlmostEqual(
            self.company._bj_compute_its(100000.0), 4000.0, places=2)

    def test_rate_out_of_range_refused(self):
        with self.assertRaises(ValidationError):
            self.env['bj.its.bracket'].create({
                'company_id': self.company.id,
                'upper_bound': 700000.0,
                'rate': 150.0,
            })

    def test_non_terminal_bracket_needs_upper_bound(self):
        with self.assertRaises(ValidationError):
            self.env['bj.its.bracket'].create({
                'company_id': self.company.id,
                'upper_bound': 0.0,
                'rate': 10.0,
                'is_last': False,
            })

    def test_single_terminal_bracket(self):
        """Deux tranches terminales rendraient le barème ambigu."""
        with self.assertRaises(ValidationError):
            self.env['bj.its.bracket'].create({
                'company_id': self.company.id,
                'upper_bound': 0.0,
                'rate': 40.0,
                'is_last': True,
            })

    def test_reset_restores_default_scale(self):
        self.company.bj_its_bracket_ids.unlink()
        self.company._bj_ensure_its_brackets()
        self.assertEqual(len(self.company.bj_its_bracket_ids), 5)
        self.assertAlmostEqual(
            self.company._bj_compute_its(200000.0), 16500.0, places=2)
