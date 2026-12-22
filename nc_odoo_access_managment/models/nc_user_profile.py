# -*- coding: utf-8 -*-
"""NC User Profile.

A *profile* is a thin wrapper around ``res.groups`` enriched with a list of
users, activation dates, and a colour.  The actual permission carrier is the
backing group (``group_id``), accessed transparently through ``_inherits``.

:since: 19.0.1.0.0
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcUserProfile(models.Model):
    """A user profile = one ``res.groups`` + extra metadata."""

    _name = 'nc.user.profile'
    _description = 'NC User Profile'
    _inherits = {'res.groups': 'group_id'}
    _order = 'name'

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------
    group_id = fields.Many2one(
        'res.groups',
        string='Backing Group',
        required=True,
        ondelete='cascade',
        readonly=True,
        help='Internal res.groups record carrying the actual permissions.',
    )
    user_ids = fields.Many2many(
        'res.users',
        relation='nc_profile_user_rel',
        column1='profile_id',
        column2='user_id',
        string='Users',
    )
    date_from = fields.Date(
        string='Active From',
        help='Profile applies starting this date (null = always active).',
    )
    date_to = fields.Date(
        string='Active Until',
        help='Profile applies until this date inclusive (null = no expiry).',
    )
    is_active_now = fields.Boolean(
        string='Currently Active',
        compute='_compute_is_active_now',
        store=True,
    )
    color = fields.Integer(string='Colour Index', default=0)
    description = fields.Text(string='Description')

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('date_from', 'date_to')
    def _compute_is_active_now(self):
        today = fields.Date.context_today(self)
        for rec in self:
            from_ok = not rec.date_from or rec.date_from <= today
            to_ok = not rec.date_to or rec.date_to >= today
            rec.is_active_now = from_ok and to_ok

    @api.depends('name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.name or _('New Profile')

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Ensure backing ``res.groups`` exists.

        When the caller doesn't pass ``group_id`` we let ``_inherits`` build a
        fresh group automatically.

        V19: ``res.groups.category_id`` was removed.  We can no longer attach
        an ``ir.module.category`` to the backing group via a direct FK.  The
        profile category linkage (if needed) must be implemented on
        ``nc.user.profile`` itself, not the underlying ``res.groups``.
        """
        profiles = super().create(vals_list)
        profiles._sync_group_users()
        return profiles

    def write(self, vals):
        result = super().write(vals)
        if 'user_ids' in vals:
            self._sync_group_users()
        return result

    def _sync_group_users(self):
        """Mirror ``user_ids`` into the backing group's membership.

        Everything the view builder generates relies on group membership:
        ``groups="!…"`` attributes on buttons/tabs and the generated
        ``ir.rule`` records are all keyed on ``group_id`` — without this
        sync none of those restrictions match anyone.

        The backing group is owned by the profile (created via
        ``_inherits``), so its membership is fully managed here: users
        added to the profile join the group, users removed leave it.
        """
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        for profile in self:
            group = profile.group_id
            if not group:
                continue
            try:
                members = Users.search([('group_ids', 'in', group.id)])
                to_add = profile.user_ids - members
                to_remove = members - profile.user_ids
                if to_add:
                    to_add.sudo().write({'group_ids': [(4, group.id)]})
                if to_remove:
                    to_remove.sudo().write({'group_ids': [(3, group.id)]})
            except Exception:
                _logger.exception(
                    'NC Profile: group membership sync failed for %s',
                    profile.display_name,
                )

    def copy_data(self, default=None):
        """Append ``(copy)`` to name on duplicate."""
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        for rec, vals in zip(self, vals_list):
            if 'name' not in default:
                vals['name'] = _('%s (copy)') % (rec.name or '')
        return vals_list

    def unlink(self):
        """Also remove the backing groups so we don't leak permissions."""
        groups = self.mapped('group_id')
        result = super().unlink()
        groups.sudo().unlink()
        return result

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_view_users(self):
        """Open a list of users attached to this profile."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Users · %s', self.name),
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.user_ids.ids)],
            'context': {'create': False},
        }
