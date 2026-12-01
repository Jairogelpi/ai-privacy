# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo.tests import HttpCase, no_retry, tagged

try:
    from odoo.addons.web.tests.test_js import unit_test_error_checker
except ImportError:
    unit_test_error_checker = None


@tagged("post_install", "-at_install")
class TestAiPrivacyJs(HttpCase):
    @no_retry
    def test_privacy_preview(self):
        self.browser_js(
            "/web/tests?headless&loglevel=2&preset=desktop&timeout=15000"
            "&filter=@ai_privacy_guard",
            "",
            "",
            login="admin",
            timeout=300,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=unit_test_error_checker,
        )
