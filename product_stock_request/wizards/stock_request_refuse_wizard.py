# -*- coding: utf-8 -*-
from odoo import fields, models


class StockRequestRefuseWizard(models.TransientModel):
    _name = 'stock.request.refuse.wizard'
    _description = "Refus de réception d'une demande de stock"

    request_id = fields.Many2one('stock.request', string="Demande",
                                 required=True, ondelete='cascade')
    reason = fields.Text(string="Motif du refus", required=True)

    def action_confirm(self):
        self.ensure_one()
        self.request_id._do_refuse_reception(self.reason)
        return {'type': 'ir.actions.act_window_close'}
