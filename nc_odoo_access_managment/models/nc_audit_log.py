# -*- coding: utf-8 -*-
"""Global audit log.

A central admin chooses which models to audit (``ir.model.nc_audit``),
and every create/write/unlink on those models logs a ``nc.audit.log``
entry with who/what/when.
"""
import json
import logging

from odoo import _, api, fields, models
from odoo.tools import str2bool

_logger = logging.getLogger(__name__)


# V19 NOTE: extending ir.model with extra fields (even a no-op Boolean)
# interferes with the new Domain-based security pipeline, causing
# ``sec_domain.optimize_full()`` to fail with ``AttributeError: 'list'
# object has no attribute 'optimize_full'`` on ANY relational field fetch.
#
# Workaround: don't inherit ir.model.  Store the audited model list as
# a JSON-encoded ir.config_parameter instead.  Helpers below provide a
# clean API on top of the parameter.
NC_AUDIT_PARAM_KEY = 'nc_odoo_access_managment.audited_models'


class NcAuditLog(models.Model):
    _name = 'nc.audit.log'
    _description = 'NC Audit Log'
    _order = 'create_date desc'
    _rec_name = 'display_name'

    # V19: required + ondelete='set null' is invalid (a set-null would
    # violate the required constraint).  Audit entries must outlive the
    # user, so drop ``required`` and keep ``set null`` — historical rows
    # remain with a NULL user_id when the user is deleted.
    user_id = fields.Many2one(
        'res.users', default=lambda self: self.env.user, index=True,
        ondelete='set null',
    )
    operation = fields.Selection([
        ('create', 'Create'),
        ('write', 'Write'),
        ('unlink', 'Delete'),
    ], required=True, index=True)
    model_id = fields.Many2one('ir.model', ondelete='set null', index=True)
    model_name = fields.Char(string='Model', index=True)
    res_id = fields.Integer(string='Record ID', index=True)
    record_name = fields.Char(string='Record Name')
    changes = fields.Text(string='Changes (JSON)')
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company,
    )

    @api.depends('operation', 'model_name', 'record_name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '[%s] %s · %s' % (
                rec.operation or '?', rec.model_name or '?', rec.record_name or rec.res_id or '',
            )

    # ------------------------------------------------------------------
    # Entry point used by the ORM hooks (see res_users.py / model patch)
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Audited-models config (replaces the dropped ir.model extension)
    # ------------------------------------------------------------------
    @api.model
    def _get_audited_models(self):
        """Return the set of model technical names currently audited.

        Stored as a JSON list under the
        ``nc_odoo_access_managment.audited_models`` ir.config_parameter.
        """
        ICP = self.env['ir.config_parameter'].sudo()
        raw = ICP.get_param(NC_AUDIT_PARAM_KEY) or '[]'
        try:
            models_list = json.loads(raw)
            if isinstance(models_list, list):
                return set(m for m in models_list if isinstance(m, str))
        except Exception:
            _logger.debug('NC Audit: malformed audited_models param', exc_info=True)
        return set()

    @api.model
    def _set_audited_models(self, models_set):
        """Persist the audited-models set as the config parameter."""
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param(NC_AUDIT_PARAM_KEY, json.dumps(sorted(set(models_set))))

    @api.model
    def _audit_all_enabled(self):
        """True when the "Enable Audit Log Globally" setting is on."""
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            return str2bool(
                ICP.get_param('nc_odoo_access_managment.audit_enabled') or 'False',
                False,
            )
        except Exception:
            return False

    @api.model
    def _should_audit(self, model_name):
        """Central audit predicate.

        A model is audited when it is in the explicit audited-models list,
        OR when the global switch (``nc_audit_enabled_globally``) is on.
        The log model itself is never audited (recursion guard).
        """
        if not model_name or model_name == self._name:
            return False
        if model_name in self._get_audited_models():
            return True
        return self._audit_all_enabled()

    @api.model
    def _record(self, operation, record, changes=None):
        """Create one audit entry.  Swallows all errors."""
        try:
            if not record or not record._name:
                return
            if not self._should_audit(record._name):
                return
            try:
                rec_name = record.display_name
            except Exception:
                rec_name = ''
            changes_json = ''
            if changes:
                try:
                    changes_json = json.dumps(changes, default=str)[:8000]
                except Exception:
                    changes_json = str(changes)[:8000]
            model_rec = self.env['ir.model'].sudo().search(
                [('model', '=', record._name)], limit=1,
            )
            self.sudo().create({
                'user_id': self.env.uid,
                'operation': operation,
                'model_id': model_rec.id if model_rec else False,
                'model_name': record._name,
                'res_id': record.id if record else 0,
                'record_name': rec_name and rec_name[:255] or '',
                'changes': changes_json,
            })
        except Exception:
            _logger.exception('NC Audit: failed to write log')
