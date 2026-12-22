# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    reappro_report_arbitrage = fields.Boolean(
        related='company_id.reappro_report_arbitrage', readonly=False)
