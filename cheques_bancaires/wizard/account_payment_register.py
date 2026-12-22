# -*- coding: utf-8 -*-
"""Choix du cheque des l'ecran « Enregistrer un paiement ».

C'est le chemin normal depuis une facture : sans cela, il faudrait ouvrir
le paiement genere pour y rattacher le cheque apres coup.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

CODES_CHEQUE = ('check_printing', 'cheque_recu')


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    # Un cheque de portage paie pour le compte d'un tiers, jamais une facture
    # de la societe : il n'est pas propose ici.
    cheque_id = fields.Many2one(
        'cheque.bancaire', string="Cheque",
        domain="['&', ('state', 'in', ('disponible', 'affecte')),"
               " '&', ('sens', '=', cheque_sens),"
               " '&', ('pour_compte_de_id', '=', False),"
               " '|', ('journal_id', '=', False),"
               " ('journal_id', '=', journal_id)]")
    cheque_sens = fields.Char(
        string="Sens du cheque", compute='_compute_cheque_sens')
    afficher_cheque = fields.Boolean(compute='_compute_afficher_cheque')

    @api.depends('payment_type')
    def _compute_cheque_sens(self):
        for wizard in self:
            wizard.cheque_sens = \
                'emis' if wizard.payment_type == 'outbound' else 'recu'

    @api.depends('payment_method_line_id.code')
    def _compute_afficher_cheque(self):
        for wizard in self:
            wizard.afficher_cheque = \
                wizard.payment_method_line_id.code in CODES_CHEQUE

    def _create_payment_vals_from_wizard(self, batch_result):
        vals = super()._create_payment_vals_from_wizard(batch_result)
        if self.cheque_id:
            vals['cheque_id'] = self.cheque_id.id
        return vals

    def _create_payments(self):
        # Un cheque paie une seule fois : si l'assistant s'apprete a generer
        # plusieurs paiements, le rattachement n'a pas de sens et l'erreur
        # remonterait plus loin sous la forme d'une violation de contrainte.
        if self.cheque_id and not self._paiement_unique():
            raise UserError(_(
                "Un cheque ne peut couvrir qu'un seul paiement. Cochez "
                "« Grouper les paiements », ou laissez le cheque vide et "
                "rattachez-le ensuite a chaque paiement."))
        return super()._create_payments()

    def _paiement_unique(self):
        """Reproduit la condition standard qui ne genere qu'un paiement."""
        self.ensure_one()
        batches = self.batches or []
        if len(batches) != 1:
            return False
        return bool(self.group_payment) \
            or len(batches[0]['lines'].move_id) == 1
