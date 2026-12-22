# -*- coding: utf-8 -*-
"""Authentication controller hooks.

Extends ``web.controllers.home.Home`` to:

* log a ``nc.session.activity`` entry on successful login,
* redirect users whose password is expired to the change-password page.

Force-logout enforcement is NOT here — sessions tagged ``force_logout``
are invalidated per-request by ``ir.http._authenticate`` (models/ir_http.py).
"""
import logging

from odoo import http
from odoo.http import request

try:
    from odoo.addons.web.controllers.home import Home
except ImportError:  # pragma: no cover — V19 path is `web.controllers.home`
    from odoo.addons.web.controllers.main import Home

_logger = logging.getLogger(__name__)


class NcHome(Home):
    """Login hooks for password expiry & session logging."""

    @http.route()
    def web_login(self, redirect=None, **kw):
        response = super().web_login(redirect=redirect, **kw)
        try:
            uid = getattr(request.session, 'uid', None)
            if uid:
                user = request.env['res.users'].sudo().browse(uid)
                # Log the session.
                request.env['nc.session.activity'].sudo()._log_login(user, request)
                # Redirect to password-change if expired.
                if user.nc_is_password_expired:
                    return request.redirect('/web/login/expired')
        except Exception:
            _logger.exception('NC web_login hook failed')
        return response

    @http.route('/web/login/expired', type='http', auth='user', website=False)
    def nc_password_expired_page(self, **kw):
        """Simple landing page nudging the user to change their password.

        We don't reimplement a wizard here — we just push them to the
        built-in profile screen with a banner-style query parameter.
        """
        return request.redirect('/odoo/settings#password_expired=1')

    @http.route()
    def web_logout(self, *args, **kwargs):
        try:
            uid = getattr(request.session, 'uid', None)
            sid = getattr(request.session, 'sid', None)
            if uid:
                user = request.env['res.users'].sudo().browse(uid)
                request.env['nc.session.activity'].sudo()._log_logout(user, sid)
        except Exception:
            _logger.exception('NC web_logout hook failed')
        return super().web_logout(*args, **kwargs)
