# -*- coding: utf-8 -*-

from odoo import fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    enable_multi_receipt = fields.Boolean("Enable Multi Receipt Design")
    receipt_design_id = fields.Many2one('pos.receipt', string='Receipt Design', help='Choose any receipt design')
