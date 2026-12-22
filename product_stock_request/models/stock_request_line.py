# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockRequestLine(models.Model):
    _name = 'stock.request.line'
    _description = "Ligne de demande de stock"

    request_id = fields.Many2one('stock.request', string="Demande",
        required=True, ondelete='cascade', index=True)
    product_id = fields.Many2one('product.product', string="Produit",
        required=True,
        domain="[('type', '=', 'consu'), ('stock_request_allowed', '=', True)]")
    product_uom_id = fields.Many2one('uom.uom', string="Unite",
        compute='_compute_product_uom_id', store=True, readonly=True)
    quantity = fields.Float(string="Quantite demandee", default=1.0, required=True)
    available_qty = fields.Float(string="Disponible en stock",
        compute='_compute_available_qty')
    note = fields.Char(string="Remarque")
    category_id = fields.Many2one('product.category', string="Categorie",
        related='product_id.categ_id', store=True, readonly=True)
    company_id = fields.Many2one(related='request_id.company_id',
        store=True, string="Societe")
    daily_limit = fields.Float(related='product_id.stock_request_daily_limit',
        string="Limite / jour", readonly=True,
        help="Quantité maximale demandable par jour pour ce produit "
             "(0 = pas de limite). Au-delà : demande Exceptionnelle + BC.")

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for line in self:
            line.product_uom_id = line.product_id.uom_id

    @api.depends('product_id', 'request_id.warehouse_id')
    def _compute_available_qty(self):
        for line in self:
            if line.product_id and line.request_id.warehouse_id:
                product = line.product_id.with_context(
                    warehouse=line.request_id.warehouse_id.id)
                line.available_qty = product.free_qty
            elif line.product_id:
                line.available_qty = line.product_id.free_qty
            else:
                line.available_qty = 0.0
