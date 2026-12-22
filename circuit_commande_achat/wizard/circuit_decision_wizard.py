# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class CircuitDecisionWizard(models.TransientModel):
    _name = 'circuit.decision.wizard'
    _description = "Décision motivée sur une commande fournisseur"

    order_id = fields.Many2one(
        'purchase.order', string="Commande", required=True, readonly=True,
        ondelete='cascade')
    decision = fields.Selection([
        ('correction', "Renvoyer en correction"),
        ('refuse', "Refuser la commande"),
    ], required=True, readonly=True)
    reason = fields.Text(string="Motif", required=True)

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or '').strip()
        if not reason:
            raise UserError(_("Le motif est obligatoire."))
        if self.decision == 'correction':
            self.order_id._circuit_send_back(reason)
        else:
            self.order_id._circuit_refuse(reason)
        return {'type': 'ir.actions.act_window_close'}
