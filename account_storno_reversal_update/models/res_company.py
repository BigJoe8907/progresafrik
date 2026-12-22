# -*- coding: utf-8 -*-
from odoo import models, fields, api

class ResCompany(models.Model):
    _inherit = 'res.company'

    enable_storno_override = fields.Boolean(string="Force Storno Accounting")

    @api.depends('account_fiscal_country_id', 'enable_storno_override')
    def _compute_account_storno(self):
        super()._compute_account_storno()
        for company in self:
            if company.enable_storno_override:
                company.account_storno = True

    @api.depends('account_fiscal_country_id', 'enable_storno_override')
    def _compute_display_account_storno(self):
        super()._compute_display_account_storno()
        for company in self:
            if company.enable_storno_override:
                company.display_account_storno = True
