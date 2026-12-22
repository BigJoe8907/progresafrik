# -*- coding: utf-8 -*-
from odoo import fields, models

class PosConfig(models.Model):
    _inherit = 'pos.config'

    print_a4 = fields.Boolean(
        string="Print A4 Receipt",
        help="Enable to show a button for printing receipts in A4 format on the POS Receipt Screen.",
        default=False
    )

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pos_print_a4 = fields.Boolean(
        related='pos_config_id.print_a4',
        readonly=False,
        string="Print A4 Receipt",
        help="Enable to show a button for printing receipts in A4 format on the POS Receipt Screen."
    )