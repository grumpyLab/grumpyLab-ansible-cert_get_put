# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""get and put as separate, unattended runs: automated first use, and overlap."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import JobsCase  # noqa: E402


class JobsTest(JobsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "jobs"
    target = "cert-get-put-test-jobs"

    def test_01_a_failed_first_request_can_be_repeated(self):
        options = {"cert_get_put_only": ["app"], **self.entries()}
        self.get(ok=False, token="another-token-that-the-fake-api-rejects", **options)
        self.assertGreater(self.get(**options).changed["getter"], 0)
        self.assertEqual(self.get(**options).changed["getter"], 0)
        self.assertFalse((self.state / "custom/live/other").exists())

    def test_02_limit_without_the_get_host_requests_nothing(self):
        result = self.get("--limit", self.first, cert_get_put_only=["other"], **self.entries())
        self.assertNotIn("getter", result.changed)
        self.assertFalse((self.state / "custom/live/other").exists())

    def test_03_first_install_before_the_service_is_set_up(self):
        """The test service cannot start without its files, like one whose set-up comes later."""
        options = {"cert_get_put_only": ["app"]}
        self.inside("systemctl", "stop", "tlsapp")
        self.put("--limit", self.target, cert_get_put_files_only=True, **options)
        self.assertEqual(self.installed(), self.stored("app"))
        self.assertNotEqual(self.inside("systemctl", "is-active", "tlsapp", check=False).stdout.strip(), "active")
        self.put("--limit", self.target, playbook="put_and_check", **options)
        self.assertEqual(self.inside("systemctl", "is-active", "tlsapp").stdout.strip(), "active")
        self.assertEqual(self.put("--limit", self.target, **options).changed[self.target], 0)

    def test_04_the_next_host(self):
        self.put(ok=False, cert_get_put_only=["other"])
        self.get(cert_get_put_only=["other"], **self.entries())
        self.put("--limit", self.first, playbook="put_and_check", cert_get_put_only=["other"])
        self.assertEqual(sum(self.put(playbook="put_and_check").changed.values()), 0)

    def test_05_put_never_installs_a_worse_certificate(self):
        good = self.installed()
        before = self.leave(app=10, other=60)
        result = self.put(ok=False, playbook="put_and_check")
        self.assertIn("the store has an older certificate, with 10 days left", result.output)
        self.assertEqual(self.installed(), good)
        self.assertTrue(self.installed("/etc/other/combined.pem").startswith(before["other"]))

    def test_06_each_job_sees_its_own_problem(self):
        """put did not run for weeks: get is content, and check is not."""
        certificate, chain, _ = self.authority.issue([self.names["app"]], age=80)
        self.get(**self.entries())
        good = self.installed()
        self.inside("sh", "-c", f"printf %s '{certificate + chain}' > /etc/tlsapp/fullchain.pem")
        self.get(**self.entries())
        self.assertIn("no more than 14 days left", self.put(ok=False, playbook="check").output)
        self.put(playbook="put_and_check")
        self.assertNotEqual(self.installed(), good)
        self.assertEqual(self.installed(), self.stored("app"))

    def test_07_put_during_a_renewal(self):
        """Certbot has written the new set and moved its first link, but not yet the one of the key."""
        certificate, chain, key = self.authority.issue([self.names["app"]])
        type(self).secrets = self.secrets | {key.splitlines()[1]}
        for part, text in (("cert", certificate), ("chain", chain), ("privkey", key)):
            path = self.state / f"custom/archive/app/{part}99.pem"
            path.write_text(text)
            path.chmod(0o600)
        link = self.state / "custom/live/app/cert.pem"
        old = link.readlink()
        link.unlink()
        link.symlink_to("../../archive/app/cert99.pem")
        self.put()
        self.assertEqual(self.installed(), certificate + chain)
        link.unlink()
        link.symlink_to(old)
        self.put()

    def test_99_proof(self):
        self.fail("Deliberate: proves that this file turns the checks red.")


if __name__ == "__main__":
    unittest.main()
