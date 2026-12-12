# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Get with the pinned certbot image, against a local ACME server and a fake Cloudflare API.

Every container is on an internal Podman network, which has no route out, so the
test cannot reach a real certificate authority or DNS provider.
"""

import os
import pathlib
import stat
import sys
import time
import unittest

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ROOT, TOKEN, Case, clean_up, podman, remove, run  # noqa: E402

NETWORK = "cert-get-put-test"
ACME, DNS = "cert-get-put-test-acme", "cert-get-put-test-dns"
# Pebble, the ACME server made for testing clients.
ACME_IMAGE = "ghcr.io/letsencrypt/pebble@sha256:0c81f05db371f436c97fb894bd6d2ab8fc9c8e2ce40f8bef8a8e15941bcd75ef"
PYTHON_IMAGE = "docker.io/library/python@sha256:b47659d21a60135f52f162f9a9234784dcef99bdbaf6cd57c8486bfd0eddb29d"
IMAGE = yaml.safe_load((ROOT / "roles/get/defaults/main.yml").read_text())["cert_get_put_image"]
NAME = "app.example.com"


class GetTest(Case):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "get"
    target = "cert-get-put-test-get"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.start_target()
        remove(ACME, DNS)
        podman("network", "rm", "--force", NETWORK)
        cls.addClassCleanup(clean_up, "network", "rm", "--force", NETWORK)
        cls.addClassCleanup(clean_up, "rm", "--force", "--time=0", "--ignore", ACME, DNS)
        podman("network", "create", "--internal", NETWORK)
        podman("run", "--detach", "--name", ACME, "--network", NETWORK, "--env", "PEBBLE_VA_ALWAYS_VALID=1",
               "--env", "PEBBLE_VA_NOSLEEP=1", "--env", "PEBBLE_WFE_NONCEREJECT=0", ACME_IMAGE)
        podman("run", "--detach", "--name", DNS, "--network", NETWORK, "--env", f"FAKE_TOKEN={TOKEN}",
               "--volume", f"{ROOT / 'tests/integration/services'}:/srv:ro,z", PYTHON_IMAGE,
               "python", "/srv/fake_cloudflare.py")
        time.sleep(2)
        cls.state = cls.work / "state"
        cls.settings = {
            "cert_get_put_environment": "custom",
            "cert_get_put_acme_server": f"https://{ACME}:14000/dir",
            "cert_get_put_state_dir": str(cls.state),
            "cert_get_put_get_become": False,
            "cert_get_put_agree_tos": True,
            "cert_get_put_dns_propagation_seconds": 1,
            "cert_get_put_podman_extra_args": [
                f"--network={NETWORK}", f"--env=CLOUDFLARE_BASE_URL=http://{DNS}:8080",
            ],
            # Without a profile Pebble picks one at random, and one of them lasts six days.
            "cert_get_put_certbot_extra_args": ["--no-verify-ssl", "--required-profile=default"],
        }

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

    def get(self, *arguments, ok=True, token=TOKEN, playbook="get", **settings):
        return self.play(playbook, *arguments, ok=ok, environment={"CERT_GET_PUT_CLOUDFLARE_TOKEN": token}, **settings)

    def versions(self):
        return len(list((self.state / "custom/archive/app").glob("privkey*.pem")))

    def test_01_refusals_start_nothing(self):
        self.assertIn("accept the CA's terms", self.get(ok=False, cert_get_put_agree_tos=False, **self.entries()).output)
        self.assertIn("No usable Cloudflare token", self.get(ok=False, token="", **self.entries()).output)
        self.assertIn("would be requested", self.get("--check", **self.entries()).output)
        self.assertFalse(self.state.exists())

    def test_02_rejected_token_is_reported_and_hidden(self):
        wrong = "another-token-that-the-fake-api-rejects"
        type(self).secrets = {wrong}
        result = self.get(ok=False, token=wrong, **self.entries())
        self.assertIn("certbot failed", result.output)
        self.assertEqual(list(self.state.glob("credentials.*")), [])

    def test_03_first_request(self):
        self.assertGreater(self.get(**self.entries()).changed["getter"], 0)
        self.assertEqual(self.versions(), 1)
        log = podman("logs", DNS).stdout
        self.assertIn(f"ADD TXT _acme-challenge.{NAME}", log)
        self.assertEqual(log.count("ADD"), log.count("DELETE"))

    def test_04_nothing_due_changes_nothing(self):
        result = self.get(**self.entries())
        self.assertIn("Nothing is due", result.output)
        self.assertEqual(result.changed["getter"], 0)
        self.assertEqual(self.versions(), 1)

    def test_05_keys_and_token_on_disk(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        for key in self.state.rglob("privkey*.pem"):
            self.assertEqual(stat.S_IMODE(key.stat().st_mode) & 0o077, 0)
        holding = run("grep", "-rl", TOKEN, self.state, check=False).stdout
        self.assertEqual(holding, "")

    def test_06_changed_entry_is_requested_again(self):
        names = (NAME, "*.app.example.com")
        self.assertIn("the names changed", self.get(**self.entries(names)).output)
        self.assertIn("the key type changed", self.get(**self.entries(names, "rsa")).output)
        self.assertEqual(self.versions(), 3)
        self.assertEqual(self.get(**self.entries(names, "rsa")).changed["getter"], 0)

    def test_07_site_installs_what_was_obtained(self):
        self.get(playbook="site", **self.entries())
        self.play("check", **self.entries())
        self.assertEqual(sum(self.get(playbook="site", **self.entries()).changed.values()), 0)

    def test_08_scheduled_renewal_uses_the_same_definition(self):
        """Run `certbot renew` as the quadlet does, on the store that get made."""
        credentials = self.work / "timer.ini"
        credentials.write_text(f"dns_cloudflare_api_token = {TOKEN}\n")
        credentials.chmod(0o600)
        before = self.versions()
        result = podman(
            "run", "--rm", "--read-only", "--cap-drop=all", "--security-opt=no-new-privileges",
            *self.settings["cert_get_put_podman_extra_args"],
            "--tmpfs=/var/lib/letsencrypt", "--tmpfs=/var/log/letsencrypt",
            f"--volume={self.state}/custom:/etc/letsencrypt:z", f"--volume={credentials}:/run/cert_get_put/cloudflare.ini:ro,z",
            IMAGE, "renew", "--non-interactive", "--no-random-sleep-on-renew", "--no-verify-ssl", "--force-renewal",
        )
        self.assertIn("all renewals succeeded", result.stdout)
        self.assertEqual(self.versions(), before + 1)
        self.assertEqual(self.get(**self.entries()).changed["getter"], 0)

    def test_09_staging_is_not_installed_by_default(self):
        result = self.play("put", ok=False, **{**self.entries(), "cert_get_put_environment": "staging"})
        self.assertIn("Clients do not trust staging certificates", result.output)


if __name__ == "__main__":
    unittest.main()
