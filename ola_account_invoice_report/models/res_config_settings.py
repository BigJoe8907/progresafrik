# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    ola_invoice_legal_note = fields.Text(
        related='company_id.ola_invoice_legal_note', readonly=False)
