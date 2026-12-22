# -*- coding: utf-8 -*-
"""Password policy enforcement on res.users."""
import logging
import re
from datetime import timedelta

from werkzeug.security import generate_password_hash, check_password_hash

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

SPECIAL_RE = re.compile(r'[^A-Za-z0-9]')


class ResUsers(models.Model):
    _inherit = 'res.users'

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _nc_pwd_policy(self):
        """Read the policy from ir.config_parameter."""
        ICP = self.env['ir.config_parameter'].sudo()

        def _int(key, default):
            try:
                return int(ICP.get_param(key, str(default)))
            except (TypeError, ValueError):
                return default

        def _bool(key):
            val = ICP.get_param(key, 'False')
            return str(val).lower() in ('1', 'true', 't', 'yes', 'on')

        return {
            'min_length': _int('nc_odoo_access_managment.pwd_min_length', 8),
            'require_upper': _bool('nc_odoo_access_managment.pwd_require_upper'),
            'require_lower': _bool('nc_odoo_access_managment.pwd_require_lower'),
            'require_digit': _bool('nc_odoo_access_managment.pwd_require_digit'),
            'require_special': _bool('nc_odoo_access_managment.pwd_require_special'),
            'history_count': _int('nc_odoo_access_managment.pwd_history_count', 0),
            'min_age_days': _int('nc_odoo_access_managment.pwd_min_age_days', 0),
        }

    @api.model
    def _nc_validate_password_strength(self, password):
        """Raise UserError if ``password`` doesn't satisfy the policy."""
        if not password:
            return
        policy = self._nc_pwd_policy()
        errors = []
        if policy['min_length'] and len(password) < policy['min_length']:
            errors.append(_(
                'Password must be at least %d characters long.'
            ) % policy['min_length'])
        if policy['require_upper'] and not re.search(r'[A-Z]', password):
            errors.append(_('Password must contain at least one uppercase letter.'))
        if policy['require_lower'] and not re.search(r'[a-z]', password):
            errors.append(_('Password must contain at least one lowercase letter.'))
        if policy['require_digit'] and not re.search(r'\d', password):
            errors.append(_('Password must contain at least one digit.'))
        if policy['require_special'] and not SPECIAL_RE.search(password):
            errors.append(_('Password must contain at least one special character.'))
        if errors:
            raise UserError('\n'.join(errors))

    def _nc_check_history(self, password):
        """Raise UserError if ``password`` is in the user's recent history."""
        self.ensure_one()
        policy = self._nc_pwd_policy()
        keep = policy['history_count']
        if not keep or not password:
            return
        History = self.env['nc.password.history'].sudo()
        recent = History.search(
            [('user_id', '=', self.id)],
            order='created_at desc',
            limit=keep,
        )
        for entry in recent:
            try:
                if entry.password_hash and check_password_hash(
                        entry.password_hash, password):
                    raise UserError(_(
                        'This password was used recently. '
                        'Please pick a different one.'
                    ))
            except UserError:
                raise
            except Exception:
                _logger.debug('NC password history check failed', exc_info=True)

    def _nc_check_min_age(self):
        """Raise UserError if user changes pw too soon after last change."""
        self.ensure_one()
        policy = self._nc_pwd_policy()
        days = policy['min_age_days']
        if not days:
            return
        last = self.nc_password_updated_at
        if not last:
            return
        next_allowed = last + timedelta(days=days)
        if fields.Datetime.now() < next_allowed:
            raise UserError(_(
                'You cannot change your password yet. '
                'Next change allowed on %s.'
            ) % fields.Datetime.to_string(next_allowed))

    def _nc_push_history(self, password):
        """Hash and store ``password`` in nc.password.history."""
        self.ensure_one()
        policy = self._nc_pwd_policy()
        if not policy['history_count'] or not password:
            return
        try:
            hashed = generate_password_hash(password)
        except Exception:
            _logger.exception('NC password history hashing failed')
            return
        self.env['nc.password.history'].sudo().create({
            'user_id': self.id,
            'password_hash': hashed,
        })

    # ------------------------------------------------------------------
    # CRUD overrides
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        # Validate strength on create as well.
        for vals in vals_list:
            pw = vals.get('password') or vals.get('new_password')
            if pw:
                self._nc_validate_password_strength(pw)
        users = super().create(vals_list)
        # Push history for new users
        for user, vals in zip(users, vals_list):
            pw = vals.get('password') or vals.get('new_password')
            if pw:
                try:
                    user._nc_push_history(pw)
                except Exception:
                    _logger.exception('NC history push on create failed')
        return users

    def write(self, vals):
        new_pw = vals.get('password') or vals.get('new_password')
        if new_pw:
            self._nc_validate_password_strength(new_pw)
            for user in self:
                # Don't enforce min-age / history when an admin resets
                # somebody else's password.
                if user.id == self.env.uid:
                    try:
                        user._nc_check_min_age()
                    except UserError:
                        raise
                try:
                    user._nc_check_history(new_pw)
                except UserError:
                    raise
        result = super().write(vals)
        if new_pw:
            for user in self:
                try:
                    user._nc_push_history(new_pw)
                except Exception:
                    _logger.exception('NC history push on write failed')
        return result
