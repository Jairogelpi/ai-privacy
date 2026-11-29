# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Resolution of the masking rule that applies to a field."""

import re
from dataclasses import dataclass, field as dataclass_field

from .field_types import DATE_TYPES, NUMERIC_TYPES, TEXT_TYPES

# Credentials by naming convention, e.g. ``password`` or ``access_token``.
CREDENTIAL_RE = re.compile(
    r"(?:^|_)(?:password|passwd|passkey|secret|token|api_?key|private_key)(?:$|_)"
)

# What happens to models without policy: "block" or "scrub".
UNPROTECTED_PARAM = "ai_privacy_guard.models_without_policy"
# Reference data, whose labels say nothing about anybody.
PUBLIC_LABEL_MODELS = frozenset(
    {
        "ir.model",
        "res.company",
        "res.country",
        "res.country.group",
        "res.country.state",
        "res.currency",
        "res.lang",
        "uom.uom",
    }
)

DEFAULT_PREFIX = "TOKEN"
DEFAULT_BUCKET_SIZE = 1000.0

# Which kinds of sources can reveal their value through a computed field.
DERIVABLE_SOURCES = {
    **dict.fromkeys(TEXT_TYPES, TEXT_TYPES | NUMERIC_TYPES | DATE_TYPES),
    **dict.fromkeys(NUMERIC_TYPES, NUMERIC_TYPES),
    **dict.fromkeys(DATE_TYPES, DATE_TYPES),
}


@dataclass(frozen=True)
class MaskingRule:
    action: str
    prefix: str = DEFAULT_PREFIX
    bucket_size: float = DEFAULT_BUCKET_SIZE
    # True when blocked only for not being listed in an allow-list policy.
    implicit: bool = False

    @property
    def protects(self):
        return self.action not in ("allow", "allow_label")


@dataclass(frozen=True)
class ResolvedPolicy:
    mode: str
    apply_on_free_text: bool
    extended_detection: bool
    rules: dict = dataclass_field(default_factory=dict)


IMPLICIT_BLOCK = MaskingRule("block", implicit=True)
CREDENTIAL_BLOCK = MaskingRule("block")


class PolicyResolver:
    """Resolve and memoize policies and rules during one engine call.

    A field gets, in order: its own rule; a block if it holds credentials; the
    rule of the field it is related to; the allow-list default; and the rule
    derived from the protected fields it is computed from, so that e.g.
    ``email_normalized`` is not a way around a rule on ``email``.
    """

    def __init__(self, env, company):
        self.env = env
        self.company = company
        self._policies = {}
        self._rules = {}

    # -- Policies ---------------------------------------------------------

    def policy(self, model_name):
        if model_name not in self._policies:
            self._policies[model_name] = self._load_policy(model_name)
        return self._policies[model_name]

    def _load_policy(self, model_name):
        company = self.company
        policies = (
            self.env["ai.privacy.policy"]
            .sudo()
            .search(
                [
                    ("model", "=", model_name),
                    ("company_id", "in", [company.id, False]),
                ]
            )
        )
        # A company-specific policy replaces the global one.
        policy = (policies.filtered(lambda p: p.company_id == company) or policies)[:1]
        if not policy:
            return None
        return ResolvedPolicy(
            mode=policy.mode,
            apply_on_free_text=policy.apply_on_free_text,
            extended_detection=policy.extended_detection,
            rules={
                rule.field_name: MaskingRule(
                    action=rule.action,
                    prefix=rule.token_prefix or DEFAULT_PREFIX,
                    bucket_size=rule.bucket_size or DEFAULT_BUCKET_SIZE,
                )
                for rule in policy.rule_ids
            },
        )

    @property
    def sends_unprotected(self):
        """Whether models without policy can be sent, only scrubbed."""
        params = self.env["ir.config_parameter"].sudo()
        return params.get_param(UNPROTECTED_PARAM) == "scrub"

    def is_sendable(self, model_name):
        return self.sends_unprotected or self.policy(model_name) is not None

    # -- Rules ------------------------------------------------------------

    def rule(self, model_name, field_name):
        """Return the applicable :class:`MaskingRule`, or ``None``."""
        key = (model_name, field_name)
        if key not in self._rules:
            self._rules[key] = self._direct_rule(*key) or self._derived_rule(*key)
        return self._rules[key]

    def label_rule(self, model_name):
        """Return the rule protecting how records of a model are displayed."""
        rule = self.rule(model_name, "display_name")
        if rule and rule.protects:
            return rule
        if model_name in PUBLIC_LABEL_MODELS or self.is_sendable(model_name):
            return None
        return IMPLICIT_BLOCK

    def _direct_rule(self, model_name, field_name):
        """Return the rule that does not come from a computation."""
        policy = self.policy(model_name)
        if policy and field_name in policy.rules:
            return policy.rules[field_name]

        model = self.env[model_name]
        field = model._fields.get(field_name)
        if field is None:
            return None

        if field.type in TEXT_TYPES and CREDENTIAL_RE.search(field_name):
            return CREDENTIAL_BLOCK

        aliases = []
        if field.related:
            aliases.append(self._follow_path(model_name, field.related))
        if field_name == "display_name" and model._rec_name not in (None, field_name):
            aliases.append((model_name, model._rec_name))
        for alias in filter(None, aliases):
            rule = self._direct_rule(*alias)
            if rule and rule.protects:
                return rule

        if policy and policy.mode == "allowlist":
            return IMPLICIT_BLOCK
        return None

    def _derived_rule(self, model_name, field_name):
        """Return the rule of a field computed from protected fields.

        The whole dependency graph is walked, rather than recursing into
        :meth:`rule`, because ORM dependencies may contain cycles.
        """
        target = self.env[model_name]._fields.get(field_name)
        if target is None or target.type not in DERIVABLE_SOURCES:
            return None
        source_types = DERIVABLE_SOURCES[target.type]
        rules = []
        seen = {(model_name, field_name)}
        pending = [(model_name, field_name)]
        while pending:
            for source in self._dependencies(*pending.pop()):
                field = self.env[source[0]]._fields[source[1]]
                if source in seen or field.type not in source_types:
                    continue
                seen.add(source)
                rule = self._direct_rule(*source)
                if rule is None:
                    pending.append(source)
                elif rule.protects:
                    rules.append(rule)
        return self._combine_derived(target, rules)

    def _dependencies(self, model_name, field_name):
        field = self.env[model_name]._fields[field_name]
        if not field.compute:
            return
        for path in self.env.registry.field_depends[field]:
            # Labels embed other records conditionally: redacting e.g. an order
            # number because it may show the customer would be excessive.
            if field_name == "display_name" and "." in path:
                continue
            source = self._follow_path(model_name, path)
            if source:
                yield source

    @staticmethod
    def _combine_derived(field, rules):
        """Apply the strictest source action that makes sense for ``field``."""
        if not rules:
            return None
        by_action = {rule.action: rule for rule in rules}
        if "block" in by_action:
            return MaskingRule("block")
        if field.type not in TEXT_TYPES and by_action.keys() <= {"scale", "generalize"}:
            return by_action.get("generalize") or by_action["scale"]
        # Not a token: it would restore to a value nobody asked to pseudonymize.
        return MaskingRule("redact")

    def _follow_path(self, model_name, path):
        """Return the ``(model, field)`` a dotted path leads to, if any."""
        *relations, field_name = path.split(".")
        for relation in relations:
            field = self.env[model_name]._fields.get(relation)
            if not field or not field.comodel_name:
                return None
            model_name = field.comodel_name
        if field_name not in self.env[model_name]._fields:
            return None
        return model_name, field_name
