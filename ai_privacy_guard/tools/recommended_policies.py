# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Curated recommended AI privacy policies for standard Odoo business models."""

RECOMMENDED_POLICIES = (
    {
        "model": "res.partner",
        "name": "Contacts (Recommended)",
        "mode": "denylist",
        "rules": (
            ("name", "pseudonymize", "PARTNER"),
            ("vat", "redact", None),
            ("email", "redact", None),
            ("phone", "redact", None),
            ("street", "block", None),
            ("street2", "block", None),
        ),
    },
    {
        "model": "hr.employee",
        "name": "Employees (Recommended)",
        "mode": "denylist",
        "rules": (
            ("name", "pseudonymize", "EMPLOYEE"),
            ("work_email", "redact", None),
            ("private_email", "redact", None),
            ("work_phone", "redact", None),
            ("mobile_phone", "redact", None),
            ("private_phone", "redact", None),
            ("private_street", "block", None),
            ("private_street2", "block", None),
            ("identification_id", "redact", None),
            ("ssnid", "redact", None),
            ("passport_id", "redact", None),
            ("birthday", "generalize", None),
            ("bank_account_id", "block", None),
        ),
    },
    {
        "model": "account.move",
        "name": "Invoices & Journal Entries (Recommended)",
        "mode": "denylist",
        "rules": (
            ("partner_id", "pseudonymize", "PARTNER"),
            ("invoice_partner_display_name", "pseudonymize", "PARTNER"),
            ("amount_untaxed", "scale", None),
            ("amount_tax", "scale", None),
            ("amount_total", "scale", None),
            ("amount_residual", "scale", None),
            ("ref", "redact", None),
            ("payment_reference", "redact", None),
        ),
    },
    {
        "model": "crm.lead",
        "name": "CRM Leads & Opportunities (Recommended)",
        "mode": "denylist",
        "rules": (
            ("contact_name", "pseudonymize", "LEAD"),
            ("partner_name", "pseudonymize", "LEAD"),
            ("email_from", "redact", None),
            ("phone", "redact", None),
            ("street", "block", None),
            ("street2", "block", None),
            ("expected_revenue", "scale", None),
            ("recurring_revenue", "scale", None),
        ),
    },
    {
        "model": "sale.order",
        "name": "Sales Orders (Recommended)",
        "mode": "denylist",
        "rules": (
            ("partner_id", "pseudonymize", "PARTNER"),
            ("amount_untaxed", "scale", None),
            ("amount_tax", "scale", None),
            ("amount_total", "scale", None),
            ("client_order_ref", "redact", None),
        ),
    },
    {
        "model": "purchase.order",
        "name": "Purchase Orders (Recommended)",
        "mode": "denylist",
        "rules": (
            ("partner_id", "pseudonymize", "VENDOR"),
            ("amount_untaxed", "scale", None),
            ("amount_tax", "scale", None),
            ("amount_total", "scale", None),
            ("partner_ref", "redact", None),
        ),
    },
    {
        "model": "helpdesk.ticket",
        "name": "Helpdesk Tickets (Recommended)",
        "mode": "denylist",
        "rules": (
            ("partner_id", "pseudonymize", "PARTNER"),
            ("partner_name", "pseudonymize", "PARTNER"),
            ("partner_email", "redact", None),
            ("partner_phone", "redact", None),
        ),
    },
)
