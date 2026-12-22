# -*- coding: utf-8 -*-
"""NC Access Dashboard model.

A stateless TransientModel that exposes a single RPC method
``get_dashboard_data`` returning a dict of KPI values for the
Owl 3 client action.
"""
import json
import logging
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class NcAccessDashboard(models.TransientModel):
    _name = 'nc.access.dashboard'
    _description = 'NC Access Dashboard'

    # Stateless — keep the model installable but every field is computed
    # and unstored.  The actual data is delivered by the RPC method.
    name = fields.Char(default='NC Access Dashboard')

    # ------------------------------------------------------------------
    # RPC entry point
    # ------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self):
        """Return a dict of KPI values consumed by the Owl component."""
        data = {
            'active_users_count': 0,
            'total_packs_count': 0,
            'active_packs_count': 0,
            'total_profiles_count': 0,
            'audit_entries_today_count': 0,
            'audit_entries_week_count': 0,
            'password_expiring_soon_count': 0,
            'password_expired_count': 0,
            'recent_sessions_count': 0,
            'failed_logins_today_count': 0,
            'top_hidden_models': [],
            'top_audited_models': [],
            'audited_models_count': 0,
        }

        # --- Users ---
        try:
            data['active_users_count'] = self.env['res.users'].sudo().search_count([
                ('active', '=', True),
                ('share', '=', False),
            ])
        except Exception:
            _logger.debug('NC dashboard: active_users_count failed', exc_info=True)

        # --- Packs ---
        try:
            Pack = self.env['nc.access.pack'].sudo()
            data['total_packs_count'] = Pack.with_context(active_test=False).search_count([])
            data['active_packs_count'] = Pack.search_count([('active', '=', True)])
        except Exception:
            _logger.debug('NC dashboard: pack counts failed', exc_info=True)

        # --- Profiles ---
        try:
            Profile = self.env['nc.user.profile'].sudo()
            data['total_profiles_count'] = Profile.with_context(
                active_test=False
            ).search_count([])
        except Exception:
            _logger.debug('NC dashboard: profile count failed', exc_info=True)

        # --- Audit entries ---
        try:
            AuditLog = self.env['nc.audit.log'].sudo()
            today_start = fields.Datetime.now().replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
            week_start = today_start - timedelta(days=7)
            data['audit_entries_today_count'] = AuditLog.search_count([
                ('create_date', '>=', today_start),
            ])
            data['audit_entries_week_count'] = AuditLog.search_count([
                ('create_date', '>=', week_start),
            ])
            # Top audited models from actual log volume (last 30 days)
            month_start = today_start - timedelta(days=30)
            groups = AuditLog.read_group(
                [('create_date', '>=', month_start)],
                ['model_name'], ['model_name'],
                limit=5, orderby='__count desc',
            )
            data['top_audited_models'] = [
                {
                    'model_name': g.get('model_name') or '?',
                    'count': g.get('model_name_count') or g.get('__count') or 0,
                }
                for g in groups
            ]
            data['audited_models_count'] = len(AuditLog._get_audited_models())
        except Exception:
            _logger.debug('NC dashboard: audit metrics failed', exc_info=True)

        # --- Password expiry ---
        try:
            Users = self.env['res.users'].sudo()
            today = fields.Date.today()
            in_seven = today + timedelta(days=7)
            data['password_expired_count'] = Users.search_count([
                ('active', '=', True),
                ('nc_is_password_expired', '=', True),
            ])
            data['password_expiring_soon_count'] = Users.search_count([
                ('active', '=', True),
                ('nc_is_password_expired', '=', False),
                ('nc_password_expires_at', '!=', False),
                ('nc_password_expires_at', '>=', today),
                ('nc_password_expires_at', '<=', in_seven),
            ])
        except Exception:
            _logger.debug('NC dashboard: pw expiry failed', exc_info=True)

        # --- Sessions ---
        try:
            Session = self.env['nc.session.activity'].sudo()
            since = fields.Datetime.now() - timedelta(hours=24)
            data['recent_sessions_count'] = Session.search_count([
                ('create_date', '>=', since),
            ])
        except Exception:
            _logger.debug('NC dashboard: session count failed', exc_info=True)

        # --- Failed logins today (best effort) ---
        # TODO: nc_odoo_access_managment does not currently track failed
        # logins as a first-class model. Once available, populate here.
        data['failed_logins_today_count'] = 0

        # --- Top "hidden" models (most pack rules per model) ---
        try:
            ModelRule = self.env['nc.pack.model.rule'].sudo()
            groups = ModelRule.read_group(
                [('active', '=', True)],
                ['model_name'], ['model_name'],
                limit=5, orderby='__count desc',
            )
            data['top_hidden_models'] = [
                {
                    'model_name': g.get('model_name') or '?',
                    'rule_count': g.get('model_name_count') or g.get('__count') or 0,
                }
                for g in groups
            ]
        except Exception:
            _logger.debug('NC dashboard: top hidden models failed', exc_info=True)

        return data

    # JSON-serialised mirrors (handy if rendered in a static form view).
    top_hidden_models_json = fields.Text(compute='_compute_jsons', store=False)
    top_audited_models_json = fields.Text(compute='_compute_jsons', store=False)

    def _compute_jsons(self):
        for rec in self:
            data = self.get_dashboard_data()
            rec.top_hidden_models_json = json.dumps(
                data.get('top_hidden_models', []), default=str,
            )
            rec.top_audited_models_json = json.dumps(
                data.get('top_audited_models', []), default=str,
            )
