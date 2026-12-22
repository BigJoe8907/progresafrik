# -*- coding: utf-8 -*-
"""Button & tab hiding rule."""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcPackButtonRule(models.Model):
    _name = 'nc.pack.button.rule'
    _description = 'NC Pack — Button & Tab Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', string='Model',
    )
    model_name = fields.Char(related='model_id.model', store=True, string='Technical Name')

    button_ids = fields.Many2many(
        'nc.view.button',
        'nc_button_rule_button_rel',
        'rule_id',
        'button_id',
        string='Buttons to Hide',
        domain="[('model_id', '=', model_id), ('kind', '=', 'button')]",
        help='Pick from the buttons discovered on the model\'s views. '
             'The list is (re)scanned every time the model is selected.',
    )
    tab_ids = fields.Many2many(
        'nc.view.button',
        'nc_button_rule_tab_rel',
        'rule_id',
        'button_id',
        string='Tabs to Hide',
        domain="[('model_id', '=', model_id), ('kind', '=', 'page')]",
        help='Pick from the notebook tabs discovered on the model\'s form view.',
    )
    button_names = fields.Char(
        string='Extra Button Names',
        help='Manual fallback — comma-separated @name values for <button> '
             'tags the scan did not catch (e.g. "action_confirm, action_cancel").',
    )
    tab_names = fields.Char(
        string='Extra Tab Names',
        help='Manual fallback — comma-separated @name values for <page> tags.',
    )
    hide_kanban_buttons = fields.Boolean(string='Hide All Kanban Buttons')

    note = fields.Char(string='Note')

    @api.depends('model_id', 'button_ids', 'tab_ids',
                 'button_names', 'tab_names', 'hide_kanban_buttons')
    def _compute_display_name(self):
        for rec in self:
            parts = []
            if rec.button_ids or rec.button_names:
                parts.append(_('Buttons'))
            if rec.tab_ids or rec.tab_names:
                parts.append(_('Tabs'))
            if rec.hide_kanban_buttons:
                parts.append(_('Kanban'))
            rec.display_name = '%s · %s' % (
                rec.model_id.name or '?', ', '.join(parts) or _('(empty)')
            )

    @api.onchange('model_id')
    def _onchange_model_id_scan(self):
        """Refresh the button/tab catalog so the pickers have options."""
        if self.model_id:
            self.env['nc.view.button'].sudo()._scan_model(self.model_id)
        # Selections from a previous model no longer apply.
        self.button_ids = [(5, 0, 0)]
        self.tab_ids = [(5, 0, 0)]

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
                self.env['nc.view.builder']._rebuild_button_views(packs)
            except Exception:
                _logger.exception('Button rule cleanup failed')
        return result

    def _maybe_rebuild(self, rules):
        packs = rules.mapped('pack_id')
        if not packs:
            return
        try:
            self.env['nc.view.builder']._rebuild_button_views(packs)
        except Exception:
            _logger.exception('Button rule rebuild failed')

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _names_list(self, raw):
        """Split a comma/space separated string into a clean list."""
        if not raw:
            return []
        return [t.strip() for t in raw.replace(';', ',').split(',') if t.strip()]

    def _all_button_names(self):
        """Catalog selections + manual names, deduplicated."""
        self.ensure_one()
        names = set(self.button_ids.mapped('name'))
        names.update(self._names_list(self.button_names))
        return names

    def _all_tab_names(self):
        self.ensure_one()
        names = set(self.tab_ids.mapped('name'))
        names.update(self._names_list(self.tab_names))
        return names
