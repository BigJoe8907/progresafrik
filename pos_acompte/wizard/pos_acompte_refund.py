# -*- coding: utf-8 -*-
"""Remboursement d'un acompte non retiré.

Le solde disponible est rendu au client : pour un acompte versé en espèces, une
sortie de caisse est enregistrée sur une session OUVERTE (le tiroir doit être
allégé d'autant à la clôture) et l'écriture solde le compte d'avances clients.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PosAcompteRefund(models.TransientModel):
    _name = 'pos.acompte.refund'
    _description = "Rembourser un acompte"

    acompte_id = fields.Many2one('pos.acompte', string="Acompte", required=True,
                                 readonly=True)
    partner_id = fields.Many2one(related='acompte_id.partner_id', readonly=True)
    amount = fields.Monetary(related='acompte_id.amount_residual',
                             string="Solde à rembourser", readonly=True)
    currency_id = fields.Many2one(related='acompte_id.currency_id')
    payment_method_id = fields.Many2one(related='acompte_id.payment_method_id',
                                        readonly=True)
    is_cash = fields.Boolean(related='acompte_id.payment_method_id.is_cash_count',
                             string="Versé en espèces", readonly=True)
    session_id = fields.Many2one(
        'pos.session', string="Session de caisse",
        domain="[('state', '=', 'opened')]",
        default=lambda self: self._default_session(),
        help="Session sur laquelle la sortie d'espèces est enregistrée.")
    reason = fields.Char(string="Motif", required=True,
                         help="Motif du remboursement, repris sur le "
                              "justificatif et dans le suivi de l'acompte.")

    @api.model
    def _default_session(self):
        acompte = self.env['pos.acompte'].browse(
            self.env.context.get('default_acompte_id'))
        if not acompte.exists():
            return False
        if acompte.session_id.state == 'opened':
            return acompte.session_id.id
        return self.env['pos.session'].search([
            ('state', '=', 'opened'),
            ('config_id', '=', acompte.config_id.id)], limit=1).id

    def action_refund(self):
        self.ensure_one()
        if self.is_cash and not self.session_id:
            raise UserError(_(
                "Acompte versé en espèces : ouvrez une session de caisse (ou "
                "sélectionnez-en une) pour enregistrer la sortie d'espèces."))
        self.acompte_id._refund(self.reason,
                                session=self.session_id if self.is_cash else None)
        return self.acompte_id.action_print_receipt()
