# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    invendus_journal_id = fields.Many2one(
        related='company_id.invendus_journal_id', readonly=False)
    invendus_validator_ids = fields.Many2many(
        related='company_id.invendus_validator_ids', readonly=False)
    invendus_account_stock_id = fields.Many2one(
        related='company_id.invendus_account_stock_id', readonly=False)
    invendus_account_resell_id = fields.Many2one(
        related='company_id.invendus_account_resell_id', readonly=False)
    invendus_account_transform_id = fields.Many2one(
        related='company_id.invendus_account_transform_id', readonly=False)
    invendus_account_transformed_id = fields.Many2one(
        related='company_id.invendus_account_transformed_id', readonly=False)
    invendus_account_variation_id = fields.Many2one(
        related='company_id.invendus_account_variation_id', readonly=False)
    invendus_account_ecart_id = fields.Many2one(
        related='company_id.invendus_account_ecart_id', readonly=False)
    invendus_account_donation_id = fields.Many2one(
        related='company_id.invendus_account_donation_id', readonly=False)
    invendus_account_destroy_id = fields.Many2one(
        related='company_id.invendus_account_destroy_id', readonly=False)
    invendus_account_perime_id = fields.Many2one(
        related='company_id.invendus_account_perime_id', readonly=False)
    invendus_account_casse_id = fields.Many2one(
        related='company_id.invendus_account_casse_id', readonly=False)

    def action_setup_invendus_accounts(self):
        return self.company_id.action_setup_invendus_accounts()
