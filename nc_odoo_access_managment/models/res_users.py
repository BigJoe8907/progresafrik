# -*- coding: utf-8 -*-
"""``res.users`` extension.

Features added here:

* **Profiles** — many-to-many to ``nc.user.profile``.
* **Computed access-pack list** — packs that include the user via any profile.
* **Password expiration** — last-update timestamp, expiry date, expired flag,
  cron sender, and credential-check hook that flags expired passwords.
* **Force login (impersonate)** — admin-only action that stashes the admin
  uid in the session and re-authenticates as the target user via a one-shot
  token.
* **Audit hooks** — global create/write/unlink hooks on every model that
  feed the audit log when the model is opted in (``ir.model.nc_audit_enabled``).

All V19-native: ``group_ids`` / ``all_group_ids``, ``_check_credentials``
returns the dict form, ``@api.model_create_multi`` on overrides, etc.
"""
import logging
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)


# Session keys used by the force-login flow.
SESSION_KEY_ADMIN_UID = 'nc_force_login_admin_uid'
SESSION_KEY_FORCE_TOKEN = 'nc_force_login_token'


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Internal keys that get written on every login / heartbeat.  We skip
    # auditing when the only keys touched belong to this set.
    _NC_AUDIT_NOISY_KEYS = frozenset({
        'login_date', 'last_login', '_last_login',
        'nc_password_updated_at', 'nc_is_password_expired',
        'nc_force_login_token',
    })

    # ------------------------------------------------------------------
    # Profile / pack relations
    # ------------------------------------------------------------------
    nc_profile_ids = fields.Many2many(
        'nc.user.profile',
        'nc_profile_user_rel',
        'user_id',
        'profile_id',
        string='Access Profiles',
    )
    nc_access_pack_ids = fields.Many2many(
        'nc.access.pack',
        string='Access Packs',
        compute='_compute_access_packs',
        store=False,
    )
    nc_is_admin = fields.Boolean(
        string='Is NC Admin',
        compute='_compute_is_admin',
        store=True,
    )

    # Password expiration -----------------------------------------------
    nc_password_updated_at = fields.Datetime(
        string='Password Last Updated',
        default=fields.Datetime.now,
        readonly=True,
    )
    nc_password_expires_at = fields.Date(
        string='Password Expires On',
        compute='_compute_password_expiry',
        store=True,
    )
    nc_is_password_expired = fields.Boolean(
        string='Password Expired',
        default=False,
        readonly=True,
        index=True,
    )

    # Session activity --------------------------------------------------
    nc_session_activity_ids = fields.One2many(
        'nc.session.activity', 'user_id', string='Session Activity',
    )
    nc_session_count = fields.Integer(
        string='# Sessions', compute='_compute_session_count',
    )

    # Force-login one-shot token (consumed at auth time) ----------------
    nc_force_login_token = fields.Char(
        string='Force-Login Token (one-shot)',
        copy=False, readonly=True,
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('nc_profile_ids')
    def _compute_access_packs(self):
        Pack = self.env['nc.access.pack'].sudo()
        for user in self:
            packs = Pack.search([
                ('profile_ids', 'in', user.nc_profile_ids.ids),
                ('active', '=', True),
            ])
            user.nc_access_pack_ids = packs

    @api.depends('group_ids')
    def _compute_is_admin(self):
        for user in self:
            try:
                user.nc_is_admin = user.has_group('base.group_system')
            except Exception:
                user.nc_is_admin = False

    @api.depends('nc_password_updated_at')
    def _compute_password_expiry(self):
        days = self._nc_password_expiry_days()
        for user in self:
            if not days or not user.nc_password_updated_at:
                user.nc_password_expires_at = False
            else:
                user.nc_password_expires_at = (
                    user.nc_password_updated_at + timedelta(days=days)
                ).date()

    @api.depends('nc_session_activity_ids')
    def _compute_session_count(self):
        for user in self:
            user.nc_session_count = len(user.nc_session_activity_ids)

    @api.model
    def _nc_password_expiry_days(self):
        """Return the configured expiry-in-days (0 = disabled)."""
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            return int(ICP.get_param('nc_odoo_access_managment.password_expire_days', '0'))
        except (TypeError, ValueError):
            return 0

    @api.model
    def _nc_password_min_length(self):
        """Return the configured minimum password length (0 = no check)."""
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            return int(ICP.get_param('nc_odoo_access_managment.password_min_length', '0'))
        except (TypeError, ValueError):
            return 0

    @api.model
    def _nc_validate_password(self, password):
        """Enforce the minimum-length policy on a plaintext password."""
        min_len = self._nc_password_min_length()
        if min_len and password and len(password) < min_len:
            raise ValidationError(
                _('Password must be at least %d characters long.') % min_len
            )

    # ------------------------------------------------------------------
    # CRUD overrides — password tracking and audit
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        for vals in vals_list:
            if 'password' in vals or 'new_password' in vals:
                self._nc_validate_password(
                    vals.get('password') or vals.get('new_password')
                )
                vals.setdefault('nc_password_updated_at', now)
                vals['nc_is_password_expired'] = False
        users = super().create(vals_list)
        if any('nc_profile_ids' in vals for vals in vals_list):
            users.sudo().mapped('nc_profile_ids')._sync_group_users()
        Audit = self.env['nc.audit.log'].sudo()
        for user, vals in zip(users, vals_list):
            safe = {k: v for k, v in vals.items()
                    if k not in ('password', 'new_password')}
            Audit._record('create', user, safe)
        return users

    def write(self, vals):
        if 'password' in vals or 'new_password' in vals:
            self._nc_validate_password(
                vals.get('password') or vals.get('new_password')
            )
            vals['nc_password_updated_at'] = fields.Datetime.now()
            vals['nc_is_password_expired'] = False
        # Profiles assigned/removed from the user form: capture the
        # before-state so deassigned profiles get their group resynced too.
        profiles_before = self.env['nc.user.profile'].sudo()
        if 'nc_profile_ids' in vals:
            profiles_before = self.sudo().mapped('nc_profile_ids')
        result = super().write(vals)
        if 'nc_profile_ids' in vals:
            (profiles_before | self.sudo().mapped('nc_profile_ids'))._sync_group_users()
        meaningful = set(vals) - self._NC_AUDIT_NOISY_KEYS
        if meaningful:
            Audit = self.env['nc.audit.log'].sudo()
            safe = {k: v for k, v in vals.items()
                    if k not in ('password', 'new_password')
                    and k not in self._NC_AUDIT_NOISY_KEYS}
            for user in self:
                Audit._record('write', user, safe)
        return result

    def unlink(self):
        Audit = self.env['nc.audit.log'].sudo()
        for user in self:
            Audit._record('unlink', user)
        return super().unlink()

    # ------------------------------------------------------------------
    # V19 credential check
    # ------------------------------------------------------------------
    def _check_credentials(self, credential, env):
        """V19 returns ``{'uid', 'auth_method', 'mfa'}``.

        We try the standard check first and fall back to the one-shot
        force-login token on ``AccessDenied``.  This preserves the
        standard MFA / logging path as the primary flow.
        """
        try:
            result = super()._check_credentials(credential, env)
        except AccessDenied:
            try:
                if (credential or {}).get('type') == 'password':
                    pw = credential.get('password')
                    if pw and self.nc_force_login_token \
                            and self.nc_force_login_token == pw:
                        self.sudo().write({'nc_force_login_token': False})
                        return {
                            'uid': self.id,
                            'auth_method': 'password',
                            'mfa': 'default',
                        }
            except Exception:
                _logger.exception('NC Force-Login token check failed')
            raise
        try:
            if self.nc_is_password_expired and request and getattr(request, 'session', None):
                request.session['nc_password_expired'] = True
        except Exception:
            _logger.debug('NC password-expiry session tagging failed', exc_info=True)
        return result

    # ------------------------------------------------------------------
    # Force login (impersonate)
    # ------------------------------------------------------------------
    def action_force_login(self):
        """Admin-only — re-authenticate the current request as ``self``.

        Security notes:

        * Only ``base.group_system`` members may invoke this.
        * The original admin uid is stored under
          :data:`SESSION_KEY_ADMIN_UID` so a future "revert" controller
          can restore the original session.
        * A short-lived one-shot token is written on the target user
          and used as the password in ``session.authenticate``; the
          token is consumed by :meth:`_check_credentials` above.
        """
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise UserError(_('Only system administrators may force-login.'))
        if self.id == self.env.uid:
            raise UserError(_('You are already this user.'))
        if request is None:
            raise UserError(_('Force-login must be called from a web request.'))

        token = secrets.token_urlsafe(32)
        self.sudo().write({'nc_force_login_token': token})

        try:
            request.session[SESSION_KEY_ADMIN_UID] = self.env.uid
            request.session[SESSION_KEY_FORCE_TOKEN] = token
        except Exception:
            _logger.exception('NC Force-Login: could not write to session')

        db = self.env.cr.dbname
        try:
            request.session.authenticate(
                db,
                {'login': self.login, 'password': token, 'type': 'password'},
            )
        except Exception:
            _logger.exception('NC Force-Login authentication failed')
            raise UserError(_('Force-login failed.  See server logs.'))

        return {
            'type': 'ir.actions.act_url',
            'url': '/odoo',
            'target': 'self',
        }

    # ------------------------------------------------------------------
    # Cron — password expiry warnings & enforcement
    # ------------------------------------------------------------------
    @api.model
    def _cron_check_password_expiry(self):
        """Iterate users, send reminders, flip the expired flag."""
        days = self._nc_password_expiry_days()
        if not days:
            return False
        today = fields.Date.context_today(self)
        domain = [
            ('active', '=', True),
            ('share', '=', False),
            ('nc_password_updated_at', '!=', False),
        ]
        users = self.search(domain)
        tpl_d7 = self.env.ref(
            'nc_odoo_access_managment.email_template_password_expire_d7',
            raise_if_not_found=False,
        )
        tpl_d1 = self.env.ref(
            'nc_odoo_access_managment.email_template_password_expire_d1',
            raise_if_not_found=False,
        )
        tpl_d0 = self.env.ref(
            'nc_odoo_access_managment.email_template_password_expired',
            raise_if_not_found=False,
        )
        sent = expired = 0
        for user in users:
            if not user.nc_password_expires_at:
                continue
            delta = (user.nc_password_expires_at - today).days
            template = None
            if delta == 7:
                template = tpl_d7
            elif delta == 1:
                template = tpl_d1
            elif delta <= 0:
                template = tpl_d0
                if not user.nc_is_password_expired:
                    user.sudo().write({'nc_is_password_expired': True})
                    expired += 1
            if template:
                try:
                    template.send_mail(user.id, force_send=False)
                    sent += 1
                except Exception:
                    _logger.exception(
                        'NC Password-Expiry email failed for %s', user.login,
                    )
        _logger.info(
            'NC Password-Expiry cron: %d reminders sent, %d users expired',
            sent, expired,
        )
        return True

    # ------------------------------------------------------------------
    # Action helpers
    # ------------------------------------------------------------------
    def action_view_session_activity(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Session Activity - %s', self.name),
            'res_model': 'nc.session.activity',
            'view_mode': 'list,form',
            'domain': [('user_id', '=', self.id)],
            'context': {'default_user_id': self.id},
        }

    def action_reset_password_expired(self):
        """Manually clear the "expired" flag — admin convenience."""
        if not self.env.user.has_group('base.group_system'):
            raise UserError(_('Only administrators can clear the expired flag.'))
        self.write({
            'nc_is_password_expired': False,
            'nc_password_updated_at': fields.Datetime.now(),
        })
