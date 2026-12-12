# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The renewal window, and settings that get must refuse."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import RenewalCase  # noqa: E402


class RenewalTest(RenewalCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "renewal"
    target = "cert-get-put-test-renewal"

    def test_01_obtained_installed_and_settled(self):
        self.site(**self.entries("app", "other"))
        for name in ("app", "other"):
            self.assertEqual(self.installed(name), self.stored(name))
        result = self.site(**self.entries("app", "other"))
        self.assertIn("Nothing is due", result.output)
        self.assertEqual(sum(result.changed.values()), 0)

    def test_02_window_and_override(self):
        before = self.leave(app=22, other=30)
        listed = self.entries("app", "other")
        self.assertIn("Nothing is due", self.get(**listed).output)
        result = self.get(**self.entries("app", "other", windows={"other": 40}))
        self.assertIn("other: 30 days are left", result.output)
        self.assertNotEqual(self.stored("other"), before["other"])
        self.assertEqual(self.stored("app"), before["app"])
        self.assertIn("app: 22 days are left", self.get("--check", cert_get_put_renew_before_days=23, **listed).output)

    def test_03_configuration_mistakes_stop_at_once(self):
        before = self.leave(app=18)
        for wrong, message in (
            ({"token": ""}, "No usable credentials"),
            ({"cert_get_put_agree_tos": False}, "accept the CA's terms"),
            ({"cert_get_put_dns_credentials_file": "/nonexistent"}, "does not exist on the get host"),
            ({"cert_get_put_check_days": 21}, "must be lower than cert_get_put_renew_before_days (21)"),
        ):
            result = self.site(ok=False, **wrong, **self.entries())
            self.assertIn(message, result.output)
            self.assertNotIn("Install certificates", result.output)
        self.assertEqual(self.stored("app"), before["app"])

    def test_04_window_as_long_as_the_lifetime_is_never_requested(self):
        before = self.leave(app=18, other=5)
        for _ in range(2):
            result = self.site(ok=False, **self.entries("other", "app", windows={"other": 90}))
            self.assertIn("must be more than a day shorter than the certificate's lifetime", result.output)
            self.assertEqual(self.stored("other"), before["other"])
        self.assertNotEqual(self.stored("app"), before["app"])

    def test_99_proof(self):
        self.fail("Deliberate: proves that this file turns the checks red.")


if __name__ == "__main__":
    unittest.main()
