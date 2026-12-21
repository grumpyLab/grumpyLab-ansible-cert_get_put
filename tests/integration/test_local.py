# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Get with the local runner: certbot from the PATH of a get host without Podman.

The get host is a container of the pinned certbot image, on the network of the
local ACME server and the fake Cloudflare API. The work directory is mounted at
the same path, so the test reads the store where the get host wrote it.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import DNS, NETWORK, TOKEN, AcmeCase, clean_up, example_provider, podman, remove, run  # noqa: E402

NAME = "app.example.com"
GETTER = "cert-get-put-test-local-getter"


class LocalTest(AcmeCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "local"
    target = "cert-get-put-test-local"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        remove(GETTER)
        cls.addClassCleanup(clean_up, "rm", "--force", "--time=0", "--ignore", GETTER)
        podman("run", "--detach", "--name", GETTER, "--network", NETWORK, "--entrypoint", "sleep",
               "--volume", f"{cls.work}:{cls.work}:z", example_provider("cloudflare")["cert_get_put_image"], "infinity")
        cls.settings = {
            **cls.settings,
            "cert_get_put_runner": "local",
            # The local runner needs no image, nor Podman's arguments.
            "cert_get_put_image": "",
            "cert_get_put_podman_extra_args": [],
        }

    def inventory(self):
        inventory = super().inventory()
        inventory["all"]["hosts"]["getter"] = {
            "ansible_connection": "containers.podman.podman",
            "ansible_host": GETTER,
            "ansible_user": "root",
            "ansible_python_interpreter": "/usr/local/bin/python3",
        }
        return inventory

    def entries(self):
        return {"cert_get_put_certificates": [{
            "name": "app",
            "names": [NAME],
            "targets": [{
                "hosts": [self.target],
                "directories": [{"path": "/etc/app"}],
                "files": [{"content": "fullchain", "path": "/etc/app/fullchain.pem"}],
            }],
        }]}

    def test_01_refusals_start_nothing(self):
        self.assertIn("The timer runs certbot in Podman only", self.get(ok=False, cert_get_put_timer_enabled=True, **self.entries()).output)
        self.assertIn("cert_get_put_runner is podman or local", self.get(ok=False, cert_get_put_runner="docker", **self.entries()).output)
        self.assertIn("would be requested", self.get("--check", **self.entries()).output)
        self.assertFalse(self.state.exists())

    def test_02_rejected_token_is_reported_and_hidden(self):
        wrong = "another-token-that-the-fake-api-rejects"
        type(self).secrets = {wrong}
        self.assertIn("certbot failed", self.get(ok=False, token=wrong, **self.entries()).output)
        self.assertEqual(list(self.state.glob("credentials.*")), [])

    def test_03_first_request(self):
        self.assertGreater(self.get(**self.entries()).changed["getter"], 0)
        self.assertIn("BEGIN CERTIFICATE", self.stored("app"))
        renewal = (self.state / "custom/renewal/app.conf").read_text()
        self.assertIn(f"archive_dir = {self.state}/custom/archive/app", renewal)
        log = podman("logs", DNS).stdout
        self.assertIn(f"ADD TXT _acme-challenge.{NAME}", log)
        self.assertEqual(log.count("ADD"), log.count("DELETE"))

    def test_04_nothing_due_changes_nothing(self):
        result = self.get(**self.entries())
        self.assertIn("Nothing is due", result.output)
        self.assertEqual(result.changed["getter"], 0)

    def test_05_nothing_left_of_the_run(self):
        # The credentials, certbot's work and its logs were in the run's private directory.
        self.assertEqual(list(self.state.glob("credentials.*")), [])
        self.assertEqual(sorted(path.name for path in self.state.iterdir()), ["custom"])
        self.assertEqual(run("grep", "-rl", TOKEN, self.state, check=False).stdout, "")

    def test_06_a_store_of_the_other_runner_is_refused(self):
        result = self.get(ok=False, cert_get_put_runner="podman", **{**example_provider("cloudflare"), **self.entries()})
        self.assertIn("was made by the other runner, or at another path", result.output)
        self.assertIn(f"looks for {self.state}/custom in place of /etc/letsencrypt", " ".join(result.output.split()))
        podman_store = self.work / "podman-state"
        for directory in ("", "custom", "custom/renewal"):
            (podman_store / directory).mkdir(mode=0o700)
        (podman_store / "custom/renewal/app.conf").write_text("archive_dir = /etc/letsencrypt/archive/app\n")
        result = self.get(ok=False, cert_get_put_state_dir=str(podman_store), **self.entries())
        self.assertIn("looks for /etc/letsencrypt in place of", " ".join(result.output.split()))

    def test_07_site_installs_what_was_obtained(self):
        self.get(playbook="site", **self.entries())
        self.assertEqual(self.inside("cat", "/etc/app/fullchain.pem").stdout, self.stored("app"))


if __name__ == "__main__":
    unittest.main()
