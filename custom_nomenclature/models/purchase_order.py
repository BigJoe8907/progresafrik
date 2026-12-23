# -*- coding: utf-8 -*-

from odoo import models, fields, api, _

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    customs_declaration_count = fields.Integer(compute='_compute_customs_declaration_count')

    def _compute_customs_declaration_count(self):
        for order in self:
            order.customs_declaration_count = self.env['customs.declaration'].search_count([
                ('declaration_type', '=', 'full'),
                ('purchase_order_ids', 'in', order.id)
            ])

    def action_view_customs_declarations(self):
        self.ensure_one()
        return {
            'name': _('Déclarations Douanières'),
            'type': 'ir.actions.act_window',
            'res_model': 'customs.declaration',
            'view_mode': 'list,form',
            'domain': [('declaration_type', '=', 'full'), ('purchase_order_ids', 'in', self.id)],
            'context': {'default_declaration_type': 'full', 'default_purchase_order_ids': [(6, 0, [self.id])]}
        }
