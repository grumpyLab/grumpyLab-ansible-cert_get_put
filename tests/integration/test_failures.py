# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The alert threshold, and one failing certificate among several."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, RenewalCase, podman  # noqa: E402


class FailuresTest(RenewalCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "failures"
    target = "cert-get-put-test-failures"

    def test_01_failure_above_the_threshold_is_a_warning(self):
        self.get(**self.entries("app"))
        before = self.leave(app=18, flaky=18)
        result = self.site(**self.entries())
        self.assertIn("flaky: certbot failed", result.output)
        self.assertIn("WARNING: flaky: the request failed; the old certificate stays, 18 days are left", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertEqual(self.stored("flaky"), before["flaky"])
        self.assertEqual(self.installed("flaky"), before["flaky"])

    def test_02_failing_again_changes_nothing(self):
        result = self.site(**self.entries())
        self.assertIn("WARNING: flaky", result.output)
        self.assertEqual(sum(result.changed.values()), 0)

    def test_03_failure_below_the_threshold_fails_after_the_others(self):
        before = self.leave(app=18, flaky=10)
        result = self.site(ok=False, **self.entries())
        self.assertIn("flaky: the request failed, and only 10 days are left (the alert threshold is 14 days)", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertEqual(self.stored("flaky"), before["flaky"])
        self.assertIn("WARNING: flaky", self.site(cert_get_put_check_days=7, **self.entries()).output)

    def test_04_no_certificate_fails_after_the_others(self):
        before = self.leave(app=18, flaky=18)
        result = self.site(ok=False, **self.entries("new", "flaky", "app"))
        self.assertIn("new: the request failed, and there is no certificate", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertIn("nothing was changed", self.play("put", ok=False, **self.entries("new", "app")).output)

    def test_05_forced_failure_is_never_only_a_warning(self):
        result = self.get(ok=False, cert_get_put_force=True, cert_get_put_only=["flaky"], **self.entries())
        self.assertIn("it was forced", result.output)

    def test_06_recovery(self):
        podman("exec", DNS, "rm", "/tmp/refuse-example.net")
        before = self.leave(flaky=10)
        self.site(**self.entries())
        self.assertNotEqual(self.stored("flaky"), before["flaky"])
        self.assertEqual(self.installed("flaky"), self.stored("flaky"))
        self.assertEqual(sum(self.site(**self.entries()).changed.values()), 0)

    def test_99_proof(self):
        self.fail("Deliberate: proves that this file turns the checks red.")


if __name__ == "__main__":
    unittest.main()
