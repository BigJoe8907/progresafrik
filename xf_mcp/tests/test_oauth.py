# Copyright 2025 XFanis
# License OPL-1 (https://www.odoo.com/documentation/user/legal/licenses.html#odoo-apps).

import base64
import hashlib
import secrets
from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

from ..models.mcp_oauth import hash_token, verify_pkce


def _pkce_pair():
    """Return (code_verifier, code_challenge) for the S256 method."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class TestMcpOauth(TransactionCase):
    """Unit tests for the OAuth 2.0 Authorization Server models."""

    def setUp(self):
        super().setUp()
        self.user = self.env.ref("base.user_admin")
        self.Client = self.env["mcp.oauth.client"]
        self.Code = self.env["mcp.oauth.code"]
        self.Token = self.env["mcp.oauth.token"]

    # -- helpers ---------------------------------------------------------------

    def _register(self):
        return self.Client.register_client(
            {
                "client_name": "Test Client",
                "redirect_uris": ["https://example.com/callback"],
            }
        )

    # -- PKCE primitives -------------------------------------------------------

    def test_pkce_s256_roundtrip(self):
        verifier, challenge = _pkce_pair()
        self.assertTrue(verify_pkce(verifier, challenge, "S256"))

    def test_pkce_rejects_wrong_verifier(self):
        _verifier, challenge = _pkce_pair()
        self.assertFalse(verify_pkce("wrong-verifier", challenge, "S256"))

    def test_pkce_rejects_plain_method(self):
        verifier, challenge = _pkce_pair()
        self.assertFalse(verify_pkce(verifier, challenge, "plain"))

    # -- Dynamic Client Registration -------------------------------------------

    def test_register_client_success(self):
        result = self._register()
        self.assertTrue(result["client_id"])
        self.assertEqual(result["token_endpoint_auth_method"], "none")
        self.assertIn("https://example.com/callback", result["redirect_uris"])

    def test_register_client_requires_redirect_uris(self):
        with self.assertRaises(ValidationError):
            self.Client.register_client({"client_name": "No Redirect"})

    def test_register_client_rejects_bad_redirect(self):
        with self.assertRaises(ValidationError):
            self.Client.register_client({"redirect_uris": ["ftp://nope"]})

    def test_redirect_uri_exact_match(self):
        client = self.Client.find_client(self._register()["client_id"])
        self.assertTrue(client.redirect_uri_allowed("https://example.com/callback"))
        self.assertFalse(client.redirect_uri_allowed("https://example.com/callback2"))

    # -- Authorization code flow -----------------------------------------------

    def test_full_authorization_code_flow(self):
        client_id = self._register()["client_id"]
        verifier, challenge = _pkce_pair()
        code = self.Code.create_code(
            user_id=self.user.id,
            client_id=client_id,
            redirect_uri="https://example.com/callback",
            code_challenge=challenge,
        )
        record = self.Code.consume(
            plaintext=code,
            client_id=client_id,
            redirect_uri="https://example.com/callback",
            code_verifier=verifier,
        )
        self.assertEqual(record.user_id, self.user)

        tokens = self.Token.issue_tokens(self.user.id, client_id, scope=record.scope)
        self.assertEqual(tokens["token_type"], "Bearer")
        uid = self.Token.validate_access_token(tokens["access_token"])
        self.assertEqual(uid, self.user.id)

    def test_code_is_single_use(self):
        client_id = self._register()["client_id"]
        verifier, challenge = _pkce_pair()
        code = self.Code.create_code(
            self.user.id, client_id, "https://example.com/callback", challenge
        )
        self.Code.consume(code, client_id, "https://example.com/callback", verifier)
        with self.assertRaises(ValidationError):
            self.Code.consume(code, client_id, "https://example.com/callback", verifier)

    def test_code_rejects_wrong_pkce(self):
        client_id = self._register()["client_id"]
        _verifier, challenge = _pkce_pair()
        code = self.Code.create_code(
            self.user.id, client_id, "https://example.com/callback", challenge
        )
        with self.assertRaises(ValidationError):
            self.Code.consume(code, client_id, "https://example.com/callback", "bad-verifier")

    def test_code_rejects_redirect_mismatch(self):
        client_id = self._register()["client_id"]
        verifier, challenge = _pkce_pair()
        code = self.Code.create_code(
            self.user.id, client_id, "https://example.com/callback", challenge
        )
        with self.assertRaises(ValidationError):
            self.Code.consume(code, client_id, "https://evil.com/callback", verifier)

    def test_code_expiry(self):
        client_id = self._register()["client_id"]
        verifier, challenge = _pkce_pair()
        code = self.Code.create_code(
            self.user.id, client_id, "https://example.com/callback", challenge
        )
        record = self.Code.sudo().search([("code", "=", hash_token(code))])
        record.expires_at = fields.Datetime.now() - timedelta(seconds=10)
        with self.assertRaises(ValidationError):
            self.Code.consume(code, client_id, "https://example.com/callback", verifier)

    # -- Token validation & rotation -------------------------------------------

    def test_validate_rejects_unknown_token(self):
        self.assertIsNone(self.Token.validate_access_token("not-a-real-token"))

    def test_validate_rejects_revoked_token(self):
        client_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        rec = self.Token.sudo().search([("access_token", "=", hash_token(tokens["access_token"]))])
        rec.revoked = True
        self.assertIsNone(self.Token.validate_access_token(tokens["access_token"]))

    def test_validate_rejects_expired_token(self):
        client_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        rec = self.Token.sudo().search([("access_token", "=", hash_token(tokens["access_token"]))])
        rec.access_expires_at = fields.Datetime.now() - timedelta(seconds=10)
        self.assertIsNone(self.Token.validate_access_token(tokens["access_token"]))

    def test_refresh_token_rotation(self):
        client_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        new_tokens = self.Token.rotate_refresh_token(tokens["refresh_token"], client_id)
        # New access token works…
        self.assertEqual(self.Token.validate_access_token(new_tokens["access_token"]), self.user.id)
        # …and the rotated refresh token is single-use.
        with self.assertRaises(ValidationError):
            self.Token.rotate_refresh_token(tokens["refresh_token"], client_id)

    def test_refresh_reuse_revokes_family(self):
        client_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        new_tokens = self.Token.rotate_refresh_token(tokens["refresh_token"], client_id)
        # Reusing the old (already-rotated) refresh token triggers a breach response:
        with self.assertRaises(ValidationError):
            self.Token.rotate_refresh_token(tokens["refresh_token"], client_id)
        # The whole family (including the freshly-issued token) is now revoked.
        self.assertIsNone(self.Token.validate_access_token(new_tokens["access_token"]))

    def test_refresh_rejects_client_mismatch(self):
        client_id = self._register()["client_id"]
        other_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        with self.assertRaises(ValidationError):
            self.Token.rotate_refresh_token(tokens["refresh_token"], other_id)

    # -- Cleanup ---------------------------------------------------------------

    def test_cleanup_removes_expired(self):
        client_id = self._register()["client_id"]
        tokens = self.Token.issue_tokens(self.user.id, client_id)
        rec = self.Token.sudo().search([("access_token", "=", hash_token(tokens["access_token"]))])
        rec.refresh_expires_at = fields.Datetime.now() - timedelta(seconds=10)
        removed = self.Token.cleanup_expired()
        self.assertGreaterEqual(removed, 1)
