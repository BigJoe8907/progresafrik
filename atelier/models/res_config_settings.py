# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    boutique_warehouse_id = fields.Many2one(
        related='company_id.boutique_warehouse_id', readonly=False,
        string="Entrepôt boutique (livraisons production)")
    producible_category_ids = fields.Many2many(
        related='company_id.producible_category_ids', readonly=False,
        string="Catégories productibles / transférables")
