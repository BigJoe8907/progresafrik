# -*- coding: utf-8 -*-
"""Search filter & group-by hiding rule."""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcPackFilterRule(models.Model):
    _name = 'nc.pack.filter.rule'
    _description = 'NC Pack — Search Filter Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', string='Model',
    )
    model_name = fields.Char(related='model_id.model', store=True, string='Technical Name')

    filter_names = fields.Char(
        string='Filter Names',
        help='Comma-separated names of <filter name="..."> entries to hide '
             'from the search view.',
    )
    groupby_names = fields.Char(
        string='Group-By Names',
        help='Comma-separated names of group-by filter entries to hide.',
    )

    note = fields.Char(string='Note')

    @api.depends('model_id', 'filter_names', 'groupby_names')
    def _compute_display_name(self):
        for rec in self:
            parts = []
            if rec.filter_names:
                parts.append(_('Filters'))
            if rec.groupby_names:
                parts.append(_('Group-By'))
            rec.display_name = '%s · %s' % (
                rec.model_id.name or '?', ', '.join(parts) or _('(empty)')
            )

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        self._maybe_rebuild(rules)
        return rules

    def write(self, vals):
        result = super().write(vals)
        self._maybe_rebuild(self)
        return result

    def unlink(self):
        packs = self.mapped('pack_id')
        result = super().unlink()
        if packs:
            try:
                self.env['nc.view.builder']._rebuild_filter_views(packs)
            except Exception:
                _logger.exception('Filter rule cleanup failed')
        return result

    def _maybe_rebuild(self, rules):
        packs = rules.mapped('pack_id')
        if not packs:
            return
        try:
            self.env['nc.view.builder']._rebuild_filter_views(packs)
        except Exception:
            _logger.exception('Filter rule rebuild failed')

    def _names_list(self, raw):
        if not raw:
            return []
        return [t.strip() for t in raw.replace(';', ',').split(',') if t.strip()]
