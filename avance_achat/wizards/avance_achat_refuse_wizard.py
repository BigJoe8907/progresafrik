# -*- coding: utf-8 -*-
from odoo import fields, models


class AvanceAchatRefuseWizard(models.TransientModel):
    _name = 'avance.achat.refuse.wizard'
    _description = "Refus d'une demande d'achat direct"

    avance_id = fields.Many2one('avance.achat', string="Demande",
                                required=True)
    reason = fields.Text(string="Motif du refus", required=True)

    def action_confirm(self):
        self.ensure_one()
        self.avance_id._apply_refusal(self.reason)
        return {'type': 'ir.actions.act_window_close'}
