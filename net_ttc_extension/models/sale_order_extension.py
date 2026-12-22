from odoo import models, fields, api

class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    montant_ttc = fields.Monetary(
        string='Montant TTC',
        compute='_compute_montant_ttc',
        store=True,
        readonly=True,
        currency_field='currency_id',
        help="Montant total TTC (Quantité * Prix unitaire)"
    )

    @api.depends('product_uom_qty', 'price_unit')
    def _compute_montant_ttc(self):
        for line in self:
            line.montant_ttc = line.product_uom_qty * line.price_unit

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    total_montant_ttc = fields.Monetary(
        string='Total Montant TTC',
        compute='_compute_total_montant_ttc',
        store=True,
        readonly=True,
        currency_field='currency_id',
        help="Somme des Montants TTC des lignes de commande"
    )

    @api.depends('order_line.montant_ttc')
    def _compute_total_montant_ttc(self):
        for order in self:
            order.total_montant_ttc = sum(line.montant_ttc for line in order.order_line)
