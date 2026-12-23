# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    marge_target_rate = fields.Float(
        related='company_id.marge_target_rate', readonly=False)
    marge_vigilance_rate = fields.Float(
        related='company_id.marge_vigilance_rate', readonly=False)
    marge_source = fields.Selection(
        related='company_id.marge_source', readonly=False, required=True)
    marge_basis = fields.Selection(
        related='company_id.marge_basis', readonly=False)
    marge_period_days = fields.Integer(
        related='company_id.marge_period_days', readonly=False)
    marge_dormant_days = fields.Integer(
        related='company_id.marge_dormant_days', readonly=False)
    marge_coverage_alert_days = fields.Integer(
        related='company_id.marge_coverage_alert_days', readonly=False)
    marge_cron_active = fields.Boolean(
        related='company_id.marge_cron_active', readonly=False)
