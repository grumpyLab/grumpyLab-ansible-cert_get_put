# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Renewal by the timer: the same windows and thresholds as get, and no credential in its log."""

import json
import pathlib
import re
import shlex
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, TOKEN, RenewalCase, podman  # noqa: E402


class RenewalTimerTest(RenewalCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "renewal-timer"
    target = "cert-get-put-test-renewal-timer"
    timer_on_target = False

    def inventory(self):
        inventory = super().inventory()
        if self.timer_on_target:
            inventory["all"]["children"]["cert_get"]["hosts"] = {self.target: {}}
        return inventory

    def scheduled(self):
        """Run the command that systemd would run, with the paths of this machine."""
        unit = self.inside("systemctl", "cat", "cert-get-put.service").stdout
        command = shlex.split(next(line for line in unit.splitlines() if line.startswith("ExecStart="))[len("ExecStart="):])
        local = {
            "/var/lib/cert_get_put/custom": self.state / "custom",
            "/var/lib/cert_get_put/timer": self.work / "timer",
            "/etc/credentials": self.work / "credentials",
            "/etc/environment-file": self.work / "environment",
        }
        result = []
        for part in command[1:]:
            option, source, rest = re.fullmatch(r"(--env-file=)?([^:]*)(.*)", part, re.S).groups()
            if source in local:
                part = f"{option or ''}{local[source]}{rest}"
            # Only systemd can use these.
            if part not in ("-d", "--cgroups=split") and not part.startswith(("--sdnotify", "--cidfile")):
                result.append(part)
        return podman(*result, "--no-verify-ssl", check=False)

    def test_01_timer_takes_the_windows_of_the_whole_list(self):
        self.get(**self.entries("app", "other"))
        self.leave(app=80, other=80, flaky=80)
        (self.work / "credentials").write_text(f"dns_cloudflare_api_token = {TOKEN}\n")
        (self.work / "environment").write_text(f"CLOUDFLARE_BASE_URL=http://{DNS}:8080\n")
        for name in ("credentials", "environment"):
            (self.work / name).chmod(0o600)
        self.inside("mkdir", "-p", "/var/lib/cert_get_put")
        podman("cp", self.state / "custom", f"{self.target}:/var/lib/cert_get_put/custom")
        podman("cp", self.work / "credentials", f"{self.target}:/etc/credentials")
        podman("cp", self.work / "environment", f"{self.target}:/etc/environment-file")
        type(self).timer_on_target = True
        options = {
            "cert_get_put_state_dir": "/var/lib/cert_get_put", "cert_get_put_get_become": True,
            "cert_get_put_timer_enabled": True, "cert_get_put_dns_credentials_file": "/etc/credentials",
            "cert_get_put_dns_environment_file": "/etc/environment-file",
            "cert_get_put_only": ["app"], **self.entries("flaky", "other", "app", windows={"other": 40}),
        }
        self.get(**options)
        self.assertEqual(self.get(**options).changed[self.target], 0)
        type(self).timer_on_target = False
        podman("cp", f"{self.target}:/var/lib/cert_get_put/timer", self.work / "timer")
        written = json.loads((self.work / "timer/certificates.json").read_text())
        self.assertEqual({item["name"]: item["renew_before_days"] for item in written["certificates"]}, {"flaky": 21, "other": 40, "app": 21})

    def test_02_timer_and_get_decide_the_same(self):
        listed = self.entries("other", "app", windows={"other": 40})
        for days_left, due in (({"app": 22, "other": 41}, set()), ({"app": 22, "other": 39}, {"other"}), ({"app": 20, "other": 41}, {"app"})):
            before = self.leave(**days_left)
            preview = self.get("--check", **listed).output
            result = self.scheduled()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for name in before:
                self.assertEqual(f"{name}: {days_left[name]} days are left" in preview, name in due)
                self.assertEqual(self.stored(name) != before[name], name in due)
        self.assertIn("Nothing is due", self.get(**listed).output)

    def test_03_timer_failures_follow_the_threshold(self):
        before = self.leave(app=20, flaky=20)
        result = self.scheduled()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WARNING: flaky: the request failed", result.stdout)
        self.assertNotEqual(self.stored("app"), before["app"])
        before = self.leave(app=20, flaky=10)
        result = self.scheduled()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        self.assertIn("FAILED: flaky: the request failed, and only 10 days are left", result.stdout)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.stored("flaky"), before["flaky"])

    def test_04_timer_never_prints_a_credential(self):
        wrong = "another-token-that-the-fake-api-rejects"
        self.leave(app=10)
        (self.work / "credentials").write_text(f"dns_cloudflare_api_token = {wrong}\n")
        # certbot names the address of the API in its message, which is a value of the environment file.
        result = self.scheduled()
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(wrong, result.stdout + result.stderr)
        self.assertNotIn(f"http://{DNS}:8080", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
