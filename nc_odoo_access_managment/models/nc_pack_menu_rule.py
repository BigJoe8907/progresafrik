# -*- coding: utf-8 -*-
"""Menu hiding rule.

A rule lists ``ir.ui.menu`` records that should be hidden from the users of
the parent pack.  The hiding itself is enforced by overriding
``ir.ui.menu.search`` (see :mod:`ir_ui_menu`) — a deliberately simpler
approach than rewriting every menu's ``groups_id``.
"""
import logging
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class NcPackMenuRule(models.Model):
    _name = 'nc.pack.menu.rule'
    _description = 'NC Pack — Menu Rule'
    _order = 'pack_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    menu_ids = fields.Many2many(
        'ir.ui.menu',
        'nc_menu_rule_menu_rel',
        'rule_id',
        'menu_id',
        string='Menus to Hide',
        required=True,
    )
    note = fields.Char(string='Note')

    # Trigger rebuild on write/create/unlink so menu cache invalidates.
    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        self.env.registry.clear_cache()
        return rules

    def write(self, vals):
        result = super().write(vals)
        self.env.registry.clear_cache()
        return result

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache()
        return result
