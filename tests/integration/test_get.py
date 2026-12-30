# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Get with the pinned certbot image, against a local ACME server and a fake Cloudflare API."""

import base64
import contextlib
import os
import pathlib
import stat
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, TOKEN, AcmeCase, podman, run  # noqa: E402

NAME = "app.example.com"


class GetTest(AcmeCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "get"
    target = "cert-get-put-test-get"

    def entries(self, names=(NAME,), key_type="ecdsa"):
        return {"cert_get_put_certificates": [{
            "name": "app",
            "names": list(names),
            "key_type": key_type,
            "targets": [{
                "hosts": [self.target],
                "directories": [{"path": "/etc/tlsapp", "group": "tlsapp", "mode": "0750"}],
                "files": [
                    {"content": "fullchain", "path": "/etc/tlsapp/fullchain.pem"},
                    {"content": "key", "path": "/etc/tlsapp/key.pem", "group": "tlsapp", "mode": "0640"},
                ],
                "services": [{"name": "tlsapp", "action": "restart"}],
                "tls_check": {"port": 8443},
            }],
        }]}

    def versions(self):
        return len(list((self.state / "custom/archive/app").glob("privkey*.pem")))

    def test_01_refusals_start_nothing(self):
        self.assertIn("accept the CA's terms", self.get(ok=False, cert_get_put_agree_tos=False, **self.entries()).output)
        self.assertIn("No usable credentials for dns-cloudflare: cert_get_put_dns_credentials: 'dns_cloudflare_api_token' is empty", self.get(ok=False, token="", **self.entries()).output)
        self.assertIn("would be requested", self.get("--check", **self.entries()).output)
        self.assertFalse(self.state.exists())

    def test_02_rejected_token_is_reported_and_hidden(self):
        wrong = "another-token-that-the-fake-api-rejects"
        type(self).secrets = {wrong}
        result = self.get(ok=False, token=wrong, **self.entries())
        self.assertIn("certbot failed", result.output)
        self.assertEqual(list(self.state.glob("credentials.*")), [])

    def test_03_the_token_is_in_no_temporary_file(self):
        """Ansible's folders for them, on the controller and on the get host, are looked through all the time while a request runs."""
        token = "another-token-that-nobody-may-find"
        type(self).secrets = {token}
        places = {name: self.work / name for name in ("on-the-controller", "on-the-host")}
        # Also in Base64, wherever in a longer text it begins.
        wanted = [token.encode()] + [base64.b64encode(b"x" * skip + token.encode())[4:-4] for skip in range(3)]
        found, seen, ended = set(), set(), threading.Event()

        def look():
            while not ended.is_set():
                for name, place in places.items():
                    for path in list(place.rglob("*")):
                        with contextlib.suppress(OSError):
                            if path.is_file():
                                seen.add(name)
                                if any(text in path.read_bytes() for text in wanted):
                                    found.add(f"{name}: {path.name}")
        for place in places.values():
            place.mkdir(mode=0o700)
        watcher = threading.Thread(target=look)
        watcher.start()
        try:
            result = self.play("get", ok=False, environment={"CERT_GET_PUT_DNS_TOKEN": token, "ANSIBLE_PIPELINING": "True", "ANSIBLE_LOCAL_TEMP": str(places["on-the-controller"]),
                                                             "ANSIBLE_REMOTE_TEMP": str(places["on-the-host"])}, **self.entries())
        finally:
            ended.set()
            watcher.join()
        self.assertIn("certbot failed", result.output)
        self.assertEqual(found, set())
        self.assertIn("on-the-controller", seen)  # Ansible has other files there: so the look works. On the host pipelining leaves none.
        self.assertEqual(list(self.state.glob("credentials.*")), [])

    def test_04_first_request(self):
        self.assertGreater(self.get(**self.entries()).changed["getter"], 0)
        self.assertEqual(self.versions(), 1)
        log = podman("logs", DNS).stdout
        self.assertIn(f"ADD TXT _acme-challenge.{NAME}", log)
        self.assertEqual(log.count("ADD"), log.count("DELETE"))

    def test_05_nothing_due_changes_nothing(self):
        result = self.get(**self.entries())
        self.assertIn("Nothing is due", result.output)
        self.assertEqual(result.changed["getter"], 0)
        self.assertEqual(self.versions(), 1)

    def test_06_keys_and_token_on_disk(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        for key in self.state.rglob("privkey*.pem"):
            self.assertEqual(stat.S_IMODE(key.stat().st_mode) & 0o077, 0)
        holding = run("grep", "-rl", TOKEN, self.state, check=False).stdout
        self.assertEqual(holding, "")

    def test_07_changed_entry_is_requested_again(self):
        names = (NAME, "*.app.example.com")
        self.assertIn("the names changed", self.get(**self.entries(names)).output)
        self.assertIn("the key type changed", self.get(**self.entries(names, "rsa")).output)
        self.assertEqual(self.versions(), 3)
        self.assertEqual(self.get(**self.entries(names, "rsa")).changed["getter"], 0)

    def test_08_site_installs_what_was_obtained(self):
        self.get(playbook="site", **self.entries())
        self.play("check", **self.entries())
        self.assertEqual(sum(self.get(playbook="site", **self.entries()).changed.values()), 0)

    def test_09_staging_is_not_installed_by_default(self):
        result = self.play("put", ok=False, **{**self.entries(), "cert_get_put_environment": "staging"})
        self.assertIn("Clients do not trust staging certificates", result.output)


if __name__ == "__main__":
    unittest.main()
