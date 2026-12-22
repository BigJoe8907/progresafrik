# -*- coding: utf-8 -*-
"""Remise en cours d'un acompte.

Ramene l'acompte a son etat initial : la totalite du montant verse redevient
disponible. L'ecriture d'ENCAISSEMENT est conservee — l'argent a bien ete recu,
c'est elle qui fonde le solde. L'ecriture de REMBOURSEMENT, elle, est extournee :
c'est elle qui avait fait sortir l'acompte de l'etat « en cours ».

Sert a corriger une erreur de caisse (acompte impute sur la mauvaise vente,
remboursement saisi par erreur) ou a reparer un acompte dont les imputations ont
disparu sans que le solde suive.
"""
from odoo import _, api, fields, models


class PosAcompteReset(models.TransientModel):
    _name = 'pos.acompte.reset'
    _description = "Remettre un acompte en cours"

    acompte_id = fields.Many2one('pos.acompte', string="Acompte", required=True,
                                 readonly=True)
    partner_id = fields.Many2one(related='acompte_id.partner_id', readonly=True)
    currency_id = fields.Many2one(related='acompte_id.currency_id')
    amount = fields.Monetary(related='acompte_id.amount',
                             string="Acompte versé", readonly=True)
    amount_used = fields.Monetary(related='acompte_id.amount_used',
                                  string="Imputé sur ventes", readonly=True)
    amount_refunded = fields.Monetary(related='acompte_id.amount_refunded',
                                      string="Remboursé", readonly=True)
    refund_move_id = fields.Many2one(related='acompte_id.refund_move_id',
                                     string="Écriture de remboursement",
                                     readonly=True)
    order_names = fields.Char(string="Ventes concernées",
                              compute='_compute_orders')
    has_orders = fields.Boolean(compute='_compute_orders')
    force = fields.Boolean(
        string="Forcer malgré les ventes",
        help="Rend le solde disponible sans annuler les ventes qui l'ont "
             "consommé. La contrepartie comptable de ces imputations reste "
             "passée : le compte d'avances clients devra être corrigé à la "
             "main.")
    reason = fields.Char(string="Motif", required=True,
                         help="Repris dans le suivi de l'acompte.")

    @api.depends('acompte_id')
    def _compute_orders(self):
        for wiz in self:
            orders = wiz.acompte_id._blocking_orders() if wiz.acompte_id \
                else self.env['pos.order']
            wiz.order_names = ", ".join(orders.mapped('name'))
            wiz.has_orders = bool(orders)

    def action_reset(self):
        self.ensure_one()
        self.acompte_id._reset_to_open(self.reason, force=self.force)
        return {'type': 'ir.actions.act_window_close'}
