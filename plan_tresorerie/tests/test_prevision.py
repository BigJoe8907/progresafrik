# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo.tests import BaseCase, tagged

from ..tools import prevision as calc


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestPrevision(BaseCase):
    """Calculs purs, sur les chiffres du cahier des charges."""

    def test_ventes_du_lundi(self):
        """610, 720, 680, 950, 700, 690, 300, 710 milliers -> 685 000 apres
        retrait des extremes, puis 822 000 avec +20 %."""
        valeurs = [v * 1000 for v in (610, 720, 680, 950, 700, 690, 300, 710)]
        prevu, moyenne, retenues, retirees = calc.prevision_jour(valeurs, 1.0)
        self.assertEqual(moyenne, 685000)
        self.assertEqual(sorted(retirees), [300000, 950000])
        prevu, *__ = calc.prevision_jour(valeurs, 1.2)
        self.assertAlmostEqual(prevu, 822000)

    def test_observations_semaines_completes_et_exclusions(self):
        lundi = date(2026, 12, 21)
        ventes = {lundi - timedelta(weeks=i): 1000.0 * i for i in range(0, 30)}
        ventes[lundi - timedelta(weeks=3)] = 0.0  # jour sans vente
        exclus = {lundi - timedelta(weeks=2)}      # date atypique
        obs = calc.observations_comparables(lundi, ventes, exclus, 8, 26)
        dates = [d for d, __ in obs]
        self.assertEqual(len(obs), 8)
        # La semaine en cours n'est pas une semaine complete.
        self.assertNotIn(lundi, dates)
        # Date atypique et jour sans vente remplaces par des semaines plus
        # anciennes.
        self.assertNotIn(lundi - timedelta(weeks=2), dates)
        self.assertNotIn(lundi - timedelta(weeks=3), dates)
        self.assertEqual(dates[-1], lundi - timedelta(weeks=10))

    def test_historique_insuffisant(self):
        lundi = date(2026, 12, 21)
        ventes = {lundi - timedelta(weeks=i): 500.0 for i in range(1, 4)}
        obs = calc.observations_comparables(lundi, ventes, set(), 8, 26)
        self.assertEqual(len(obs), 3)

    def test_ventilation_exacte(self):
        parts = calc.ventiler(822000, {'caisse': 70, 'momo': 25, 'moov': 5})
        self.assertEqual(sum(parts.values()), 822000)
        self.assertEqual(parts['caisse'], 575400)

    def test_avances_imputees_une_seule_fois(self):
        lignes = [
            {'cle': 1, 'partenaire': 7, 'montant': 500.0,
             'echeance': date(2026, 1, 1)},
            {'cle': 2, 'partenaire': 7, 'montant': 300.0,
             'echeance': date(2026, 2, 1)},
            {'cle': 3, 'partenaire': 7, 'montant': -600.0,
             'echeance': date(2026, 1, 5)},
        ]
        restes, avances = calc.imputer_avances(lignes)
        self.assertEqual(restes, {1: 0.0, 2: 200.0})
        self.assertEqual(avances, {7: 600.0})
