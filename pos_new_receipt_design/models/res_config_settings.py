# -*- coding: utf-8 -*-

from odoo import fields, models
class ResConfigSettings(models.TransientModel):
      _inherit = 'res.config.settings'

      pos_enable_multi_receipt = fields.Boolean(related='pos_config_id.enable_multi_receipt', readonly=False)
      pos_receipt_design_id = fields.Many2one(related='pos_config_id.receipt_design_id', readonly=False)
