# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The renewal window, the alert threshold, and one failing certificate among several.

Certificates get their age from the test: it puts a certificate with the wanted
number of days left in the store, in place of the one that certbot got.

The name "flaky" cannot be validated until the last test. It must not have a
certificate from the ACME server before that: Pebble sometimes accepts a name
again without a new validation, and the request would then succeed.
"""

import json
import pathlib
import re
import shlex
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, TOKEN, AcmeCase, podman  # noqa: E402
from certs import Authority  # noqa: E402

NAMES = {"app": "app.example.com", "other": "other.example.com", "flaky": "flaky.example.net", "new": "new.example.net"}
# Comes before the other target host, and gets only the certificate "new".
FIRST = "cert-get-put-test-first"


class RenewalTest(AcmeCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "renewal"
    target = "cert-get-put-test-renewal"
    timer_on_target = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.authority = Authority()
        podman("exec", DNS, "touch", "/tmp/refuse-example.net")

    def inventory(self):
        inventory = super().inventory()
        # The same container under a second name, so that the plays see two target hosts.
        hosts = inventory["all"]["hosts"]
        inventory["all"]["hosts"] = {FIRST: {**hosts[self.target], "ansible_host": self.target}, **hosts}
        if self.timer_on_target:
            inventory["all"]["children"]["cert_get"]["hosts"] = {self.target: {}}
        return inventory

    def entries(self, *names, windows=None):
        result = []
        for name in names or ("flaky", "app"):
            entry = {"name": name, "names": [NAMES[name]], "targets": [{
                "hosts": [FIRST if name == "new" else self.target],
                "directories": [{"path": f"/etc/{name}"}],
                "files": [
                    {"content": "fullchain", "path": f"/etc/{name}/fullchain.pem"},
                    {"content": "key", "path": f"/etc/{name}/key.pem"},
                ],
            }]}
            if name in (windows or {}):
                entry["renew_before_days"] = windows[name]
            result.append(entry)
        return {"cert_get_put_certificates": result}

    def site(self, *arguments, **options):
        return self.get(*arguments, playbook="site", **options)

    def stored(self, name):
        return (self.state / f"custom/live/{name}/fullchain.pem").read_text()

    def installed(self, name):
        return self.inside("cat", f"/etc/{name}/fullchain.pem").stdout

    def leave(self, **days_left):
        """Give stored certificates this many days, and return their text."""
        for name, days in days_left.items():
            if not (self.state / f"custom/live/{name}").exists():
                self.plant(name)
            certificate, chain, key = self.authority.issue([NAMES[name]], days=90, age=90 - days)
            type(self).secrets = self.secrets | {key.splitlines()[1]}
            for part, text in (("cert", certificate), ("chain", chain), ("fullchain", certificate + chain), ("privkey", key)):
                (self.state / f"custom/live/{name}/{part}.pem").resolve().write_text(text)
        return {name: self.stored(name) for name in days_left}

    def plant(self, name):
        """Make certbot know a certificate that it never requested, by the example of "app"."""
        store = self.state / "custom"
        for kind in ("archive", "live"):
            (store / kind / name).mkdir(mode=0o700)
        for part in ("cert", "chain", "fullchain", "privkey"):
            (store / f"archive/{name}/{part}1.pem").touch(mode=0o600)
            (store / f"live/{name}/{part}.pem").symlink_to(f"../../archive/{name}/{part}1.pem")
        settings = (store / "renewal/app.conf").read_text()
        (store / f"renewal/{name}.conf").write_text(re.sub(r"/app\b", f"/{name}", settings))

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

    def test_03_failure_above_the_threshold_is_a_warning(self):
        before = self.leave(app=18, flaky=18)
        result = self.site(**self.entries())
        self.assertIn("flaky: certbot failed", result.output)
        self.assertIn("WARNING: flaky: the request failed; the old certificate stays, 18 days are left", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertEqual(self.stored("flaky"), before["flaky"])
        self.assertEqual(self.installed("flaky"), before["flaky"])

    def test_04_failing_again_changes_nothing(self):
        result = self.site(**self.entries())
        self.assertIn("WARNING: flaky", result.output)
        self.assertEqual(sum(result.changed.values()), 0)

    def test_05_failure_below_the_threshold_fails_after_the_others(self):
        before = self.leave(app=18, flaky=10)
        result = self.site(ok=False, **self.entries())
        self.assertIn("flaky: the request failed, and only 10 days are left (the alert threshold is 14 days)", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertEqual(self.stored("flaky"), before["flaky"])
        self.assertIn("WARNING: flaky", self.site(cert_get_put_check_days=7, **self.entries()).output)

    def test_06_no_certificate_fails_after_the_others(self):
        before = self.leave(app=18, flaky=18)
        result = self.site(ok=False, **self.entries("new", "flaky", "app"))
        self.assertIn("new: the request failed, and there is no certificate", result.output)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.installed("app"), self.stored("app"))
        self.assertIn("nothing was changed", self.play("put", ok=False, **self.entries("new", "app")).output)

    def test_07_forced_failure_is_never_only_a_warning(self):
        result = self.get(ok=False, cert_get_put_force=True, cert_get_put_only=["flaky"], **self.entries())
        self.assertIn("it was forced", result.output)

    def test_08_configuration_mistakes_stop_at_once(self):
        before = self.leave(app=18)
        for wrong, message in (
            ({"token": ""}, "No usable Cloudflare token"),
            ({"cert_get_put_agree_tos": False}, "accept the CA's terms"),
            ({"cert_get_put_cloudflare_credentials_file": "/nonexistent"}, "does not exist on the get host"),
            ({"cert_get_put_check_days": 21}, "must be lower than cert_get_put_renew_before_days (21)"),
        ):
            result = self.site(ok=False, **wrong, **self.entries())
            self.assertIn(message, result.output)
            self.assertNotIn("Install certificates", result.output)
        self.assertEqual(self.stored("app"), before["app"])

    def test_09_window_as_long_as_the_lifetime_is_never_requested(self):
        before = self.leave(app=18, other=5)
        for _ in range(2):
            result = self.site(ok=False, **self.entries("other", "app", windows={"other": 90}))
            self.assertIn("must be more than a day shorter than the certificate's lifetime", result.output)
            self.assertEqual(self.stored("other"), before["other"])
        self.assertNotEqual(self.stored("app"), before["app"])

    # --- The timer --------------------------------------------------------------

    def scheduled(self):
        """Run the command that systemd would run, with the paths of this machine."""
        unit = self.inside("systemctl", "cat", "cert-get-put.service").stdout
        command = shlex.split(next(line for line in unit.splitlines() if line.startswith("ExecStart="))[len("ExecStart="):])
        local = {
            "/var/lib/cert_get_put/custom": self.state / "custom",
            "/var/lib/cert_get_put/timer": self.work / "timer",
            "/etc/cloudflare.ini": self.work / "timer.ini",
        }
        result = []
        for part in command[1:]:
            source, colon, rest = part.partition(":")
            if source in local:
                part = f"{local[source]}{colon}{rest}"
            # Only systemd can use these.
            if part not in ("-d", "--cgroups=split") and not part.startswith(("--sdnotify", "--cidfile")):
                result.append(part)
        return podman(*result, "--no-verify-ssl", check=False)

    def test_10_timer_takes_the_windows_of_the_whole_list(self):
        self.leave(app=80, other=80, flaky=80)
        credentials = self.work / "timer.ini"
        credentials.write_text(f"dns_cloudflare_api_token = {TOKEN}\n")
        credentials.chmod(0o600)
        self.inside("mkdir", "-p", "/var/lib/cert_get_put")
        podman("cp", self.state / "custom", f"{self.target}:/var/lib/cert_get_put/custom")
        podman("cp", credentials, f"{self.target}:/etc/cloudflare.ini")
        type(self).timer_on_target = True
        options = {
            "cert_get_put_state_dir": "/var/lib/cert_get_put", "cert_get_put_get_become": True,
            "cert_get_put_timer_enabled": True, "cert_get_put_cloudflare_credentials_file": "/etc/cloudflare.ini",
            "cert_get_put_only": ["app"], **self.entries("flaky", "other", "app", windows={"other": 40}),
        }
        self.get(**options)
        self.assertEqual(self.get(**options).changed[self.target], 0)
        type(self).timer_on_target = False
        podman("cp", f"{self.target}:/var/lib/cert_get_put/timer", self.work / "timer")
        written = json.loads((self.work / "timer/certificates.json").read_text())
        self.assertEqual({item["name"]: item["renew_before_days"] for item in written["certificates"]}, {"flaky": 21, "other": 40, "app": 21})

    def test_11_timer_and_get_decide_the_same(self):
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

    def test_12_timer_failures_follow_the_threshold(self):
        before = self.leave(app=20, flaky=20)
        result = self.scheduled()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WARNING: flaky: the request failed", result.stdout)
        self.assertNotEqual(self.stored("app"), before["app"])
        before = self.leave(app=20, flaky=10)
        result = self.scheduled()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAILED: flaky: the request failed, and only 10 days are left", result.stdout)
        self.assertNotEqual(self.stored("app"), before["app"])
        self.assertEqual(self.stored("flaky"), before["flaky"])

    def test_13_recovery(self):
        podman("exec", DNS, "rm", "/tmp/refuse-example.net")
        before = self.leave(flaky=10)
        self.site(**self.entries())
        self.assertNotEqual(self.stored("flaky"), before["flaky"])
        self.assertEqual(self.installed("flaky"), self.stored("flaky"))
        self.assertEqual(sum(self.site(**self.entries()).changed.values()), 0)


if __name__ == "__main__":
    unittest.main()
