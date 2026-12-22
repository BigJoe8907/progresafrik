# -*- coding: utf-8 -*-
from odoo import fields, models


class SupplierValidationRefuseWizard(models.TransientModel):
    _name = 'supplier.validation.refuse.wizard'
    _description = "Assistant de refus de validation fournisseur"

    partner_id = fields.Many2one('res.partner', string="Fournisseur",
                                 required=True)
    reason = fields.Text(string="Motif du refus", required=True)

    def action_confirm_refuse(self):
        self.ensure_one()
        self.partner_id._apply_supplier_refusal(self.reason)
        return {'type': 'ir.actions.act_window_close'}
