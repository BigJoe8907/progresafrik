# -*- coding: utf-8 -*-
"""Settings extension - password policy fields."""
import logging
from odoo import fields, models

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    nc_pwd_min_length = fields.Integer(
        string='Minimum Password Length',
        config_parameter='nc_odoo_access_managment.pwd_min_length',
        default=8,
    )
    nc_pwd_require_upper = fields.Boolean(
        string='Require Uppercase Letter',
        config_parameter='nc_odoo_access_managment.pwd_require_upper',
        default=False,
    )
    nc_pwd_require_lower = fields.Boolean(
        string='Require Lowercase Letter',
        config_parameter='nc_odoo_access_managment.pwd_require_lower',
        default=False,
    )
    nc_pwd_require_digit = fields.Boolean(
        string='Require Digit',
        config_parameter='nc_odoo_access_managment.pwd_require_digit',
        default=False,
    )
    nc_pwd_require_special = fields.Boolean(
        string='Require Special Character',
        config_parameter='nc_odoo_access_managment.pwd_require_special',
        default=False,
    )
    nc_pwd_history_count = fields.Integer(
        string='Password History Length',
        config_parameter='nc_odoo_access_managment.pwd_history_count',
        default=0,
        help='Number of past passwords kept and forbidden (0 = disabled).',
    )
    nc_pwd_min_age_days = fields.Integer(
        string='Minimum Password Age (days)',
        config_parameter='nc_odoo_access_managment.pwd_min_age_days',
        default=0,
        help='Prevent users from changing their password more than once '
             'every N days (0 = disabled).',
    )
