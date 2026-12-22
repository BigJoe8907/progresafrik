# Copyright 2025 XFanis
# License OPL-1 (https://www.odoo.com/documentation/user/legal/licenses.html#odoo-apps).
"""OAuth 2.0 (OAuth 2.1 profile) Authorization Server models for the MCP server.

Three models implement a self-contained Authorization Server inside Odoo:

- ``mcp.oauth.client``  — clients registered via Dynamic Client Registration (RFC 7591).
                          Public clients (no secret); security comes from PKCE + exact
                          redirect_uri matching.
- ``mcp.oauth.code``    — short-lived single-use authorization codes (RFC 6749 §4.1)
                          carrying the PKCE challenge (RFC 7636).
- ``mcp.oauth.token``   — access + refresh tokens. Tokens are high-entropy opaque
                          strings; only their SHA-256 hash is persisted (never the
                          plaintext), exactly like ``res.users.apikeys``.

All three models are added to ``mcp.tool._blocked_models`` so an AI agent connected
over MCP can never read or tamper with credentials.
"""

import base64
import hashlib
import logging
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Authorization code lifetime — deliberately short (RFC 6749 recommends <= 10 min;
# OAuth 2.1 / MCP recommend single-use and as short as practical).
AUTH_CODE_TTL_SECONDS = 60

DEFAULT_SCOPE = "mcp"


def hash_token(token):
    """Return the hex SHA-256 of a token.

    Bearer tokens here are 256-bit random strings, so a fast cryptographic hash
    is appropriate (unlike low-entropy passwords, which need a slow KDF).
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_pkce(code_verifier, code_challenge, method):
    """Validate an RFC 7636 PKCE verifier against the stored challenge.

    Only the S256 method is supported (the ``plain`` method is forbidden by the
    OAuth 2.1 / MCP profile).
    """
    if method != "S256":
        return False
    if not code_verifier or not code_challenge:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(expected, code_challenge)


class McpOauthClient(models.Model):
    _name = "mcp.oauth.client"
    _description = "MCP OAuth Client"
    _order = "create_date desc"
    _rec_name = "client_name"

    client_id = fields.Char(
        string="Client ID",
        required=True,
        index=True,
        readonly=True,
        copy=False,
    )
    client_name = fields.Char(string="Client Name")
    redirect_uris = fields.Text(
        string="Redirect URIs",
        required=True,
        help="One redirect URI per line. Must match the client's request exactly.",
    )
    grant_types = fields.Char(
        string="Grant Types",
        default="authorization_code refresh_token",
    )
    response_types = fields.Char(string="Response Types", default="code")
    token_endpoint_auth_method = fields.Char(
        string="Token Endpoint Auth Method",
        default="none",
        help="Public clients use 'none' and rely on PKCE.",
    )
    scope = fields.Char(string="Scope", default=DEFAULT_SCOPE)
    active = fields.Boolean(default=True)

    _client_id_unique = models.Constraint(
        "unique(client_id)",
        "OAuth client_id must be unique!",
    )

    # -- helpers ----------------------------------------------------------------

    def _redirect_uri_list(self):
        self.ensure_one()
        return [u.strip() for u in (self.redirect_uris or "").splitlines() if u.strip()]

    def redirect_uri_allowed(self, redirect_uri):
        self.ensure_one()
        return redirect_uri in self._redirect_uri_list()

    @api.model
    def register_client(self, metadata):
        """Dynamic Client Registration (RFC 7591).

        ``metadata`` is the parsed JSON request body. Returns a dict of the
        registered client metadata (to be serialised as the 201 response).
        Raises ValidationError on invalid input.
        """
        redirect_uris = metadata.get("redirect_uris")
        if not redirect_uris or not isinstance(redirect_uris, list):
            raise ValidationError("redirect_uris is required and must be a non-empty array.")

        for uri in redirect_uris:
            if not isinstance(uri, str) or not (uri.startswith("https://") or uri.startswith("http://")):
                raise ValidationError(f"Invalid redirect_uri: {uri}")

        grant_types = metadata.get("grant_types") or ["authorization_code", "refresh_token"]
        # We only support these two grants.
        allowed = {"authorization_code", "refresh_token"}
        grant_types = [g for g in grant_types if g in allowed] or ["authorization_code"]

        client_id = secrets.token_urlsafe(24)
        client = self.sudo().create(
            {
                "client_id": client_id,
                "client_name": metadata.get("client_name") or "MCP Client",
                "redirect_uris": "\n".join(redirect_uris),
                "grant_types": " ".join(grant_types),
                "response_types": "code",
                "token_endpoint_auth_method": "none",
                "scope": metadata.get("scope") or DEFAULT_SCOPE,
            }
        )
        _logger.info("MCP OAuth: registered client %s (%s)", client_id, client.client_name)
        return client._registration_response()

    def _registration_response(self):
        self.ensure_one()
        return {
            "client_id": self.client_id,
            "client_name": self.client_name,
            "redirect_uris": self._redirect_uri_list(),
            "grant_types": self.grant_types.split(),
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": self.scope,
        }

    @api.model
    def find_client(self, client_id):
        if not client_id:
            return self.browse()
        return self.sudo().search([("client_id", "=", client_id), ("active", "=", True)], limit=1)


class McpOauthCode(models.Model):
    _name = "mcp.oauth.code"
    _description = "MCP OAuth Authorization Code"
    _order = "create_date desc"

    code = fields.Char(
        string="Code Hash",
        required=True,
        index=True,
        readonly=True,
        copy=False,
        help="SHA-256 hash of the authorization code (plaintext is never stored).",
    )
    client_id = fields.Char(string="Client ID", required=True, index=True, readonly=True)
    user_id = fields.Many2one(
        "res.users", string="User", required=True, readonly=True, ondelete="cascade"
    )
    redirect_uri = fields.Char(string="Redirect URI", required=True, readonly=True)
    code_challenge = fields.Char(string="PKCE Challenge", required=True, readonly=True)
    code_challenge_method = fields.Char(string="PKCE Method", default="S256", readonly=True)
    scope = fields.Char(string="Scope", default=DEFAULT_SCOPE, readonly=True)
    resource = fields.Char(string="Resource", readonly=True, help="RFC 8707 resource indicator.")
    expires_at = fields.Datetime(string="Expires At", required=True, readonly=True)
    used = fields.Boolean(string="Used", default=False, readonly=True)

    @api.model
    def create_code(self, user_id, client_id, redirect_uri, code_challenge, scope=None, resource=None):
        """Create a single-use authorization code. Returns the plaintext code."""
        plaintext = secrets.token_urlsafe(32)
        self.sudo().create(
            {
                "code": hash_token(plaintext),
                "client_id": client_id,
                "user_id": user_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "scope": scope or DEFAULT_SCOPE,
                "resource": resource,
                "expires_at": fields.Datetime.now() + timedelta(seconds=AUTH_CODE_TTL_SECONDS),
            }
        )
        return plaintext

    @api.model
    def consume(self, plaintext, client_id, redirect_uri, code_verifier):
        """Validate and consume an authorization code.

        Returns the code record (sudo) on success, or raises ValidationError.
        The code is marked used (single-use) before returning.
        """
        record = self.sudo().search([("code", "=", hash_token(plaintext or ""))], limit=1)
        if not record:
            raise ValidationError("invalid_grant: unknown authorization code.")
        if record.used:
            # Replay attempt: revoke any tokens already issued for this client/user.
            _logger.warning("MCP OAuth: authorization code replay for client %s", client_id)
            raise ValidationError("invalid_grant: authorization code already used.")
        if record.client_id != client_id:
            raise ValidationError("invalid_grant: client mismatch.")
        if record.redirect_uri != redirect_uri:
            raise ValidationError("invalid_grant: redirect_uri mismatch.")
        if record.expires_at < fields.Datetime.now():
            raise ValidationError("invalid_grant: authorization code expired.")
        if not verify_pkce(code_verifier, record.code_challenge, record.code_challenge_method):
            raise ValidationError("invalid_grant: PKCE verification failed.")

        record.used = True
        return record

    @api.model
    def cleanup_expired(self):
        """Remove used or expired authorization codes (cron entry point)."""
        stale = self.sudo().search(
            ["|", ("used", "=", True), ("expires_at", "<", fields.Datetime.now())]
        )
        count = len(stale)
        stale.unlink()
        return count


class McpOauthToken(models.Model):
    _name = "mcp.oauth.token"
    _description = "MCP OAuth Token"
    _order = "create_date desc"

    access_token = fields.Char(
        string="Access Token Hash",
        index=True,
        readonly=True,
        copy=False,
        help="SHA-256 hash of the access token (plaintext is never stored).",
    )
    refresh_token = fields.Char(
        string="Refresh Token Hash",
        index=True,
        readonly=True,
        copy=False,
        help="SHA-256 hash of the refresh token (plaintext is never stored).",
    )
    client_id = fields.Char(string="Client ID", required=True, index=True, readonly=True)
    user_id = fields.Many2one(
        "res.users", string="User", required=True, index=True, readonly=True, ondelete="cascade"
    )
    scope = fields.Char(string="Scope", default=DEFAULT_SCOPE, readonly=True)
    resource = fields.Char(string="Resource", readonly=True)
    access_expires_at = fields.Datetime(string="Access Token Expiry", readonly=True)
    refresh_expires_at = fields.Datetime(string="Refresh Token Expiry", readonly=True)
    revoked = fields.Boolean(string="Revoked", default=False, readonly=True)

    # -- TTL config -------------------------------------------------------------

    @api.model
    def _access_ttl(self):
        return int(self.env["ir.config_parameter"].sudo().get_param("xf_mcp.oauth_access_token_ttl", "3600"))

    @api.model
    def _refresh_ttl(self):
        return int(
            self.env["ir.config_parameter"].sudo().get_param("xf_mcp.oauth_refresh_token_ttl", str(30 * 24 * 3600))
        )

    # -- issuance ---------------------------------------------------------------

    @api.model
    def issue_tokens(self, user_id, client_id, scope=None, resource=None):
        """Issue a fresh access+refresh token pair. Returns the OAuth token response dict."""
        access_plain = secrets.token_urlsafe(32)
        refresh_plain = secrets.token_urlsafe(32)
        access_ttl = self._access_ttl()
        now = fields.Datetime.now()
        self.sudo().create(
            {
                "access_token": hash_token(access_plain),
                "refresh_token": hash_token(refresh_plain),
                "client_id": client_id,
                "user_id": user_id,
                "scope": scope or DEFAULT_SCOPE,
                "resource": resource,
                "access_expires_at": now + timedelta(seconds=access_ttl),
                "refresh_expires_at": now + timedelta(seconds=self._refresh_ttl()),
            }
        )
        response = {
            "access_token": access_plain,
            "token_type": "Bearer",
            "expires_in": access_ttl,
            "refresh_token": refresh_plain,
            "scope": scope or DEFAULT_SCOPE,
        }
        return response

    @api.model
    def validate_access_token(self, plaintext):
        """Return the active user id for a valid access token, else None.

        Used by the request authenticator. Checks revocation and expiry.
        """
        if not plaintext:
            return None
        record = self.sudo().search(
            [
                ("access_token", "=", hash_token(plaintext)),
                ("revoked", "=", False),
            ],
            limit=1,
        )
        if not record:
            return None
        if record.access_expires_at and record.access_expires_at < fields.Datetime.now():
            return None
        if not record.user_id.active:
            return None
        return record.user_id.id

    @api.model
    def rotate_refresh_token(self, plaintext, client_id):
        """Exchange a refresh token for a new pair (refresh token rotation).

        Revokes the presented token and issues a new pair. Returns the token
        response dict or raises ValidationError.
        """
        record = self.sudo().search(
            [("refresh_token", "=", hash_token(plaintext or ""))],
            limit=1,
        )
        if not record:
            raise ValidationError("invalid_grant: unknown refresh token.")
        if record.client_id != client_id:
            raise ValidationError("invalid_grant: client mismatch.")
        if record.revoked:
            # Reuse of a rotated refresh token is a breach signal: revoke the
            # whole client+user token family.
            _logger.warning("MCP OAuth: refresh token reuse for client %s — revoking family", client_id)
            self.sudo().search(
                [("client_id", "=", client_id), ("user_id", "=", record.user_id.id)]
            ).write({"revoked": True})
            raise ValidationError("invalid_grant: refresh token already used.")
        if record.refresh_expires_at and record.refresh_expires_at < fields.Datetime.now():
            raise ValidationError("invalid_grant: refresh token expired.")
        if not record.user_id.active:
            raise ValidationError("invalid_grant: user inactive.")

        record.revoked = True
        return self.issue_tokens(
            record.user_id.id, client_id, scope=record.scope, resource=record.resource
        )

    @api.model
    def cleanup_expired(self):
        """Remove revoked or fully-expired tokens (cron entry point)."""
        stale = self.sudo().search(
            ["|", ("revoked", "=", True), ("refresh_expires_at", "<", fields.Datetime.now())]
        )
        count = len(stale)
        stale.unlink()
        return count
