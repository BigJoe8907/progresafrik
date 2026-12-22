# -*- coding: utf-8 -*-
"""Session activity tracking.

Each login/logout creates one ``nc.session.activity`` record.  Logout time
and duration are filled in when the session ends — either via the
``/web/session/logout`` controller or by the cleanup cron.
"""
import logging
from datetime import timedelta

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcSessionActivity(models.Model):
    _name = 'nc.session.activity'
    _description = 'NC Session Activity'
    _order = 'login_at desc'
    _rec_name = 'user_id'

    user_id = fields.Many2one(
        'res.users', required=True, ondelete='cascade', index=True,
    )
    login = fields.Char(string='Login', readonly=True)
    login_at = fields.Datetime(
        string='Login Time', required=True, default=fields.Datetime.now, readonly=True,
    )
    logout_at = fields.Datetime(string='Logout Time', readonly=True)
    duration = fields.Float(
        string='Duration (hours)', compute='_compute_duration', store=True,
    )
    ip_address = fields.Char(string='IP', readonly=True)
    session_token = fields.Char(string='Session ID', readonly=True, index=True)
    user_agent = fields.Char(string='Browser', readonly=True)
    is_active = fields.Boolean(
        string='Active', compute='_compute_is_active', store=True, index=True,
    )
    force_logout = fields.Boolean(
        string='Force Logout Requested', default=False, readonly=True,
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('login_at', 'logout_at')
    def _compute_duration(self):
        for rec in self:
            if rec.login_at and rec.logout_at:
                delta = rec.logout_at - rec.login_at
                rec.duration = delta.total_seconds() / 3600.0
            else:
                rec.duration = 0.0

    @api.depends('logout_at', 'force_logout')
    def _compute_is_active(self):
        for rec in self:
            rec.is_active = not rec.logout_at and not rec.force_logout

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_force_logout(self):
        """Mark these sessions for forced logout.

        The actual session invalidation happens on the next request
        because Odoo's session store lives outside the transaction and we
        can't safely poke at it from here.  ``ir.http._authenticate``
        (models/ir_http.py) reads ``force_logout`` and kills the session
        on the next hit.
        """
        self.write({'force_logout': True, 'logout_at': fields.Datetime.now()})

    @api.model
    def _cron_cleanup_old(self):
        """Delete activity records older than 90 days."""
        threshold = fields.Datetime.now() - timedelta(days=90)
        old = self.search([('login_at', '<', threshold)])
        count = len(old)
        old.unlink()
        _logger.info('NC Session Activity: cleaned %d old records', count)
        return count

    @api.model
    def _log_login(self, user, request=None):
        """Record a fresh login.  Safe to call from controllers."""
        try:
            vals = {
                'user_id': user.id,
                'login': user.login,
                'login_at': fields.Datetime.now(),
            }
            if request is not None:
                vals['ip_address'] = getattr(request, 'httprequest', None) and \
                    request.httprequest.remote_addr or ''
                vals['user_agent'] = getattr(request, 'httprequest', None) and \
                    request.httprequest.user_agent.string[:255] or ''
                if hasattr(request, 'session') and getattr(request.session, 'sid', None):
                    vals['session_token'] = request.session.sid[:64]
            return self.sudo().create(vals)
        except Exception:
            _logger.exception('NC Session Activity: failed to log login')
            return self.browse()

    @api.model
    def _log_logout(self, user, session_token=None):
        try:
            domain = [('user_id', '=', user.id), ('logout_at', '=', False)]
            if session_token:
                domain.append(('session_token', '=', session_token[:64]))
            active = self.sudo().search(domain, limit=1)
            if active:
                active.write({'logout_at': fields.Datetime.now()})
        except Exception:
            _logger.exception('NC Session Activity: failed to log logout')
