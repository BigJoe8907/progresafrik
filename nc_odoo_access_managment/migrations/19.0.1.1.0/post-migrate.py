# -*- coding: utf-8 -*-
"""Sync backing-group membership for pre-existing profiles.

Before 19.0.1.1.0 the users of a profile were never added as members of
the profile's backing ``res.groups``, so every group-based restriction
(button/tab hiding, generated ir.rule records) silently matched nobody.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    profiles = env['nc.user.profile'].with_context(active_test=False).search([])
    profiles._sync_group_users()
    _logger.info(
        'NC Access Management: synced group membership for %d profile(s)',
        len(profiles),
    )
