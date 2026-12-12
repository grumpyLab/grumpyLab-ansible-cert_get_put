# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""get and put as separate, unattended runs: automated first use, pickup from another place, overlap."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import AcmeCase, run  # noqa: E402

NAMES = {"app": "app.example.com", "other": "other.example.com"}
# The same container under a second name, as a host that only gets "other".
FIRST = "cert-get-put-test-first"


class JobsTest(AcmeCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "jobs"
    target = "cert-get-put-test-jobs"
    names = NAMES
    get_host = "getter"
    pipelining = True

    def inventory(self):
        inventory = super().inventory()
        hosts = inventory["all"]["hosts"]
        inventory["all"]["hosts"] = {FIRST: {**hosts[self.target], "ansible_host": self.target}, **hosts}
        inventory["all"]["children"] = {"cert_get": {"hosts": {self.get_host: {}}}} if self.get_host else {}
        return inventory

    def entries(self):
        return {"cert_get_put_certificates": [
            {"name": "other", "names": [NAMES["other"]], "targets": [{
                "hosts": [FIRST],
                "directories": [{"path": "/etc/other"}],
                "files": [{"content": "combined", "path": "/etc/other/combined.pem"}],
            }]},
            {"name": "app", "names": [NAMES["app"]], "targets": [{
                "hosts": [self.target],
                "directories": [{"path": "/etc/tlsapp", "group": "tlsapp", "mode": "0750"}],
                "files": [
                    {"content": "fullchain", "path": "/etc/tlsapp/fullchain.pem"},
                    {"content": "key", "path": "/etc/tlsapp/key.pem", "group": "tlsapp", "mode": "0640"},
                ],
                "services": [{"name": "tlsapp", "action": "restart"}],
                "tls_check": {"port": 8443},
            }]},
        ]}

    def put(self, *arguments, playbook="put", **options):
        return self.play(playbook, *arguments, **{**self.entries(), **options})

    def installed(self, path="/etc/tlsapp/fullchain.pem"):
        return self.inside("cat", path).stdout

    def copy_store(self, directory, *parts, links="-P"):
        """Copy the store to the target host as docs/runbook.md describes."""
        run("sh", "-c", f"COPYFILE_DISABLE=1 tar -C '{self.state}' {'-h' if links == '-L' else ''} -cf - {' '.join(parts)} | "
                        f"podman exec -i {self.target} sh -c 'install -d -m 0700 {directory} && "
                        f"tar -C {directory} --no-same-owner -xpf -'")

    # --- Started by another program, while hosts appear one at a time ------------

    def test_01_a_failed_first_request_can_be_repeated(self):
        options = {"cert_get_put_only": ["app"], **self.entries()}
        self.get(ok=False, token="another-token-that-the-fake-api-rejects", **options)
        self.assertGreater(self.get(**options).changed["getter"], 0)
        self.assertEqual(self.get(**options).changed["getter"], 0)
        self.assertFalse((self.state / "custom/live/other").exists())

    def test_02_limit_without_the_get_host_requests_nothing(self):
        result = self.get("--limit", FIRST, cert_get_put_only=["other"], **self.entries())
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
        self.put("--limit", FIRST, playbook="put_and_check", cert_get_put_only=["other"])
        self.assertEqual(sum(self.put(playbook="put_and_check").changed.values()), 0)

    # --- Two jobs -----------------------------------------------------------------

    def test_05_put_never_installs_a_worse_certificate(self):
        good = self.installed()
        before = self.leave(app=10, other=60)
        result = self.put(ok=False, playbook="put_and_check")
        self.assertIn("the store has an older certificate, with 10 days left", result.output)
        self.assertEqual(self.installed(), good)
        self.assertTrue(self.installed("/etc/other/combined.pem").startswith(before["other"]))

    def test_06_each_job_sees_its_own_problem(self):
        """put did not run for weeks: get is content, and check is not."""
        certificate, chain, _ = self.authority.issue([NAMES["app"]], age=80)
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
        certificate, chain, key = self.authority.issue([NAMES["app"]])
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

    # --- Where put picks certificates up ------------------------------------------

    def test_08_pickup_location_must_exist(self):
        for options, message in (
            ({"cert_get_put_pickup_dir": "/nonexistent"}, "There is no readable store at /nonexistent/custom on getter"),
            ({"cert_get_put_pickup_host": "unknown"}, "put does not know where to pick up certificates"),
        ):
            self.assertIn(message, self.put(ok=False, **options).output)

    def test_09_open_store_or_key_is_an_error(self):
        store = self.state / "custom"
        store.chmod(0o755)
        for result in (self.get(ok=False, **self.entries()), self.put(ok=False)):
            self.assertIn(f"{store} on getter is open to every user", result.output)
        store.chmod(0o700)
        key = (store / "live/other/privkey.pem").resolve()
        key.chmod(0o644)
        before = self.leave(app=60)
        self.assertIn("is open to every user", self.get(ok=False, **self.entries()).output)
        self.assertIn("is open to every user", self.put(ok=False).output)
        self.assertEqual(self.installed(), before["app"])
        key.chmod(0o600)
        self.get(**self.entries())

    def test_10_pickup_from_a_copy_on_another_host(self):
        """The inventory has no get host, and the copy has no account key."""
        copied = self.leave(app=70)
        for directory, links in (("/srv/copy", "-P"), ("/srv/plain", "-L")):
            self.copy_store(directory, "custom/live", "custom/archive", links=links)
            self.inside("chmod", "0700", f"{directory}/custom")
            self.leave(app=50)
            self.inside("rm", "/etc/tlsapp/fullchain.pem")
            type(self).get_host = None
            options = {"cert_get_put_pickup_host": FIRST, "cert_get_put_pickup_dir": directory, "cert_get_put_pickup_become": True}
            self.put(**options)
            type(self).get_host = "getter"
            self.assertEqual(self.installed(), copied["app"])
            copied = self.leave(app=71)
        self.assertNotEqual(self.inside("test", "-e", "/srv/copy/custom/accounts", check=False).returncode, 0)

    def test_11_store_moves_to_the_permanent_get_host(self):
        """From a rootless store to the default place: nothing is requested again, and put finds it there."""
        stored = self.leave(app=72)
        self.copy_store("/var/lib/cert_get_put", "custom")
        type(self).get_host = self.target
        options = {"cert_get_put_state_dir": "/var/lib/cert_get_put", "cert_get_put_get_become": True}
        self.assertIn("Nothing is due", self.get(**options, **self.entries()).output)
        self.assertIn("Picking up certificates from /var/lib/cert_get_put/custom", self.put(**options).output)
        self.assertEqual(self.installed(), stored["app"])
        self.assertEqual(self.inside("find", "/var/lib/cert_get_put/custom", "(", "-not", "-user", "root", "-o",
                                     "-name", "privkey*", "-type", "f", "-perm", "/077", ")").stdout, "")


if __name__ == "__main__":
    unittest.main()
