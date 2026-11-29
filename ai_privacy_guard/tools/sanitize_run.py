# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""State of a call to the engine."""

from dataclasses import dataclass, field as dataclass_field, replace

from odoo.api import Environment

from .policy_resolver import PolicyResolver
from .text_scrubber import TextScrubber, TextSettings
from .token_vault import TokenVault

REDACTED = "[REDACTED]"


@dataclass
class SanitizeRun:
    """State shared by the steps of a single call to the engine."""

    env: Environment
    vault: TokenVault
    # How to scrub the text of the record being processed.
    settings: TextSettings = dataclass_field(default_factory=TextSettings)
    masked: dict = dataclass_field(default_factory=dict)
    action_count: int = 0
    # ``(container, key, settings)`` of every outbound text still to be scrubbed.
    text_slots: list = dataclass_field(default_factory=list)
    # ``(mapping, settings)`` of every mapping whose keys are text.
    key_slots: list = dataclass_field(default_factory=list)
    _resolvers: dict = dataclass_field(default_factory=dict)

    @property
    def companies(self):
        """Return the companies whose protections apply.

        They include those of the records: switching company must not be a way
        to leave any of them out.
        """
        return self.env.company.browse({self.env.company.id, *self._resolvers})

    def resolver(self, record):
        """Return the resolver for the company the record belongs to.

        Switching company must not be a way to choose a laxer policy.
        """
        company = self.env.company
        if record._name == "res.company":
            company = record[:1] or company
        elif (
            "company_id" in record._fields
            and record._fields["company_id"].comodel_name == "res.company"
        ):
            company = record.sudo().company_id[:1] or company
        if company.id not in self._resolvers:
            self._resolvers[company.id] = PolicyResolver(self.env, company)
        return self._resolvers[company.id]

    def start_record(self, record):
        """Set how to scrub the text of a record."""
        policy = self.resolver(record).policy(record._name)
        # A model without policy may still mention values known to the session.
        self.settings = TextSettings(
            scan=not policy or policy.apply_on_free_text,
            extended=not policy or policy.extended_detection,
            # The record itself and what it is related to.
            contexts=(set(), set()),
            sources=((record._name, record.id, None),),
        )

    def mark(self, field_name, action):
        self.masked[field_name] = action
        self.action_count += 1

    def put_text(self, container, key, text, settings=None):
        container[key] = text
        if text:
            self.text_slots.append((container, key, settings or self.settings))

    def put_mapping(self, container, key):
        container[key] = {}
        self.key_slots.append((container[key], self.settings))
        return container[key]

    def add_context(self, record, token_id):
        """Note that a token is related to the record being processed."""
        if self.settings.contexts:
            own, related = self.settings.contexts
            is_own = self.settings.sources[0][:2] == (record._name, record.id)
            (own if is_own else related).add(token_id)

    def add_session_context(self):
        """Prefer the identities known so far over those found from now on."""
        known = self.vault.token_ids
        self.text_slots = [
            (container, key, replace(settings, contexts=(*settings.contexts, known)))
            for container, key, settings in self.text_slots
        ]
        self.settings = TextSettings()

    def extended_texts(self):
        """Return the texts, without repetitions, where entities are detected."""
        texts = [(slot[key], settings) for slot, key, settings in self.text_slots]
        for mapping, settings in self.key_slots:
            texts += [(key, settings) for key in mapping]
        return list(
            dict.fromkeys(
                text for text, settings in texts if settings.scan and settings.extended
            )
        )

    def scrub(self, detect):
        scrubber = TextScrubber(self.vault, REDACTED, detect)
        for container, key, settings in self.text_slots:
            original = container[key]
            container[key] = scrubber.scrub(original, settings)
            self.action_count += container[key] != original
        for mapping, settings in self.key_slots:
            items = list(mapping.items())
            mapping.clear()
            for key, value in items:
                mapping[scrubber.scrub(key, settings)] = value
