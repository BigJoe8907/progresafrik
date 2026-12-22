# -*- coding: utf-8 -*-
from odoo import fields, models

INVENDUS_ACTIONS = [
    ('resell', "Remise en vente"),
    ('transform', "Transformation"),
    ('donation', "Don"),
    ('destroy', "Destruction"),
]


class ProductCategory(models.Model):
    _inherit = 'product.category'

    sopai_atelier_id = fields.Many2one(
        'stock.warehouse', string="Atelier",
        help="Atelier d'origine des produits de cette catégorie "
             "(PÂTISSERIE / BOULANGERIE). Détermine vers quel entrepôt "
             "partent les retours d'invendus : une opération de retour "
             "distincte est créée par atelier.")


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    sopai_invendus_action = fields.Selection(
        INVENDUS_ACTIONS, string="Action invendu par défaut", default='resell',
        help="Destination appliquée par défaut à cet invendu dans « Traiter "
             "les invendus » (modifiable au traitement).")
    sopai_atelier_id = fields.Many2one(
        'stock.warehouse', string="Atelier",
        related='categ_id.sopai_atelier_id', store=True, readonly=True,
        help="Atelier d'origine du produit — DÉFINI SUR LA CATÉGORIE du "
             "produit. Détermine vers quel entrepôt partent les retours "
             "d'invendus (une opération de retour distincte par atelier).")
    sopai_transform_product_id = fields.Many2one(
        'product.product', string="Transformé en",
        help="Produit obtenu lorsque cet invendu est transformé (ex. Pain → "
             "Chapelure). À la consommation en production, le stock de ce "
             "produit est créé, à son propre prix de vente.")
    sopai_transform_yield = fields.Float(
        string="Rendement transformation", default=1.0,
        help="Quantité de produit obtenu par unité d'invendu transformé "
             "(1 = une pour une).")
