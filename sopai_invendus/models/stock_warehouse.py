# -*- coding: utf-8 -*-
from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    atelier_category_ids = fields.Many2many(
        'product.category', 'atelier_wh_category_rel',
        'warehouse_id', 'category_id',
        string="Catégories de l'atelier",
        help="Catégories de produits que cet atelier fabrique / traite. "
             "Sert à router les retours d'invendus (destruction / "
             "transformation / don) vers le bon atelier.")
