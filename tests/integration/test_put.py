# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Put, check and rollback against a container with a real service manager."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import Case, podman  # noqa: E402
from certs import Authority, key_pem, new_key, self_signed  # noqa: E402

NAME = "app.example.com"


class PutTest(Case):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "put"
    target = "cert-get-put-test-put"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.authority = Authority()
        cls.start_target()

    def supply(self, certificate, chain, key):
        """Write what a certificate source would deliver."""
        for name, text in (("cert", certificate), ("chain", chain), ("privkey", key)):
            (self.work / f"{name}.pem").write_text(text)
        type(self).secrets = self.secrets | {key.splitlines()[1]}

    def entry(self, group="tlsapp", check=True, action="reload"):
        return {
            "cert_get_put_get_become": False,
            "cert_get_put_certificates": [{
                "name": "app",
                "names": [NAME],
                "source": {
                    "type": "files",
                    "certificate": str(self.work / "cert.pem"),
                    "chain": str(self.work / "chain.pem"),
                    "private_key": str(self.work / "privkey.pem"),
                },
                "targets": [{
                    "hosts": [self.target],
                    "directories": [{"path": "/etc/tlsapp", "group": "tlsapp", "mode": "0750"}],
                    "files": [
                        {"content": "fullchain", "path": "/etc/tlsapp/fullchain.pem"},
                        {"content": "key", "path": "/etc/tlsapp/key.pem", "group": group, "mode": "0640"},
                    ],
                    "services": [{"name": "tlsapp", "action": action}],
                    "tls_check": {"port": 8443} if check else None,
                }],
            }],
        }

    def installed(self):
        listing = self.inside("stat", "-c", "%n %U:%G %a", "/etc/tlsapp/fullchain.pem", "/etc/tlsapp/key.pem").stdout
        content = self.inside("cat", "/etc/tlsapp/fullchain.pem", "/etc/tlsapp/key.pem").stdout
        return listing, content

    def served(self):
        """The certificate that the service gives to a client."""
        ask = "import ssl; print(ssl.get_server_certificate(('127.0.0.1', 8443)), end='')"
        return self.inside("python3", "-c", ask).stdout

    def loads(self):
        return self.inside("cat", "/run/tlsapp/loads").stdout.count("load")

    def active(self):
        return self.inside("systemctl", "is-active", "tlsapp", check=False).stdout.strip()

    def test_01_check_mode_changes_nothing(self):
        self.supply(*self.authority.issue([NAME]))
        result = self.play("put", "--check", **self.entry())
        self.assertGreater(result.changed[self.target], 0)
        self.assertNotEqual(self.inside("test", "-e", "/etc/tlsapp", check=False).returncode, 0)

    def test_02_first_install(self):
        self.play("put", **self.entry())
        listing, content = self.installed()
        self.assertEqual(
            listing, "/etc/tlsapp/fullchain.pem root:root 644\n/etc/tlsapp/key.pem root:tlsapp 640\n"
        )
        parts = [(self.work / f"{name}.pem").read_text() for name in ("cert", "chain", "privkey")]
        self.assertEqual(content, "".join(parts))
        self.assertEqual(self.active(), "active")

    def test_03_second_run_changes_nothing(self):
        before = self.loads()
        self.assertEqual(self.play("put", **self.entry()).changed[self.target], 0)
        self.assertEqual(self.loads(), before)

    def test_04_new_certificate_reloads_once(self):
        before = self.loads()
        self.supply(*self.authority.issue([NAME]))
        self.play("put", **self.entry())
        self.assertEqual(self.loads(), before + 1)
        self.play("check", **self.entry())

    def test_05_unusable_certificate_is_never_installed(self):
        before = self.installed()
        certificate, chain, key = self.authority.issue([NAME])
        for supplied, message in (
            ((certificate, chain, key_pem(new_key())), "does not match"),
            (self.authority.issue([NAME], age=91), "in less than"),
            (self.authority.issue(["other.example.com"]), "does not cover"),
        ):
            self.supply(*supplied)
            self.assertIn(message, self.play("put", ok=False, **self.entry()).output)
        self.assertEqual(self.installed(), before)

    def test_06_failed_service_is_rolled_back(self):
        before = self.installed()
        self.supply(*self.authority.issue([NAME]))
        for action in ("reload", "restart"):
            # The service's group can no longer read the key, so the service fails.
            result = self.play("put", ok=False, **self.entry(group="root", action=action))
            self.assertIn("The previous files are back and the services accepted them", result.output)
            self.assertEqual(self.installed(), before)
            self.assertEqual(self.active(), "active")

    def test_07_service_that_keeps_the_old_certificate_is_rolled_back(self):
        before = self.installed()
        self.inside("touch", "/run/tlsapp/stuck")
        self.play("put", ok=False, **self.entry())
        self.assertEqual(self.installed(), before)
        self.inside("rm", "/run/tlsapp/stuck")

    def test_08_interrupted_run_is_finished_by_the_next(self):
        self.play("put", **self.entry())
        before = self.loads()
        self.inside("touch", "/var/lib/cert_get_put/installed/app/pending")
        self.play("put", **self.entry())
        self.assertEqual(self.loads(), before + 1)
        self.assertEqual(self.play("put", **self.entry()).changed[self.target], 0)

    def test_08b_files_only_leaves_the_services_for_the_next_run(self):
        before = self.loads()
        self.supply(*self.authority.issue([NAME]))
        self.assertGreater(self.play("put", cert_get_put_files_only=True, **self.entry()).changed[self.target], 0)
        self.assertEqual(self.play("put", cert_get_put_files_only=True, **self.entry()).changed[self.target], 0)
        self.assertEqual(self.installed()[1].count("BEGIN CERTIFICATE"), 2)
        self.assertEqual(self.loads(), before)
        self.play("put", **self.entry())
        self.assertEqual(self.loads(), before + 1)

    def test_09_manual_rollback(self):
        before = self.installed()
        self.supply(*self.authority.issue([NAME]))
        self.play("put", **self.entry())
        self.assertNotEqual(self.installed(), before)
        self.assertIn("Name the certificates", self.play("rollback", ok=False, **self.entry()).output)
        self.play("rollback", cert_get_put_only=["app"], **self.entry())
        self.assertEqual(self.installed(), before)
        self.play("check", **self.entry())

    def test_09b_a_temporary_certificate_is_replaced(self):
        """A service that starts with its own certificate gets the real one, from a `put` that never ran there."""
        temporary, temporary_key = self_signed("temporary.example.com", days=30)
        type(self).secrets = self.secrets | {temporary_key.splitlines()[1]}
        for path, text in (("/etc/tlsapp/fullchain.pem", temporary), ("/etc/tlsapp/key.pem", temporary_key)):
            # Written into the existing file, so that its owner and mode stay.
            podman("exec", "--interactive", self.target, "tee", path, input=text)
        self.inside("rm", "-r", "/var/lib/cert_get_put/installed/app")
        self.inside("systemctl", "restart", "tlsapp")
        self.assertEqual(self.served(), temporary)
        # It has more days left than the threshold, but clients refuse it, so the check does too.
        output = self.play("check", ok=False, **self.entry()).output
        for where in ("/etc/tlsapp/fullchain.pem", "127.0.0.1:8443"):
            self.assertIn(f"app: {where}: the certificate does not cover: {NAME}", output)

        certificate, chain, key = self.authority.issue([NAME])
        self.supply(certificate, chain, key)
        self.play("put", **self.entry())
        self.assertEqual(self.installed()[1], certificate + chain + key)
        self.assertEqual(self.served(), certificate)
        self.assertEqual(self.play("put", **self.entry()).changed[self.target], 0)
        self.play("check", **self.entry())

    def test_10_expiry_check(self):
        self.assertIn("89 days left", self.play("check", **self.entry()).output.replace("90 days left", "89 days left"))
        result = self.play("check", ok=False, cert_get_put_check_days=1000, **self.entry())
        self.assertIn("no more than 1000 days left", result.output)
        self.inside("systemctl", "stop", "tlsapp")
        self.assertIn("no TLS answer", self.play("check", ok=False, **self.entry()).output)
        self.inside("systemctl", "start", "tlsapp")

    def test_11_backups_are_private(self):
        found = self.inside("find", "/var/lib/cert_get_put/installed", "-perm", "/077").stdout
        self.assertEqual(found, "")
        leftovers = self.inside("find", "/etc/tlsapp", "-name", ".cert_get_put-*").stdout
        self.assertEqual(leftovers, "")


if __name__ == "__main__":
    unittest.main()
