# -*- coding: utf-8 -*-
"""Menu hiding via ``ir.ui.menu`` overrides.

Hiding a menu cleanly is genuinely awkward in Odoo: ``menu.groups_id`` is
a *whitelist* (groups allowed to see), not a blacklist, so removing access
requires removing groups — which would also affect users outside the pack.

Our approach: override ``ir.ui.menu._load_menus_blacklist()`` (the API
Odoo specifically provides for hiding menus from the loaded tree) and
also extend ``search()`` for callers that bypass ``load_menus`` (e.g.
some Studio / breadcrumb code paths).

Both overrides defer to a single helper that returns the menu ids hidden
for the *current* user.  The helper is defensive — anything raises ⇒ empty
set ⇒ default visibility.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _nc_hidden_menu_ids(self):
        """Return the set of menu ids the current user must not see."""
        try:
            user = self.env.user
            company = self.env.company
            packs = self.env['nc.access.pack'].sudo().search([
                ('active', '=', True),
                ('user_ids', 'in', user.id),
                ('company_ids', 'in', company.id),
            ])
            if not packs:
                return set()
            menus = packs.mapped('menu_rule_ids.menu_ids')
            return set(menus.ids)
        except Exception:
            _logger.debug('NC menu hide: defensive empty set', exc_info=True)
            return set()

    @api.model
    def _load_menus_blacklist(self):
        """Extend the core blacklist with NC-hidden menus."""
        try:
            blacklist = list(super()._load_menus_blacklist() or [])
        except Exception:
            blacklist = []
        blacklist.extend(self._nc_hidden_menu_ids())
        return blacklist

    @api.model
    def search(self, domain, offset=0, limit=None, order=None):
        """Filter out NC-hidden menus from any search call."""
        result = super().search(domain, offset=offset, limit=limit, order=order)
        hidden = self._nc_hidden_menu_ids()
        if hidden:
            result = result.filtered(lambda m: m.id not in hidden)
        return result
