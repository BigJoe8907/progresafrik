# -*- coding: utf-8 -*-
"""Drop the generated Model-CRUD views.

Before 19.0.1.3.0 model rules generated inherited views with root
``create="false"`` attributes.  Those views extended a single arbitrary
primary view (invisible in most actions) and applied to ALL users, not
just pack members.  Enforcement moved to the RPC gate + per-user JS.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    views = env['ir.ui.view'].with_context(active_test=False).search([
        ('key', '=like', 'nc_generated.pack_%.model_%'),
        ('nc_generated', '=', True),
    ])
    count = len(views)
    views.unlink()
    _logger.info('NC Access Management: dropped %d global Model-CRUD view(s)', count)
