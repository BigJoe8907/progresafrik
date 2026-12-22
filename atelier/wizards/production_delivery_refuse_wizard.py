# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductionDeliveryRefuseWizard(models.TransientModel):
    _name = 'production.delivery.refuse.wizard'
    _description = "Refus de réception (production → boutique)"

    delivery_id = fields.Many2one('production.delivery', required=True)
    reason = fields.Text(string="Motif du refus", required=True)

    def action_confirm(self):
        self.ensure_one()
        self.delivery_id._do_refuse(self.reason)
        return {'type': 'ir.actions.act_window_close'}
