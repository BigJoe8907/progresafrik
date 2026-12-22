# -*- coding: utf-8 -*-
"""NC Access Pack.

The central model.  A pack groups together:

* a list of *profiles* (``nc.user.profile``) whose backing groups carry the
  underlying permissions,
* a list of *restriction rules* (menus, fields, buttons, filters, model
  CRUD, toolbar actions, record-domain rules),
* a list of *companies* on which the restrictions apply.

When a pack is created or updated the :class:`nc.view.builder` service
regenerates the inherited ``ir.ui.view`` records and ``ir.rule`` records
that materialise the restrictions.
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcAccessPack(models.Model):
    """Bundle of restriction rules applied to a set of profiles."""

    _name = 'nc.access.pack'
    _description = 'NC Access Pack'
    _inherit = ['mail.thread']
    _order = 'name'

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------
    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    color = fields.Integer(string='Colour Index')
    description = fields.Text(string='Description')

    company_ids = fields.Many2many(
        'res.company',
        'nc_pack_company_rel',
        'pack_id',
        'company_id',
        string='Companies',
        required=True,
        default=lambda self: self.env.company,
    )
    profile_ids = fields.Many2many(
        'nc.user.profile',
        'nc_pack_profile_rel',
        'pack_id',
        'profile_id',
        string='Profiles',
        required=True,
    )
    user_ids = fields.Many2many(
        'res.users',
        string='Users',
        compute='_compute_user_ids',
        store=True,
    )
    user_count = fields.Integer(
        string='# Users',
        compute='_compute_user_ids',
        store=True,
    )

    # Coarse toggles (whole-system flags) -------------------------------
    readonly_system = fields.Boolean(
        string='System-wide Read-Only',
        tracking=True,
        help='When ON, users of this pack cannot edit anything anywhere.',
    )
    hide_chatter = fields.Boolean(
        string='Hide Chatter',
        tracking=True,
        help='Hide the mail.thread chatter for users of this pack.',
    )
    disable_dev_mode = fields.Boolean(
        string='Disable Developer Mode',
        tracking=True,
        help='Prevent users of this pack from enabling developer tools.',
    )

    # Rule lines --------------------------------------------------------
    menu_rule_ids = fields.One2many('nc.pack.menu.rule', 'pack_id', string='Menu Rules')
    field_rule_ids = fields.One2many('nc.pack.field.rule', 'pack_id', string='Field Rules')
    button_rule_ids = fields.One2many('nc.pack.button.rule', 'pack_id', string='Button & Tab Rules')
    filter_rule_ids = fields.One2many('nc.pack.filter.rule', 'pack_id', string='Filter Rules')
    model_rule_ids = fields.One2many('nc.pack.model.rule', 'pack_id', string='Model CRUD Rules')
    action_rule_ids = fields.One2many('nc.pack.action.rule', 'pack_id', string='Toolbar Action Rules')
    domain_rule_ids = fields.One2many('nc.pack.domain.rule', 'pack_id', string='Domain Rules')

    # Reverse links to generated artefacts (useful for stat buttons) ----
    generated_view_ids = fields.One2many(
        'ir.ui.view', 'nc_pack_id', string='Generated Views', readonly=True,
    )
    # V19: cannot store FK on ir.rule (security pipeline conflict),
    # so we resolve generated rules at compute-time via name prefix.
    generated_rule_ids = fields.Many2many(
        'ir.rule', string='Generated Record Rules',
        compute='_compute_generated_rule_ids',
    )
    generated_rule_count = fields.Integer(
        compute='_compute_generated_rule_ids',
    )

    @api.depends('domain_rule_ids', 'domain_rule_ids.rule_id')
    def _compute_generated_rule_ids(self):
        IrRule = self.env['ir.rule'].sudo()
        for pack in self:
            if pack.id:
                prefix = 'NC_GEN/%s/' % pack.id
                rules = IrRule.search([('name', '=like', prefix + '%')])
            else:
                rules = IrRule
            pack.generated_rule_ids = rules
            pack.generated_rule_count = len(rules)

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('profile_ids', 'profile_ids.user_ids')
    def _compute_user_ids(self):
        for rec in self:
            users = rec.profile_ids.mapped('user_ids')
            rec.user_ids = users
            rec.user_count = len(users)

    # ------------------------------------------------------------------
    # CRUD — trigger view builder
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        packs = super().create(vals_list)
        try:
            self.env['nc.view.builder']._rebuild_all(packs)
        except Exception:
            _logger.exception('NC Access Pack: view rebuild failed on create')
        return packs

    def write(self, vals):
        result = super().write(vals)
        # Trigger the rebuild for any structurally-relevant change.
        rebuild_keys = {
            'active', 'profile_ids', 'company_ids',
            'readonly_system', 'hide_chatter', 'disable_dev_mode',
        }
        if rebuild_keys.intersection(vals):
            try:
                self.env['nc.view.builder']._rebuild_all(self)
            except Exception:
                _logger.exception('NC Access Pack: view rebuild failed on write')
        return result

    def unlink(self):
        # Cleanup generated views/rules first so we don't leave orphans.
        try:
            self.env['nc.view.builder']._cleanup_generated(self)
        except Exception:
            _logger.exception('NC Access Pack: cleanup failed on unlink')
        return super().unlink()

    def copy_data(self, default=None):
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        for rec, vals in zip(self, vals_list):
            if 'name' not in default:
                vals['name'] = _('%s (copy)') % (rec.name or '')
        return vals_list

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_activate(self):
        self.write({'active': True})

    def action_deactivate(self):
        self.write({'active': False})

    def action_view_users(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Users · %s') % self.name,
            'res_model': 'res.users',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.user_ids.ids)],
            'context': {'create': False},
        }

    def action_view_generated_views(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Generated Views'),
            'res_model': 'ir.ui.view',
            'view_mode': 'list,form',
            'domain': [('nc_pack_id', '=', self.id)],
        }

    def action_view_generated_rules(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Generated Record Rules'),
            'res_model': 'ir.rule',
            'view_mode': 'list,form',
            # V19: ir.rule has no nc_pack_id FK — use the name prefix
            # (see nc.view.builder._rebuild_domain_rules).
            'domain': [('name', '=like', 'NC_GEN/%s/%%' % self.id)],
        }

    def action_rebuild(self):
        """Manual rebuild from the form header — useful for debugging."""
        self.env['nc.view.builder']._rebuild_all(self)
        return True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _get_user_flags(self, user_id=None):
        """Return the coarse toggles of the active packs covering a user.

        Used by the HTTP layer (``ir.http._authenticate`` / ``session_info``).
        The flags are session-scoped, so they apply regardless of the
        active company.  System administrators are never restricted (same
        exemption as the RPC gate in ``controllers/dataset.py``).
        Defensive — returns an empty dict on any error.
        """
        try:
            user = self.env['res.users'].sudo().browse(user_id or self.env.uid)
            if not user.exists() or user.has_group('base.group_system'):
                return {}
            packs = self.sudo().search([
                ('active', '=', True),
                ('user_ids', 'in', user.id),
            ])
            # Per-model CRUD flags, merged across packs (most restrictive
            # wins).  Consumed by the JS patch through session_info.
            crud = {}
            for rule in packs.mapped('model_rule_ids').filtered('model_id'):
                entry = crud.setdefault(rule.model_id.model, {
                    'create': False, 'edit': False, 'delete': False,
                    'duplicate': False, 'export': False, 'upload': False,
                })
                ro = rule.model_readonly
                entry['create'] = entry['create'] or rule.hide_create or ro
                entry['edit'] = entry['edit'] or rule.hide_edit or ro
                entry['delete'] = entry['delete'] or rule.hide_delete or ro
                entry['duplicate'] = entry['duplicate'] or rule.hide_duplicate or ro
                entry['export'] = entry['export'] or rule.hide_export
                entry['upload'] = entry['upload'] or rule.hide_upload
            return {
                'readonly_system': any(packs.mapped('readonly_system')),
                'hide_chatter': any(packs.mapped('hide_chatter')),
                'disable_dev_mode': any(packs.mapped('disable_dev_mode')),
                'model_crud': crud,
                'upload_blocked_models': sorted(
                    m for m, e in crud.items() if e['upload']
                ),
            }
        except Exception:
            _logger.debug('_get_user_flags failed open', exc_info=True)
            return {}

    @api.model
    def get_hidden_action_keys(self, model):
        """Return the keys of toolbar actions to hide for the current user.

        Called from the Owl ``ActionMenus`` patch.  Defensive — must return
        an empty list when anything goes wrong (e.g., the module is loading
        or the user has no pack).

        :param str model: technical model name (e.g. ``sale.order``).
        :rtype: list[str]
        """
        try:
            if not model:
                return []
            user = self.env.user
            company = self.env.company
            packs = self.sudo().search([
                ('active', '=', True),
                ('user_ids', 'in', user.id),
                ('company_ids', 'in', company.id),
            ])
            if not packs:
                return []
            keys = set()
            # Toolbar action rule: hide by ir.actions.actions id.
            action_recs = packs.mapped('action_rule_ids').filtered(
                lambda r: not r.model_id or r.model_id.model == model
            ).mapped('action_ids')
            for action in action_recs:
                keys.add('action-%d' % action.id)
                keys.add(str(action.id))
            # Model rule: per-model hidden action list.
            model_rules = packs.mapped('model_rule_ids').filtered(
                lambda r: r.model_id and r.model_id.model == model
            )
            for action in model_rules.mapped('hidden_action_ids'):
                keys.add('action-%d' % action.id)
                keys.add(str(action.id))
            return list(keys)
        except Exception:
            _logger.debug('get_hidden_action_keys: defensive return []', exc_info=True)
            return []
