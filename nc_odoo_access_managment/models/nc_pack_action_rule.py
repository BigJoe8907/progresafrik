# -*- coding: utf-8 -*-
"""Toolbar action / report hiding rule.

Used purely by the JS ``ActionMenus`` patch in
``static/src/js/action_menu_patch.js``.  The server side simply exposes the
list of action IDs to hide via :meth:`nc.access.pack.get_hidden_action_keys`.
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcPackActionRule(models.Model):
    _name = 'nc.pack.action.rule'
    _description = 'NC Pack — Toolbar Action Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    model_id = fields.Many2one(
        'ir.model', ondelete='cascade', string='Model (optional)',
        help='If set, the listed actions are hidden only on this model. '
             'Otherwise they are hidden everywhere.',
    )
    action_ids = fields.Many2many(
        'ir.actions.actions',
        'nc_action_rule_action_rel',
        'rule_id',
        'action_id',
        string='Actions to Hide',
        required=True,
    )
    note = fields.Char(string='Note')

    @api.depends('model_id', 'action_ids')
    def _compute_display_name(self):
        for rec in self:
            scope = rec.model_id.name if rec.model_id else _('Global')
            rec.display_name = '%s · %d action(s)' % (scope, len(rec.action_ids))
