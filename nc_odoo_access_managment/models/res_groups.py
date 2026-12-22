# -*- coding: utf-8 -*-
"""Tiny ``res.groups`` extension.

Adds a flag pointing back to the wrapping ``nc.user.profile`` (if any) so
admins can quickly tell a profile-backing group from a regular one.
"""
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class ResGroups(models.Model):
    _inherit = 'res.groups'

    nc_profile_id = fields.One2many(
        'nc.user.profile',
        'group_id',
        string='NC Profile',
    )
    nc_is_profile_group = fields.Boolean(
        string='NC Profile Group',
        compute='_compute_nc_is_profile_group',
        store=True,
    )

    def _compute_nc_is_profile_group(self):
        for rec in self:
            rec.nc_is_profile_group = bool(rec.nc_profile_id)
