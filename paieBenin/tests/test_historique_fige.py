# -*- coding: utf-8 -*-
"""Un bulletin validé porte de l'histoire : elle ne se réécrit pas.

Constaté en production après une mise à jour du module : le champ ITS stocké
des deux bulletins d'août avait été recalculé avec les paramètres du jour et
ne correspondait plus à la ligne imprimée — 6 000 contre 5 568 pour l'un,
43 000 contre 40 606 pour l'autre. Le réglage « déduire la CNSS de la base
ITS » avait changé après le calcul d'août.

Les nets et les écritures n'avaient pas bougé. Mais une déclaration qui lit
ce champ plutôt que la ligne aurait majoré l'annexe de 2 826 F, sans
correspondance avec les retenues réellement opérées sur les salaires. C'est
exactement ce qu'il faut empêcher avant qu'un module de déclaration lise ces
champs.

Ces tests verrouillent la règle : sur un bulletin validé, le champ vaut la
ligne, quoi qu'il arrive aux paramètres. Sur un brouillon, il suit les
paramètres, puisque rien n'a encore été versé ni déclaré.
"""
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestHistoriqueFige(BeninPayrollCommon):

    def _ligne_its(self, slip):
        return sum(abs(ligne.total) for ligne in slip.line_ids
                   if ligne.code == 'ITS')

    def _forcer_recalcul(self, slip):
        """Redemande le calcul du champ stocké, comme le fait une mise à jour."""
        self.env.add_to_compute(slip._fields['its_tax_amount'], slip)

    def test_a_validated_payslip_keeps_the_tax_of_its_line(self):
        """Le paramètre change après coup : la paie historique ne bouge pas."""
        slip = self._new_payslip()
        slip.compute_sheet()
        ligne = self._ligne_its(slip)
        if not ligne:
            self.skipTest("Pas d'ITS sur ce bulletin de test.")
        slip.state = 'done'

        self.company.bj_its_deduct_cnss = not self.company.bj_its_deduct_cnss
        self._forcer_recalcul(slip)

        self.assertAlmostEqual(
            slip.its_tax_amount, ligne, delta=1.0,
            msg="Un changement de paramètre a réécrit l'impôt d'un bulletin "
                "validé : le bulletin remis au salarié et la déclaration ne "
                "diraient plus la même chose.")

    def test_the_stored_tax_matches_the_line_once_validated(self):
        """Le champ vaut la ligne : aucune discordance n'est possible."""
        slip = self._new_payslip()
        slip.compute_sheet()
        slip.state = 'paid'
        self._forcer_recalcul(slip)
        self.assertAlmostEqual(slip.its_tax_amount, self._ligne_its(slip),
                               delta=1.0)

    def test_a_draft_payslip_still_follows_the_parameters(self):
        """Tant que rien n'est versé, le bulletin suit le paramétrage.

        Le gel ne doit pas transformer un brouillon en sarcophage : c'est
        précisément pendant cette phase qu'on corrige un paramètre et qu'on
        recalcule.
        """
        slip = self._new_payslip()
        slip.compute_sheet()
        avant = slip.its_tax_amount
        if not avant:
            self.skipTest("Pas d'ITS sur ce bulletin de test.")

        self.company.bj_its_deduct_cnss = not self.company.bj_its_deduct_cnss
        self._forcer_recalcul(slip)

        self.assertNotAlmostEqual(
            slip.its_tax_amount, avant, delta=1.0,
            msg="Un brouillon doit suivre le paramétrage : sans cela, on ne "
                "pourrait plus corriger une paie avant de la verser.")
