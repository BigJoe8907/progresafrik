# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    boutique_warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepôt boutique (livraisons production)",
        help="Entrepôt de destination par défaut des livraisons "
             "production → boutique (là où vendent les caisses).")
    producible_category_ids = fields.Many2many(
        'product.category', 'atelier_company_producible_categ_rel',
        'company_id', 'categ_id',
        string="Catégories productibles / transférables",
        help="Seuls les produits de ces catégories peuvent être produits en "
             "atelier et transférés vers la boutique. Vide = toutes.")
