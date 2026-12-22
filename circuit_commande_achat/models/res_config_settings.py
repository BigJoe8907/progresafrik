# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    circuit_achat_enabled = fields.Boolean(
        related='company_id.circuit_achat_enabled', readonly=False)
    circuit_achat_route_id = fields.Many2one(
        related='company_id.circuit_achat_route_id', readonly=False)
