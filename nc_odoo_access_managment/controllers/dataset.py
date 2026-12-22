# -*- coding: utf-8 -*-
"""RPC-level CRUD restrictions.

View-level hiding is cosmetic — an attacker can still call ``create`` /
``write`` / ``unlink`` over JSON-RPC.  This controller intercepts every
``call_kw`` and refuses operations forbidden by the user's active packs.

Be defensive: any failure in the check itself must let the call through
(better a missed restriction than a broken UI for everyone).
"""
import logging

from odoo import _
from odoo.exceptions import AccessError
from odoo.http import request

try:
    from odoo.addons.web.controllers.dataset import DataSet
except ImportError:  # pragma: no cover
    DataSet = None

_logger = logging.getLogger(__name__)


# Methods we gate per-model.  Read is allowed by default (record rules
# handle row-level access).
_GATED_METHODS = {
    'create': 'hide_create',
    'copy': 'hide_duplicate',
    'copy_data': 'hide_duplicate',
    'write': 'hide_edit',
    'unlink': 'hide_delete',
    'action_archive': 'hide_archive',
    'toggle_active': 'hide_archive',
    'create_document_from_attachment': 'hide_upload',
}


if DataSet is not None:

    class NcDataSet(DataSet):
        """RPC dataset with NC pack enforcement."""

        def _nc_is_blocked(self, model, method, args=None):
            """Return ``True`` if the active user is blocked from this op."""
            try:
                gate_field = _GATED_METHODS.get(method)
                # V17+: the web client saves forms through ``web_save``
                # (a create+read / write+read wrapper) — NOT ``create`` or
                # ``write``.  Empty ids = creation, ids = edition.
                if method == 'web_save':
                    rec_ids = args[0] if args else []
                    gate_field = 'hide_edit' if rec_ids else 'hide_create'
                if not gate_field or not model:
                    return False
                # The invoice/bill "Upload" widget calls this method on
                # account.journal, but what it creates are account.move
                # records — match the rule against the move model so admins
                # configure the block where they expect it.
                if method == 'create_document_from_attachment' \
                        and model == 'account.journal':
                    model = 'account.move'
                env = request.env
                user = env.user
                if user.has_group('base.group_system'):
                    return False  # admins are never blocked
                packs = env['nc.access.pack'].sudo().search([
                    ('active', '=', True),
                    ('user_ids', 'in', user.id),
                    ('company_ids', 'in', env.company.id),
                ])
                if not packs:
                    return False
                # System-wide read-only short-circuit.
                if method in ('create', 'write', 'unlink', 'copy', 'copy_data',
                              'action_archive', 'toggle_active',
                              'create_document_from_attachment', 'web_save'):
                    if any(p.readonly_system for p in packs):
                        return True
                for pack in packs:
                    for rule in pack.model_rule_ids:
                        if rule.model_id and rule.model_id.model == model:
                            if rule.model_readonly and method != 'read':
                                return True
                            if getattr(rule, gate_field, False):
                                return True
                return False
            except Exception:
                _logger.debug('NC RPC gate failed open', exc_info=True)
                return False

        def call_kw(self, model, method, args, kwargs, path=None):
            """Override the central RPC entry point."""
            try:
                if self._nc_is_blocked(model, method, args):
                    raise AccessError(
                        _('NC Access Management: operation "%(m)s" on '
                          '"%(model)s" is not allowed for your access pack.',
                          m=method, model=model)
                    )
            except AccessError:
                raise
            except Exception:
                _logger.exception('NC RPC pre-check error — letting through')
            return super().call_kw(model, method, args, kwargs, path=path)

else:  # pragma: no cover — should never happen on V19
    _logger.warning('NC: web.controllers.dataset.DataSet not found — RPC gate disabled.')
