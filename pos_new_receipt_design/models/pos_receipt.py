# -*- coding: utf-8 -*-
from odoo import fields, models


class PosReceipt(models.Model):
    _name = 'pos.receipt'
    _inherit = ['pos.load.mixin']
    _description = 'POS Receipts'

    name = fields.Char(string='Name', help='Name of the pos receipt')
    design_receipt = fields.Text(string='Receipt XML', help='Add your customised receipts for pos')
