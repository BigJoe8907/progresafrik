# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    stock_request_follower_ids = fields.Many2many(
        related='company_id.stock_request_follower_ids', readonly=False,
        string="Abonnés auto des demandes de stock")
    stock_request_default_warehouse_id = fields.Many2one(
        related='company_id.stock_request_default_warehouse_id',
        readonly=False, string="Entrepôt émetteur par défaut")
