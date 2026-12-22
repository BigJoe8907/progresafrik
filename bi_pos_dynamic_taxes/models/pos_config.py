# -*- coding: utf-8 -*-
# Part of BrowseInfo. See LICENSE file for full copyright and licensing details.

from odoo import models, fields,api

class AccountTax(models.Model):
    _inherit = "account.tax"

    @api.model
    def _load_pos_data_fields(self, config_id):
        fields = super()._load_pos_data_fields(config_id)
        fields += ['type_tax_use']
        return fields

class PosConfig(models.Model):
    _inherit = 'pos.config'

    modify_taxes_line = fields.Boolean(string="Modify Taxes Of Lines")
    taxes_ids = fields.Many2many('account.tax', domain="[('type_tax_use', '=', 'sale')]", string="List Taxes")

# vim:expandtab:smartindent:tabstop=4:softtabstop=4:shiftwidth=4: