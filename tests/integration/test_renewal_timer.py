# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Renewal by the timer: the same windows and thresholds as get, and no credential in its log."""

import json
import os
import pathlib
import re
import shlex
import shutil
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, TOKEN, RenewalCase, podman  # noqa: E402


class TimerCase(RenewalCase):
    """A test of the command that the timer runs, taken from the unit that systemd made on the target."""

    timer_on_target = False
    # On the target, and in the unit. The test runs the same with the files of this machine.
    state_dir = "/var/lib/cert_get_put"
    timer_dir = "/var/lib/cert_get_put/timer"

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
            f"{self.state_dir}/custom": self.state / "custom",
            self.timer_dir: self.work / "timer",
            "/etc/credentials": self.work / "credentials",
            "/etc/environment-file": self.work / "environment",
        }
        result, used = [], set()
        for part in command[1:]:
            option, source, rest = re.fullmatch(r"(--env-file=)?([^:]*)(.*)", part, re.S).groups()
            if source in local:
                part = f"{option or ''}{local[source]}{rest}"
                used.add(source)
            # Only systemd can use these.
            if part not in ("-d", "--cgroups=split") and not part.startswith(("--sdnotify", "--cidfile")):
                result.append(part)
        self.assertEqual(used, set(local))
        return podman(*result, "--no-verify-ssl", check=False)

    def write_credentials(self):
        (self.work / "credentials").write_text(f"dns_cloudflare_api_token = {TOKEN}\n")
        (self.work / "environment").write_text(f"CLOUDFLARE_BASE_URL=http://{DNS}:8080\n")
        for name, on_target in (("credentials", "/etc/credentials"), ("environment", "/etc/environment-file")):
            (self.work / name).chmod(0o600)
            podman("cp", self.work / name, f"{self.target}:{on_target}")

    def install_timer(self, **entries):
        """Have the role install the timer on the target, beside a copy of the store, and bring its directory here."""
        self.inside("mkdir", "-p", self.state_dir)
        podman("cp", self.state / "custom", f"{self.target}:{self.state_dir}/custom")
        type(self).timer_on_target = True
        options = {
            "cert_get_put_state_dir": self.state_dir, "cert_get_put_timer_dir": self.timer_dir, "cert_get_put_get_become": True,
            "cert_get_put_timer_enabled": True, "cert_get_put_dns_credentials_file": "/etc/credentials",
            "cert_get_put_dns_environment_file": "/etc/environment-file", **entries,
        }
        self.get(**options)
        self.assertEqual(self.get(**options).changed[self.target], 0)
        type(self).timer_on_target = False
        shutil.rmtree(self.work / "timer", ignore_errors=True)
        podman("cp", f"{self.target}:{self.timer_dir}", self.work / "timer")
        return json.loads((self.work / "timer/certificates.json").read_text())


class RenewalTimerTest(TimerCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "renewal-timer"
    target = "cert-get-put-test-renewal-timer"

    def test_01_timer_takes_the_windows_of_the_whole_list(self):
        self.get(**self.entries("app", "other"))
        self.leave(app=80, other=80, flaky=80)
        self.write_credentials()
        written = self.install_timer(cert_get_put_only=["app"], **self.entries("flaky", "other", "app", windows={"other": 40}))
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

    def test_05_a_wrong_directory_stops_before_a_request(self):
        """With a certificate that is due, and no certbot started."""
        listed = self.entries("app", "other")
        before = self.leave(app=10, other=10)
        (self.work / "link").symlink_to(self.state / "staging")
        for wrong in (self.work, self.state, self.state / "custom/timer", self.state / "production/timer", self.work / "link/timer"):
            result = self.get(ok=False, cert_get_put_timer_enabled=True, cert_get_put_timer_dir=str(wrong), cert_get_put_dns_credentials_file=str(self.work / "credentials"), **listed)
            self.assertIn("must be a directory of its own", result.output)
            self.assertNotIn("days are left", result.output)
            self.assertNotIn("Run certbot", result.output)
        self.assertEqual({name: self.stored(name) for name in before}, before)


class MovedStoreTest(TimerCase):
    """A store that moved to other paths on the same host: nothing is requested again, and both ways to renew work there."""

    name = "moved-store"
    target = "cert-get-put-test-moved-store"

    def files(self, state):
        """Every file and link of a store, with its mode and content."""
        return {str(path.relative_to(state)): (oct(path.lstat().st_mode), os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else b"")
                for path in sorted(state.rglob("*"))}

    def test_01_a_moved_store_requests_nothing(self):
        listed = self.entries("app", "other")
        self.get(**listed)
        self.write_credentials()
        self.leave(app=60, other=60)
        type(self).old, type(self).before = self.state, self.files(self.state)
        type(self).state = self.work / "secrets/store"
        type(self).settings = {**self.settings, "cert_get_put_state_dir": str(self.state)}
        # An empty store at the new path would have everything requested again.
        self.assertIn("app: there is no certificate yet", self.get("--check", **listed).output)
        self.state.parent.mkdir(mode=0o700)
        shutil.copytree(self.old, self.state, symlinks=True)
        self.assertEqual(self.files(self.state), self.before)
        self.assertIn("Nothing is due", self.get(**listed).output)
        self.assertEqual(self.files(self.state), self.before)

    def test_02_get_renews_in_the_new_place(self):
        before = self.leave(app=10, other=60)
        account = {name: value for name, value in self.files(self.state).items() if name.startswith("custom/accounts/")}
        self.get(**self.entries("app", "other"))
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.stored("other"), before["other"])
        # The same account of the CA, and no second one.
        self.assertTrue(account)
        self.assertEqual({name: value for name, value in self.files(self.state).items() if name.startswith("custom/accounts/")}, account)

    def test_03_the_timer_renews_in_the_new_place(self):
        type(self).state_dir, type(self).timer_dir = "/srv/job/secrets/store", "/srv/job/config/timer"
        before = self.leave(app=60, other=60)
        self.install_timer(**self.entries("app", "other"))
        result = self.scheduled()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in before:
            self.assertIn(f"{name}: not due", result.stdout)
        self.assertEqual({name: self.stored(name) for name in before}, before)
        before = self.leave(app=60, other=10)
        result = self.scheduled()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.stored("other"), before["other"])
        self.assertEqual(self.stored("app"), before["app"])

    def test_04_the_old_store_is_as_it_was(self):
        self.assertEqual(self.files(self.old), self.before)


if __name__ == "__main__":
    unittest.main()
