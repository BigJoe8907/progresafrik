# -*- coding: utf-8 -*-
from odoo import api, models

# Ce qui fait la commande : article, quantité, unité, prix, remise, taxes,
# et la commande elle-même (une ligne ne passe pas d'une commande à l'autre).
LOCKED_LINE_FIELDS = {
    'product_id', 'product_qty', 'product_uom_id', 'price_unit', 'discount',
    'tax_ids', 'display_type', 'order_id',
}


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # Les lignes d'acompte, créées par la facturation sur une commande
    # confirmée, ne modifient pas ce qui a été approuvé.

    @api.model_create_multi
    def create(self, vals_list):
        order_ids = {vals['order_id'] for vals in vals_list
                     if vals.get('order_id') and not vals.get('is_downpayment')}
        self.env['purchase.order'].browse(order_ids)._circuit_check_not_locked(
            field_names=LOCKED_LINE_FIELDS)
        return super().create(vals_list)

    def write(self, vals):
        if LOCKED_LINE_FIELDS.intersection(vals):
            lines = self.filtered(lambda l: not l.is_downpayment)
            orders = lines.order_id
            if lines and vals.get('order_id'):
                orders |= self.env['purchase.order'].browse(vals['order_id'])
            orders._circuit_check_not_locked(field_names=vals)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_circuit_locked(self):
        self.filtered(lambda l: not l.is_downpayment).order_id \
            ._circuit_check_not_locked(field_names=LOCKED_LINE_FIELDS)
