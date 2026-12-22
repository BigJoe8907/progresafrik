# -*- coding: utf-8 -*-
"""Settings extension — password policy."""
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    nc_password_expire_days = fields.Integer(
        string='Password Expiry (days)',
        config_parameter='nc_odoo_access_managment.password_expire_days',
        default=0,
        help='Number of days a password stays valid (0 = no expiry).',
    )
    nc_password_min_length = fields.Integer(
        string='Minimum Password Length',
        config_parameter='nc_odoo_access_managment.password_min_length',
        default=8,
        help='Minimum number of characters required when a password is '
             'set or changed (0 = no check).',
    )
    nc_session_log_retention_days = fields.Integer(
        string='Session Log Retention (days)',
        config_parameter='nc_odoo_access_managment.session_retention_days',
        default=90,
    )
    nc_audit_enabled_globally = fields.Boolean(
        string='Enable Audit Log Globally',
        config_parameter='nc_odoo_access_managment.audit_enabled',
        default=False,
        help='Audit create/write/unlink on ALL models (technical models '
             'excluded), in addition to the explicitly audited ones. '
             'Coverage beyond res.users requires the nc_access_audit_plus '
             'module. Can generate a large volume of log entries.',
    )
