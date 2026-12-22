# -*- coding: utf-8 -*-
"""Reprise d'historique : un bulletin déjà payé par l'ancien logiciel ne se
comptabilise pas une seconde fois."""
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestRepriseHistorique(BeninPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls.env['account.journal'].create({
            'name': 'Salaires (test reprise)',
            'code': 'TRPH',
            'type': 'general',
            'company_id': cls.company.id,
        })
        cls.structure.journal_id = cls.journal
        cls.lot = cls.env['hr.payslip.run'].create({
            'name': 'Paie Janvier 2026 (reprise)',
            'date_start': '2026-01-01',
            'date_end': '2026-01-31',
            'company_id': cls.company.id,
            'bj_historique': True,
        })

    def test_flag_follows_batch(self):
        """Un bulletin du lot hérite de la reprise d'historique."""
        slip = self._new_payslip(payslip_run_id=self.lot.id)
        self.assertTrue(slip.bj_historique)
        self.lot.bj_historique = False
        self.assertFalse(slip.bj_historique)

    def test_no_move_for_historical_payslip(self):
        """Valider un bulletin historique ne crée aucune écriture."""
        slip = self._new_payslip(payslip_run_id=self.lot.id)
        slip.write({'state': 'validated'})     # Odoo 19 : « done » devient « validated »
        slip._action_create_account_move()
        self.assertFalse(slip.move_id)

    def test_standalone_payslip_can_be_flagged(self):
        """Un bulletin hors lot se coche à la main et garde sa valeur."""
        slip = self._new_payslip(bj_historique=True)
        self.assertTrue(slip.bj_historique)
        slip.write({'state': 'validated'})     # Odoo 19 : « done » devient « validated »
        slip._action_create_account_move()
        self.assertFalse(slip.move_id)

    def test_batch_entry_refused(self):
        """L'écriture consolidée du lot est refusée pour une reprise."""
        with self.assertRaises(UserError):
            self.lot.action_generate_accounting_entry()

    # ------------------------------------------------------------------
    # Le recalcul
    # ------------------------------------------------------------------
    def test_recalcul_epargne_un_bulletin_historique(self):
        """Le recalcul ne reconstruit pas les lignes d'une reprise.

        Une reprise porte ses montants dans ses LIGNES : les champs du
        bulletin — avance sur salaire, crédit au personnel — sont restés
        vides à l'import. Les recalculer reconstruirait les lignes à partir
        de rien : la retenue disparaît et le net gonfle d'autant.
        """
        # Odoo 18 ne crée les lignes qu'au calcul : on les calcule avant de
        # verser le bulletin dans le lot de reprise, comme le ferait l'import.
        slip = self._new_payslip()
        slip.compute_sheet()
        slip.write({'payslip_run_id': self.lot.id, 'state': 'draft'})
        self.assertTrue(slip.bj_historique)
        ligne = self.env['hr.payslip.line'].search(
            [('slip_id', '=', slip.id)], limit=1)
        self.assertTrue(ligne, "Le bulletin doit porter des lignes.")
        # Un montant qui ne peut venir d'aucun calcul : s'il survit, c'est
        # que la ligne n'a pas été reconstruite.
        ligne.amount = 12345.0

        slip.compute_sheet()

        self.assertTrue(ligne.exists(),
                        "Le recalcul a supprimé les lignes d'une reprise.")
        self.assertAlmostEqual(
            ligne.amount, 12345.0, places=2,
            msg="Le recalcul a réécrit la ligne d'une reprise.")

    def test_le_recalcul_ordinaire_reste_possible(self):
        """La garde ne doit bloquer aucun bulletin normal."""
        slip = self._new_payslip()
        self.assertFalse(slip.bj_historique)
        slip.compute_sheet()
        self.assertTrue(slip.line_ids,
                        "Un bulletin ordinaire doit produire ses lignes.")

    def test_un_lot_mixte_aboutit(self):
        """Un recalcul de masse ne doit pas échouer à cause d'une reprise.

        C'est l'intérêt d'écarter plutôt que de refuser : le lot passe pour
        les bulletins qu'il peut traiter.
        """
        reprise = self._new_payslip(payslip_run_id=self.lot.id)
        ordinaire = self._new_payslip()
        (reprise | ordinaire).compute_sheet()      # ne doit pas lever
        self.assertTrue(ordinaire.line_ids)
