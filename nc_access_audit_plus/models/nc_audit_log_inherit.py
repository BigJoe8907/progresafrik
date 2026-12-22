# -*- coding: utf-8 -*-
"""Audit log extension — field-level diff + forensic timeline."""
import json
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


# Noisy keys we never want to record per-field — these are mostly
# automatic ORM bookkeeping that swamps the diff.
NC_NOISY_FIELDS = {
    'login_date',
    'last_login_date',
    'write_date',
    'write_uid',
    'create_date',
    'create_uid',
    '__last_update',
    'image_1024',
    'image_512',
    'image_256',
    'image_128',
    'avatar_1024',
    'avatar_512',
    'avatar_256',
    'avatar_128',
}


class NcAuditLog(models.Model):
    _inherit = 'nc.audit.log'

    field_change_ids = fields.One2many(
        'nc.audit.field.change', 'audit_log_id',
        string='Field Changes',
    )
    field_change_count = fields.Integer(
        compute='_compute_field_change_count', store=False,
    )

    @api.depends('field_change_ids')
    def _compute_field_change_count(self):
        for rec in self:
            rec.field_change_count = len(rec.field_change_ids)

    # ------------------------------------------------------------------
    # Override _record to additionally log per-field diffs.
    # ------------------------------------------------------------------
    @api.model
    def _record(self, operation, record, changes=None):
        """Call super then create field-change rows.

        The base hook records a single audit row.  We add the per-field
        diff right after.  Every exception is swallowed.
        """
        log = super()._record(operation, record, changes=changes)
        try:
            if not log:
                return log
            # ``log`` may be a recordset or a single record depending
            # on super implementation; normalize.
            if not isinstance(log, models.BaseModel) or not log:
                return log
            log = log[:1] if len(log) else log
            self._nc_log_field_changes(log, operation, record, changes)
        except Exception:
            _logger.exception('NC Audit Plus: field-change creation failed')
        return log

    @api.model
    def _nc_log_field_changes(self, log, operation, record, changes):
        """Create nc.audit.field.change rows for a single log entry."""
        if not log or not changes:
            return
        if operation not in ('create', 'write'):
            return
        FieldChange = self.env['nc.audit.field.change'].sudo()
        # Accept multiple shapes for ``changes``:
        #   1. {'old': {f: v, ...}, 'new': {f: v, ...}}  (our preferred)
        #   2. {f: v, ...}                                (write vals only)
        old_dict = {}
        new_dict = {}
        if isinstance(changes, dict):
            if 'old' in changes and 'new' in changes:
                old_dict = changes.get('old') or {}
                new_dict = changes.get('new') or {}
            else:
                # Plain vals dict — no "old" available.
                new_dict = changes
        elif isinstance(changes, str):
            # Already-serialised JSON; try to decode.
            try:
                parsed = json.loads(changes)
                if isinstance(parsed, dict):
                    if 'old' in parsed and 'new' in parsed:
                        old_dict = parsed.get('old') or {}
                        new_dict = parsed.get('new') or {}
                    else:
                        new_dict = parsed
            except Exception:
                return
        else:
            return
        keys = sorted(set(list(old_dict.keys()) + list(new_dict.keys())))
        rows = []
        for k in keys:
            if not isinstance(k, str):
                continue
            if k in NC_NOISY_FIELDS:
                continue
            rows.append({
                'audit_log_id': log.id,
                'field_name': k,
                'old_value': self._nc_serialise_value(old_dict.get(k)),
                'new_value': self._nc_serialise_value(new_dict.get(k)),
            })
        if rows:
            FieldChange.create(rows)

    @api.model
    def _nc_serialise_value(self, value):
        """Best-effort textual representation of any field value."""
        if value is None:
            return ''
        if isinstance(value, bool):
            return 'True' if value else 'False'
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, str):
            # Truncate very long strings to keep the audit table sane
            if len(value) > 4000:
                return value[:4000] + '... [truncated]'
            return value
        if isinstance(value, bytes):
            return '<binary>'
        if isinstance(value, (list, tuple, set)):
            try:
                return json.dumps(list(value), default=str)[:4000]
            except Exception:
                return str(value)[:4000]
        if isinstance(value, dict):
            try:
                return json.dumps(value, default=str)[:4000]
            except Exception:
                return str(value)[:4000]
        # Fallback — including datetime, Many2one tuple, recordset
        try:
            return str(value)[:4000]
        except Exception:
            return '<unrepresentable>'

    # ------------------------------------------------------------------
    # Stat-button action — Field Changes
    # ------------------------------------------------------------------
    def action_view_field_changes(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Field Changes'),
            'res_model': 'nc.audit.field.change',
            'view_mode': 'list,form',
            'domain': [('audit_log_id', '=', self.id)],
            'context': {'default_audit_log_id': self.id},
        }

    # ------------------------------------------------------------------
    # Forensic Timeline — full history of a single record
    # ------------------------------------------------------------------
    def action_view_forensic_timeline(self):
        """Open the audit log filtered to one specific record.

        ``self`` may be a single audit row; we use its model_name/res_id
        to pull every other log entry on the same record.
        """
        self.ensure_one()
        if not self.model_name or not self.res_id:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'warning',
                    'title': _('Forensic Timeline'),
                    'message': _(
                        'This audit entry has no record reference.'
                    ),
                    'sticky': False,
                },
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _('Forensic Timeline · %s #%s') % (
                self.model_name, self.res_id,
            ),
            'res_model': 'nc.audit.log',
            'view_mode': 'list,form',
            'domain': [
                ('model_name', '=', self.model_name),
                ('res_id', '=', self.res_id),
            ],
            'context': {
                'search_default_group_by_operation': 1,
                'nc_forensic_model': self.model_name,
                'nc_forensic_res_id': self.res_id,
            },
        }

    @api.model
    def action_open_forensic_timeline_for(self, model_name, res_id):
        """Public API: open the forensic timeline for any record."""
        return {
            'type': 'ir.actions.act_window',
            'name': _('Forensic Timeline · %s #%s') % (model_name, res_id),
            'res_model': 'nc.audit.log',
            'view_mode': 'list,form',
            'domain': [
                ('model_name', '=', model_name),
                ('res_id', '=', res_id),
            ],
        }
