# -*- coding: utf-8 -*-
"""Model-level CRUD restrictions.

A model rule controls coarse-grained behaviour for a given ``ir.model``:

* hide *Create / Edit / Delete / Duplicate / Archive / Export* buttons in
  every view of the model,
* mark the whole model as *read-only* (an inherited view sets
  ``edit="false"`` and ``create="false"`` on the root tags),
* hide specific toolbar actions/reports (used together with the JS patch).

The actual enforcement happens through two channels:

1. **RPC-level** — server-side gate on ``call_kw`` covering ``web_save``
   (V17+ form saves), ``create``/``write``, ``unlink``, ``copy``,
   ``action_archive``/``toggle_active`` and
   ``create_document_from_attachment`` (see ``controllers/dataset.py``).
2. **UI-level (per user)** — ``session_info`` exposes the merged flags
   and ``static/src/js/model_crud_patch.js`` switches off the matching
   ``activeActions`` on list/form/kanban controllers.
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcPackModelRule(models.Model):
    _name = 'nc.pack.model.rule'
    _description = 'NC Pack — Model CRUD Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', string='Model',
    )
    model_name = fields.Char(related='model_id.model', store=True, string='Technical Name')

    hide_create = fields.Boolean(string='Hide Create')
    hide_edit = fields.Boolean(string='Hide Edit')
    hide_delete = fields.Boolean(string='Hide Delete')
    hide_duplicate = fields.Boolean(string='Hide Duplicate')
    hide_archive = fields.Boolean(string='Hide Archive')
    hide_export = fields.Boolean(string='Hide Export')
    hide_upload = fields.Boolean(
        string='Block Upload',
        help='Block creating records of this model by uploading documents '
             '(e.g. the "Upload" button on invoices/bills). Enforced '
             'server-side on create_document_from_attachment; the upload '
             'button is also hidden in the UI.',
    )
    model_readonly = fields.Boolean(
        string='Model Read-Only',
        help='Convenience toggle that sets all "hide_*" flags at once.',
    )

    hidden_action_ids = fields.Many2many(
        'ir.actions.actions',
        'nc_model_rule_action_rel',
        'rule_id',
        'action_id',
        string='Hidden Toolbar Actions',
        help='Specific actions/reports to hide from the Action/Print menus '
             'on this model.',
    )

    note = fields.Char(string='Note')

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('model_id', 'hide_create', 'hide_edit', 'hide_delete',
                 'hide_duplicate', 'hide_archive', 'hide_export',
                 'hide_upload', 'model_readonly')
    def _compute_display_name(self):
        for rec in self:
            flags = []
            if rec.model_readonly:
                flags.append(_('Read-Only'))
            if rec.hide_create:
                flags.append(_('No Create'))
            if rec.hide_edit:
                flags.append(_('No Edit'))
            if rec.hide_delete:
                flags.append(_('No Delete'))
            if rec.hide_duplicate:
                flags.append(_('No Duplicate'))
            if rec.hide_archive:
                flags.append(_('No Archive'))
            if rec.hide_export:
                flags.append(_('No Export'))
            if rec.hide_upload:
                flags.append(_('No Upload'))
            rec.display_name = '%s · %s' % (
                rec.model_id.name or '?', ', '.join(flags) or _('(empty)')
            )

    @api.onchange('model_readonly')
    def _onchange_model_readonly(self):
        if self.model_readonly:
            self.hide_create = True
            self.hide_edit = True
            self.hide_delete = True
            self.hide_duplicate = True

    # ------------------------------------------------------------------
    # Rebuild hooks
    # ------------------------------------------------------------------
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
                self.env['nc.view.builder']._rebuild_model_views(packs)
            except Exception:
                _logger.exception('Model rule cleanup failed')
        return result

    def _maybe_rebuild(self, rules):
        packs = rules.mapped('pack_id')
        if not packs:
            return
        try:
            self.env['nc.view.builder']._rebuild_model_views(packs)
        except Exception:
            _logger.exception('Model rule rebuild failed')
