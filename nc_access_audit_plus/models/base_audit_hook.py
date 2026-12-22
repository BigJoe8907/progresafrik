# -*- coding: utf-8 -*-
"""Defensive `base` write hook to capture pre-write field values.

We intercept `write` on the universal `base` AbstractModel.  For each
record whose model is in the audited-models list:

1. Read the pre-write values for the keys present in `vals`.
2. Call super().write(vals).
3. Hand the (old, new) diff to ``nc.audit.log._record(..., changes={...})``.

Every single exception is swallowed — the audit must NEVER break a
legitimate user write.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


# Models we never want to audit at the base level — too noisy, too
# recursive, or themselves part of the audit pipeline.
NC_AUDIT_BLOCKLIST = {
    'nc.audit.log',
    'nc.audit.field.change',
    'ir.attachment',
    'mail.message',
    'mail.notification',
    'mail.tracking.value',
    'bus.bus',
    'bus.presence',
    'res.users.log',
    'ir.cron',
    'ir.cron.trigger',
    'queue.job',
    'base.automation',
}


class Base(models.AbstractModel):
    _inherit = 'base'

    # ------------------------------------------------------------------
    # write — capture old values, delegate, log diff
    # ------------------------------------------------------------------
    def write(self, vals):
        old_snapshot = None
        audited = False
        try:
            audited = self._nc_audit_should_log()
        except Exception:
            _logger.debug('NC Audit Plus: audited-check failed', exc_info=True)
            audited = False

        if audited and isinstance(vals, dict) and vals:
            try:
                old_snapshot = self._nc_audit_snapshot(list(vals.keys()))
            except Exception:
                _logger.debug(
                    'NC Audit Plus: pre-write snapshot failed', exc_info=True,
                )
                old_snapshot = None

        result = super().write(vals)

        if audited and old_snapshot is not None:
            try:
                self._nc_audit_emit_diff(old_snapshot, vals)
            except Exception:
                _logger.exception('NC Audit Plus: diff emission failed')
        return result

    # ------------------------------------------------------------------
    # create — log per-field new values
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        try:
            if not self._nc_audit_should_log():
                return records
            AuditLog = self.env['nc.audit.log'].sudo()
            for rec, vals in zip(records, vals_list):
                try:
                    if not isinstance(vals, dict):
                        continue
                    # Use the "new only" shape — old is empty for create
                    new_dict = {
                        k: v for k, v in vals.items() if isinstance(k, str)
                    }
                    AuditLog._record(
                        'create', rec,
                        changes={'old': {}, 'new': new_dict},
                    )
                except Exception:
                    _logger.exception('NC Audit Plus: create log failed')
        except Exception:
            _logger.debug('NC Audit Plus: create hook outer failure', exc_info=True)
        return records

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _nc_audit_should_log(self):
        """Return True if this recordset's model is in the audited set."""
        model = self._name
        if not model:
            return False
        if model in NC_AUDIT_BLOCKLIST:
            return False
        if model.startswith('ir.') or model.startswith('base_import'):
            return False
        # Defensive: env access can blow up during install.
        AuditLog = self.env.get('nc.audit.log')
        if AuditLog is None:
            return False
        try:
            # Central predicate: explicit audited-models list OR the
            # "Enable Audit Log Globally" switch.
            return AuditLog._should_audit(model)
        except Exception:
            return False

    def _nc_audit_snapshot(self, field_names):
        """Return ``{record_id: {field: value, ...}}`` for given fields."""
        snapshot = {}
        if not self or not field_names:
            return snapshot
        # Only keep fields that actually exist on the model
        model_fields = set(self._fields.keys())
        usable = [f for f in field_names if f in model_fields]
        if not usable:
            return snapshot
        try:
            data = self.sudo().read(usable, load='_classic_write')
        except Exception:
            return snapshot
        for row in data:
            rid = row.pop('id', None)
            if rid:
                snapshot[rid] = row
        return snapshot

    def _nc_audit_emit_diff(self, old_snapshot, vals):
        """For each record, build {old, new} and emit one audit row."""
        AuditLog = self.env['nc.audit.log'].sudo()
        for rec in self:
            try:
                pre = old_snapshot.get(rec.id) or {}
                new = {
                    k: v for k, v in vals.items()
                    if isinstance(k, str) and k in pre
                }
                if not new:
                    continue
                old = {k: pre.get(k) for k in new.keys()}
                # Filter no-op writes (same value)
                changed_keys = [
                    k for k in new.keys() if old.get(k) != new.get(k)
                ]
                if not changed_keys:
                    continue
                old_filtered = {k: old[k] for k in changed_keys}
                new_filtered = {k: new[k] for k in changed_keys}
                AuditLog._record(
                    'write', rec,
                    changes={'old': old_filtered, 'new': new_filtered},
                )
            except Exception:
                _logger.exception('NC Audit Plus: per-record diff failed')
