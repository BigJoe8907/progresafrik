# -*- coding: utf-8 -*-
from odoo import models, fields

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    enable_storno_override = fields.Boolean(related='company_id.enable_storno_override', readonly=False)
