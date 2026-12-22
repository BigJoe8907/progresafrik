# Copyright 2025 XFanis
# License OPL-1 (https://www.odoo.com/documentation/user/legal/licenses.html#odoo-apps).
"""OAuth 2.0 Authorization Server endpoints for the MCP server.

Implements the subset of OAuth 2.1 required by the MCP authorization spec:

- ``/.well-known/oauth-protected-resource``      RFC 9728 (Resource Server metadata)
- ``/.well-known/oauth-authorization-server``    RFC 8414 (Authorization Server metadata)
- ``/mcp/oauth/register``                        RFC 7591 (Dynamic Client Registration)
- ``/mcp/oauth/authorize``                        RFC 6749 §4.1 authorization endpoint + consent
- ``/mcp/oauth/token``                            RFC 6749 §4.1.3 / §6 (code + refresh grants)

Odoo itself is the Authorization Server. The ``/authorize`` endpoint reuses the
standard Odoo web login (``auth="user"``) for end-user authentication and shows a
QWeb consent screen before minting an authorization code.
"""

import base64
import binascii
import json
import logging
import time
from urllib.parse import urlencode, urlparse

from werkzeug.wrappers import Response as WerkzeugResponse

from odoo import http
from odoo.exceptions import ValidationError
from odoo.http import request
from odoo.tools import hmac as odoo_hmac
from odoo.tools import consteq
from odoo.tools.convert import str2bool

_logger = logging.getLogger(__name__)

SCOPES_SUPPORTED = ["mcp"]

# Consent token lifetime — the user must approve within this window.
CONSENT_TOKEN_TTL_SECONDS = 600
_CONSENT_SCOPE = "xf_mcp_oauth_consent"


def _make_consent_token(user_id, client_id, redirect_uri, code_challenge, scope, resource):
    """Build a signed, self-contained consent token (no server-side state).

    The decision endpoint can be reached without the Odoo session cookie (the
    POST originates from a third-party OAuth flow), so consent is carried in an
    HMAC-signed payload rather than relying on Odoo's CSRF/session machinery.
    Forgery is impossible without the database secret, and the token can only be
    obtained from the authenticated /authorize response (which an attacker
    cannot read cross-origin) — so it also defeats CSRF.
    """
    payload = {
        "uid": user_id,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "scope": scope or "mcp",
        "resource": resource or "",
        "exp": int(time.time()) + CONSENT_TOKEN_TTL_SECONDS,
    }
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True).encode()).decode()
    signature = odoo_hmac(request.env(su=True), _CONSENT_SCOPE, payload_b64)
    return f"{payload_b64}.{signature}"


def _verify_consent_token(token):
    """Verify a consent token. Returns the payload dict, or None if invalid/expired."""
    if not token or "." not in token:
        return None
    payload_b64, signature = token.rsplit(".", 1)
    expected = odoo_hmac(request.env(su=True), _CONSENT_SCOPE, payload_b64)
    if not consteq(signature, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode()).decode())
    except (ValueError, binascii.Error):
        return None
    if payload.get("exp", 0) < int(time.time()):
        return None
    return payload


def _base_url():
    return request.httprequest.host_url.rstrip("/")


def _resource_url():
    return _base_url() + "/mcp"


def _oauth_enabled():
    return str2bool(request.env["ir.config_parameter"].sudo().get_param("xf_mcp.oauth_enabled", "True"))


def _cors_headers():
    origin = request.httprequest.headers.get("Origin", "")
    return {
        "Access-Control-Allow-Origin": origin or "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept",
        "Access-Control-Max-Age": "86400",
    }


def _json_response(payload, status=200, extra_headers=None):
    headers = {"Content-Type": "application/json", "Cache-Control": "no-store"}
    headers.update(_cors_headers())
    if extra_headers:
        headers.update(extra_headers)
    response = request.make_response(json.dumps(payload), headers=list(headers.items()))
    response.status_code = status
    return response


def _oauth_error(error, description=None, status=400):
    payload = {"error": error}
    if description:
        payload["error_description"] = description
    return _json_response(payload, status=status)


def _read_params():
    """Read parameters from form body (preferred) then JSON body then query string."""
    params = {}
    params.update(request.httprequest.args.to_dict())
    if request.httprequest.form:
        params.update(request.httprequest.form.to_dict())
    elif request.httprequest.data:
        try:
            body = json.loads(request.httprequest.data.decode("utf-8"))
            if isinstance(body, dict):
                params.update(body)
        except (ValueError, UnicodeDecodeError):
            pass
    return params


def _append_query(url, params):
    sep = "&" if urlparse(url).query else "?"
    return f"{url}{sep}{urlencode(params)}"


class McpOauthController(http.Controller):
    # -------------------------------------------------------------------------
    # Discovery metadata
    # -------------------------------------------------------------------------

    @http.route(
        [
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ],
        type="http",
        auth="none",
        methods=["GET", "OPTIONS"],
        csrf=False,
        save_session=False,
    )
    def protected_resource_metadata(self, **_kwargs):
        if request.httprequest.method == "OPTIONS":
            return _json_response({}, status=204)
        if not _oauth_enabled():
            return _json_response({"error": "not_found"}, status=404)
        return _json_response(
            {
                "resource": _resource_url(),
                "authorization_servers": [_base_url()],
                "scopes_supported": SCOPES_SUPPORTED,
                "bearer_methods_supported": ["header"],
                "resource_documentation": "https://odoo-addons.xfanis.dev/apps/modules/19.0/xf_mcp",
            }
        )

    @http.route(
        [
            "/.well-known/oauth-authorization-server",
            "/.well-known/oauth-authorization-server/mcp",
        ],
        type="http",
        auth="none",
        methods=["GET", "OPTIONS"],
        csrf=False,
        save_session=False,
    )
    def authorization_server_metadata(self, **_kwargs):
        if request.httprequest.method == "OPTIONS":
            return _json_response({}, status=204)
        if not _oauth_enabled():
            return _json_response({"error": "not_found"}, status=404)
        base = _base_url()
        return _json_response(
            {
                "issuer": base,
                "authorization_endpoint": f"{base}/mcp/oauth/authorize",
                "token_endpoint": f"{base}/mcp/oauth/token",
                "registration_endpoint": f"{base}/mcp/oauth/register",
                "scopes_supported": SCOPES_SUPPORTED,
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
        )

    # -------------------------------------------------------------------------
    # Dynamic Client Registration (RFC 7591)
    # -------------------------------------------------------------------------

    @http.route(
        "/mcp/oauth/register",
        type="http",
        auth="none",
        methods=["POST", "OPTIONS"],
        csrf=False,
        save_session=False,
    )
    def register(self, **_kwargs):
        if request.httprequest.method == "OPTIONS":
            return _json_response({}, status=204)
        if not _oauth_enabled():
            return _oauth_error("access_denied", "OAuth is disabled.", status=403)
        try:
            metadata = json.loads(request.httprequest.data.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return _oauth_error("invalid_client_metadata", "Body must be valid JSON.")
        try:
            result = request.env["mcp.oauth.client"].register_client(metadata)
        except ValidationError as e:
            return _oauth_error("invalid_client_metadata", str(e))
        return _json_response(result, status=201)

    # -------------------------------------------------------------------------
    # Authorization endpoint (RFC 6749 §4.1) — reuses Odoo web login
    # -------------------------------------------------------------------------

    @http.route(
        "/mcp/oauth/authorize",
        type="http",
        auth="user",
        methods=["GET"],
        csrf=False,
        website=False,
    )
    def authorize(self, **kwargs):
        if not _oauth_enabled():
            return request.not_found()

        validation = self._validate_authorize_request(kwargs)
        if isinstance(validation, WerkzeugResponse):
            return validation
        client, redirect_uri, state = validation

        # Enforce MCP group membership.
        if not request.env.user.has_group("xf_mcp.group_mcp_user"):
            return self._authorize_redirect_error(
                redirect_uri, state, "access_denied", "User is not a member of the MCP group."
            )

        consent_token = _make_consent_token(
            user_id=request.env.user.id,
            client_id=client.client_id,
            redirect_uri=redirect_uri,
            code_challenge=kwargs.get("code_challenge", ""),
            scope=kwargs.get("scope") or "mcp",
            resource=kwargs.get("resource") or _resource_url(),
        )

        require_consent = str2bool(
            request.env["ir.config_parameter"].sudo().get_param("xf_mcp.oauth_require_consent", "True")
        )
        if not require_consent:
            return self._issue_code_and_redirect(
                user_id=request.env.user.id,
                client_id=client.client_id,
                redirect_uri=redirect_uri,
                code_challenge=kwargs.get("code_challenge", ""),
                scope=kwargs.get("scope") or "mcp",
                resource=kwargs.get("resource") or _resource_url(),
                state=state,
            )

        # Render the consent screen. Decision is POSTed back to /authorize/decision
        # with the signed consent_token (no Odoo CSRF / session cookie required).
        return request.render(
            "xf_mcp.oauth_consent",
            {
                "client_name": client.client_name,
                "scope": kwargs.get("scope") or "mcp",
                "user_name": request.env.user.name,
                "consent_token": consent_token,
                "state": state,
            },
        )

    @http.route(
        "/mcp/oauth/authorize/decision",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
        website=False,
    )
    def authorize_decision(self, **kwargs):
        if not _oauth_enabled():
            return request.not_found()

        payload = _verify_consent_token(kwargs.get("consent_token"))
        if not payload:
            return _oauth_error("invalid_request", "Invalid or expired consent token.", status=400)

        redirect_uri = payload["redirect_uri"]
        state = kwargs.get("state", "")

        if kwargs.get("decision") != "approve":
            return self._authorize_redirect_error(
                redirect_uri, state, "access_denied", "The user denied the request."
            )
        return self._issue_code_and_redirect(
            user_id=payload["uid"],
            client_id=payload["client_id"],
            redirect_uri=redirect_uri,
            code_challenge=payload["code_challenge"],
            scope=payload.get("scope") or "mcp",
            resource=payload.get("resource") or _resource_url(),
            state=state,
        )

    def _validate_authorize_request(self, params):
        """Validate common authorize params.

        Returns (client, redirect_uri, state) tuple, or an error Response.
        Per RFC 6749, redirect_uri/client_id errors must NOT redirect (to avoid
        open redirects); they are shown directly.
        """
        client_id = params.get("client_id")
        redirect_uri = params.get("redirect_uri")
        client = request.env["mcp.oauth.client"].find_client(client_id)
        if not client:
            return _oauth_error("invalid_request", "Unknown client_id.", status=400)
        if not redirect_uri or not client.redirect_uri_allowed(redirect_uri):
            return _oauth_error("invalid_request", "redirect_uri not registered for this client.", status=400)

        state = params.get("state", "")
        # Beyond this point errors can be redirected back to the client safely.
        if params.get("response_type") != "code":
            return self._authorize_redirect_error(
                redirect_uri, state, "unsupported_response_type", "Only response_type=code is supported."
            )
        if params.get("code_challenge_method", "S256") != "S256":
            return self._authorize_redirect_error(
                redirect_uri, state, "invalid_request", "Only PKCE S256 is supported."
            )
        if not params.get("code_challenge"):
            return self._authorize_redirect_error(
                redirect_uri, state, "invalid_request", "PKCE code_challenge is required."
            )
        return client, redirect_uri, state

    def _issue_code_and_redirect(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, user_id, client_id, redirect_uri, code_challenge, scope, resource, state
    ):
        code = request.env["mcp.oauth.code"].create_code(
            user_id=user_id,
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            scope=scope or "mcp",
            resource=resource or _resource_url(),
        )
        redirect_params = {"code": code}
        if state:
            redirect_params["state"] = state
        return request.redirect(_append_query(redirect_uri, redirect_params), local=False)

    def _authorize_redirect_error(self, redirect_uri, state, error, description):
        params = {"error": error, "error_description": description}
        if state:
            params["state"] = state
        return request.redirect(_append_query(redirect_uri, params), local=False)

    # -------------------------------------------------------------------------
    # Token endpoint (RFC 6749 §4.1.3 + §6)
    # -------------------------------------------------------------------------

    @http.route(
        "/mcp/oauth/token",
        type="http",
        auth="none",
        methods=["POST", "OPTIONS"],
        csrf=False,
        save_session=False,
    )
    def token(self, **_kwargs):
        if request.httprequest.method == "OPTIONS":
            return _json_response({}, status=204)
        if not _oauth_enabled():
            return _oauth_error("invalid_request", "OAuth is disabled.", status=403)

        params = _read_params()
        grant_type = params.get("grant_type")

        try:
            if grant_type == "authorization_code":
                return self._grant_authorization_code(params)
            if grant_type == "refresh_token":
                return self._grant_refresh_token(params)
            return _oauth_error("unsupported_grant_type", f"Unsupported grant_type: {grant_type}")
        except ValidationError as e:
            msg = str(e)
            # Map "<error_code>: detail" → OAuth error code.
            error_code = msg.split(":", 1)[0].strip() if ":" in msg else "invalid_grant"
            return _oauth_error(error_code, msg)

    def _grant_authorization_code(self, params):
        client_id = params.get("client_id")
        client = request.env["mcp.oauth.client"].find_client(client_id)
        if not client:
            return _oauth_error("invalid_client", "Unknown client_id.", status=401)

        record = request.env["mcp.oauth.code"].consume(
            plaintext=params.get("code"),
            client_id=client_id,
            redirect_uri=params.get("redirect_uri"),
            code_verifier=params.get("code_verifier"),
        )
        tokens = request.env["mcp.oauth.token"].issue_tokens(
            user_id=record.user_id.id,
            client_id=client_id,
            scope=record.scope,
            resource=record.resource,
        )
        return _json_response(tokens)

    def _grant_refresh_token(self, params):
        client_id = params.get("client_id")
        client = request.env["mcp.oauth.client"].find_client(client_id)
        if not client:
            return _oauth_error("invalid_client", "Unknown client_id.", status=401)
        tokens = request.env["mcp.oauth.token"].rotate_refresh_token(
            plaintext=params.get("refresh_token"),
            client_id=client_id,
        )
        return _json_response(tokens)
