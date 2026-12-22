# -*- coding: utf-8 -*-
"""``ir.http`` extension — request-level pack enforcement.

Two pack toggles can only be enforced at HTTP-dispatch time:

* **Force logout** — when an admin flags a session
  (``nc.session.activity.force_logout``), the next request carrying that
  session token is logged out and rejected.
* **Disable developer mode** — users covered by an active pack with
  ``disable_dev_mode`` get ``session.debug`` stripped on every request,
  so ``?debug=1`` never sticks.

``session_info`` is also extended with the user's coarse pack flags so
the frontend can react (see ``static/src/js/chatter_patch.js``).
"""
import logging

from odoo import models
from odoo.http import request, SessionExpiredException

_logger = logging.getLogger(__name__)


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _authenticate(cls, endpoint):
        result = super()._authenticate(endpoint)
        cls._nc_enforce_force_logout()
        cls._nc_enforce_disable_dev_mode()
        return result

    # ------------------------------------------------------------------
    # Force logout
    # ------------------------------------------------------------------
    @classmethod
    def _nc_enforce_force_logout(cls):
        """Kill the current session if an admin flagged it for logout.

        Cheap: one indexed ``search_count`` on ``session_token`` per
        authenticated request.  Fails open — a broken check must never
        block legitimate traffic.
        """
        try:
            session = getattr(request, 'session', None)
            if not session or not getattr(session, 'uid', None):
                return
            sid = getattr(session, 'sid', None)
            if not sid:
                return
            flagged = request.env['nc.session.activity'].sudo().search_count([
                ('session_token', '=', sid[:64]),
                ('force_logout', '=', True),
            ], limit=1)
        except Exception:
            _logger.debug('NC force-logout check failed open', exc_info=True)
            return
        if flagged:
            session.logout(keep_db=True)
            raise SessionExpiredException('Session terminated by an administrator')

    # ------------------------------------------------------------------
    # Developer mode
    # ------------------------------------------------------------------
    @classmethod
    def _nc_enforce_disable_dev_mode(cls):
        """Strip ``session.debug`` for users of a dev-mode-disabled pack.

        Only queries the packs when debug is actually on, so the common
        case costs nothing.
        """
        try:
            session = getattr(request, 'session', None)
            if not session or not getattr(session, 'uid', None):
                return
            if not getattr(session, 'debug', ''):
                return
            flags = request.env['nc.access.pack'].sudo()._get_user_flags(session.uid)
            if flags.get('disable_dev_mode'):
                session.debug = ''
        except Exception:
            _logger.debug('NC dev-mode check failed open', exc_info=True)

    # ------------------------------------------------------------------
    # Frontend flags
    # ------------------------------------------------------------------
    def session_info(self):
        info = super().session_info()
        try:
            flags = self.env['nc.access.pack'].sudo()._get_user_flags(self.env.uid)
            info['nc_hide_chatter'] = bool(flags.get('hide_chatter'))
            info['nc_upload_blocked_models'] = flags.get('upload_blocked_models') or []
            info['nc_model_crud'] = flags.get('model_crud') or {}
            info['nc_readonly_system'] = bool(flags.get('readonly_system'))
            if flags.get('disable_dev_mode'):
                info['debug'] = ''
        except Exception:
            _logger.debug('NC session_info flags failed open', exc_info=True)
        return info
