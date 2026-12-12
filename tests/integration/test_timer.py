# Copyright 2026 jdkelleher
# SPDX-License-Identifier: Apache-2.0
"""The optional quadlet and timer, read by a real systemd. The renewal itself never starts."""

import pathlib
import sys
import unittest

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ROOT, TOKEN, Case  # noqa: E402

CREDENTIALS = "/etc/cert_get_put/cloudflare.ini"


class TimerTest(Case):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer"
    target = "cert-get-put-test-timer"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.start_target()
        cls.settings = {
            "cert_get_put_timer_enabled": True,
            "cert_get_put_environment": "production",
            "cert_get_put_cloudflare_credentials_file": CREDENTIALS,
        }

    def inventory(self):
        inventory = super().inventory()
        inventory["all"]["children"]["cert_get"]["hosts"] = {self.target: {}}
        return inventory

    def test_01_credentials_must_be_protected(self):
        self.assertIn("only its owner can read", self.play("get", ok=False).output)
        self.inside("sh", "-c", f"mkdir -p /etc/cert_get_put && echo 'dns_cloudflare_api_token = {TOKEN}' > {CREDENTIALS}")
        self.inside("chmod", "0644", CREDENTIALS)
        self.assertIn("only its owner can read", self.play("get", ok=False).output)
        self.inside("chmod", "0600", CREDENTIALS)

    def test_02_not_installed_by_default(self):
        self.play("get", cert_get_put_timer_enabled=False)
        self.assertNotEqual(self.inside("test", "-e", "/etc/systemd/system/cert-get-put.timer", check=False).returncode, 0)

    def test_03_timer_is_enabled_and_service_waits(self):
        self.assertGreater(self.play("get").changed[self.target], 0)
        self.assertEqual(self.inside("systemctl", "is-enabled", "cert-get-put.timer").stdout.strip(), "enabled")
        self.assertEqual(self.inside("systemctl", "is-active", "cert-get-put.timer").stdout.strip(), "active")
        state = self.inside("systemctl", "show", "cert-get-put.service", "--property=ActiveState,ExecMainStartTimestamp")
        self.assertEqual(state.stdout, "ExecMainStartTimestamp=\nActiveState=inactive\n")
        self.inside("systemd-analyze", "verify", "/etc/systemd/system/cert-get-put.timer")

    def test_04_generated_service_has_the_shared_definition(self):
        unit = self.inside("systemctl", "cat", "cert-get-put.service").stdout
        image = yaml.safe_load((ROOT / "roles/get/defaults/main.yml").read_text())["cert_get_put_image"]
        start = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
        for part in (
            image, "--read-only", "--cap-drop all", "no-new-privileges",
            "/var/lib/cert_get_put/production:/etc/letsencrypt:z",
            f"{CREDENTIALS}:/run/cert_get_put/cloudflare.ini:ro,z",
            "renew --non-interactive --no-random-sleep-on-renew",
        ):
            self.assertIn(part, start.replace("--cap-drop=all", "--cap-drop all"))
        self.assertNotIn(TOKEN, unit)
        self.assertIn("Type=oneshot", unit)

    def test_05_second_run_changes_nothing(self):
        self.assertEqual(self.play("get").changed[self.target], 0)


if __name__ == "__main__":
    unittest.main()
