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

DEFAULT_TTL_MINUTES = 60


class AiPrivacySession(models.Model):
    _name = "ai.privacy.session"
    _description = "AI Privacy Session"
    _order = "expire_at desc, id desc"

    key = fields.Char(required=True, index=True)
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

    _key_uniq = models.Constraint(
        "UNIQUE(key)",
        "Privacy session key must be unique.",
    )

    @api.model
    def _get_fernet(self):
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret") or ""
        digest = hmac.new(
            secret.encode("utf-8"),
            b"ai_privacy_guard.session",
            hashlib.sha256,
        ).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    @api.model
    def _get_ttl_minutes(self):
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("ai_privacy_guard.session_ttl_minutes", DEFAULT_TTL_MINUTES)
        )
        try:
            ttl = int(raw)
        except (TypeError, ValueError):
            ttl = DEFAULT_TTL_MINUTES
        return max(ttl, 1)

    @api.model
    def _next_expiry(self):
        return fields.Datetime.now() + timedelta(minutes=self._get_ttl_minutes())

    @api.model
    def _encrypt_data(self, data):
        serialized = json.dumps(data, ensure_ascii=False).encode("utf-8")
        return self._get_fernet().encrypt(serialized).decode("ascii")

    @api.model
    def _decrypt_data(self, token_str):
        try:
            raw = self._get_fernet().decrypt(token_str.encode("ascii"))
        except InvalidToken as err:
            raise UserError(self.env._("Privacy session payload could not be decrypted.")) from err
        return json.loads(raw.decode("utf-8"))

    @api.model
    def _create_session(self, data):
        key = secrets.token_urlsafe(24)
        self.sudo().create(
            {
                "key": key,
                "user_id": self.env.uid,
                "company_id": self.env.company.id,
                "payload": self._encrypt_data(data),
                "expire_at": self._next_expiry(),
            }
        )
        return key

    @api.model
    def _get_valid_session_record(self, key):
        now = fields.Datetime.now()
        session = self.sudo().search(
            [("key", "=", key), ("expire_at", ">", now)],
            limit=1,
        )
        if not session:
            raise UserError(self.env._("Privacy session not found or expired."))
        if session.user_id.id != self.env.uid:
            raise AccessError(
                self.env._("You are not allowed to access another user's privacy session.")
            )
        return session

    @api.model
    def _read_session(self, key):
        session = self._get_valid_session_record(key)
        data = self._decrypt_data(session.payload)
        session.sudo().write({"expire_at": self._next_expiry()})
        return data

    @api.model
    def _write_session(self, key, data):
        session = self._get_valid_session_record(key)
        session.sudo().write(
            {
                "payload": self._encrypt_data(data),
                "expire_at": self._next_expiry(),
            }
        )

    @api.model
    def _gc_expired(self):
        expired = self.sudo().search([("expire_at", "<=", fields.Datetime.now())])
        if expired:
            expired.unlink()
        return True
