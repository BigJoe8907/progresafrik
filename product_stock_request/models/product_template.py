# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProductCategory(models.Model):
    _inherit = 'product.category'

    stock_request_allowed = fields.Boolean(
        string="Demandable en demande de stock", default=False,
        help="Si coché, les produits de cette catégorie peuvent être "
             "demandés dans une demande de stock. Sinon, ils sont exclus "
             "du sélecteur de produits (restriction bloquante).")


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    stock_request_allowed = fields.Boolean(
        string="Demandable en demande de stock",
        compute='_compute_stock_request_allowed', store=True,
        help="Dérivé de la catégorie du produit : vrai si la catégorie est "
             "cochée « Demandable en demande de stock ».")

    @api.depends('categ_id', 'categ_id.stock_request_allowed')
    def _compute_stock_request_allowed(self):
        for tmpl in self:
            tmpl.stock_request_allowed = tmpl.categ_id.stock_request_allowed

    stock_request_daily_limit = fields.Float(
        string="Quantité demandable / jour",
        digits='Product Unit of Measure',
        help="Quantité maximale de ce produit qu'une destination peut "
             "demander par JOUR dans une demande de stock RÉGULIÈRE "
             "(0 = pas de limite). Au-delà, la demande doit être passée en "
             "« Exceptionnelle » et justifiée par un bon de commande.")
