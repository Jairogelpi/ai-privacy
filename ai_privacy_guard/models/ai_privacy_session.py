# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import base64
import hashlib
import hmac
import json
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.constants import GC_UNLINK_LIMIT

from ..tools.params import get_positive_int

DEFAULT_TTL_MINUTES = 60


class AiPrivacySession(models.Model):
    _name = "ai.privacy.session"
    _description = "AI Privacy Session"
    _order = "expire_at desc, id desc"

    key_digest = fields.Char(
        required=True,
        help="SHA-256 of the session key. The key itself is only known by the caller.",
    )
    user_id = fields.Many2one(
        "res.users",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        ondelete="cascade",
    )
    payload = fields.Text(required=True)
    expire_at = fields.Datetime(required=True, index=True)

    _key_digest_uniq = models.Constraint(
        "UNIQUE(key_digest)",
        "Privacy session key must be unique.",
    )

    @api.model
    def _hash_key(self, key):
        return hashlib.sha256(key.encode()).hexdigest()

    @api.model
    def _get_fernet(self, key):
        """Return the cipher of a session.

        Both the database secret and the session key are needed to decrypt, so
        a database dump alone does not reveal the payloads.
        """
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret")
        if not secret:
            raise UserError(
                self.env._(
                    "The database secret is missing: sessions cannot be encrypted."
                )
            )
        digest = hmac.new(
            secret.encode(),
            f"ai_privacy_guard.session:{key}".encode(),
            hashlib.sha256,
        ).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    @api.model
    def _get_ttl_minutes(self):
        return get_positive_int(
            self.env, "ai_privacy_guard.session_ttl_minutes", DEFAULT_TTL_MINUTES
        )

    @api.model
    def _next_expiry(self):
        return fields.Datetime.now() + timedelta(minutes=self._get_ttl_minutes())

    @api.model
    def _encrypt_data(self, key, data):
        serialized = json.dumps(data, ensure_ascii=False).encode("utf-8")
        return self._get_fernet(key).encrypt(serialized).decode("ascii")

    @api.model
    def _decrypt_data(self, key, payload):
        try:
            raw = self._get_fernet(key).decrypt(payload.encode("ascii"))
        except InvalidToken as err:
            raise UserError(
                self.env._("Privacy session payload could not be decrypted.")
            ) from err
        return json.loads(raw.decode("utf-8"))

    @api.model
    def _create_session(self, data):
        key = secrets.token_urlsafe(24)
        self.sudo().create(
            {
                "key_digest": self._hash_key(key),
                "user_id": self.env.uid,
                "company_id": self.env.company.id,
                "payload": self._encrypt_data(key, data),
                "expire_at": self._next_expiry(),
            }
        )
        return key

    @api.model
    def _get_valid_session_record(self, key):
        if not isinstance(key, str):
            raise UserError(self.env._("Privacy session not found or expired."))
        now = fields.Datetime.now()
        session = self.sudo().search(
            [("key_digest", "=", self._hash_key(key)), ("expire_at", ">", now)],
            limit=1,
        )
        if not session:
            raise UserError(self.env._("Privacy session not found or expired."))
        if session.user_id.id != self.env.uid:
            raise AccessError(
                self.env._(
                    "You are not allowed to access another user's privacy session."
                )
            )
        return session

    @api.model
    def _read_session(self, key):
        session = self._get_valid_session_record(key)
        data = self._decrypt_data(key, session.payload)
        session.write({"expire_at": self._next_expiry()})
        return data

    @api.model
    def _write_session(self, key, data):
        session = self._get_valid_session_record(key)
        session.write(
            {
                "payload": self._encrypt_data(key, data),
                "expire_at": self._next_expiry(),
            }
        )

    @api.autovacuum
    def _gc_expired(self):
        expired = self.sudo().search(
            [("expire_at", "<=", fields.Datetime.now())], limit=GC_UNLINK_LIMIT
        )
        expired.unlink()
        return len(expired), len(expired) == GC_UNLINK_LIMIT  # done, remaining
