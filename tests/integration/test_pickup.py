# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Where put picks certificates up, and how that place must be protected."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import JobsCase, run  # noqa: E402


class PickupTest(JobsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "pickup"
    target = "cert-get-put-test-pickup"

    def copy_store(self, directory, *parts, links="-P"):
        """Copy the store to the target host as docs/runbook.md describes."""
        run("sh", "-c", f"COPYFILE_DISABLE=1 tar -C '{self.state}' {'-h' if links == '-L' else ''} -cf - {' '.join(parts)} | "
                        f"podman exec -i {self.target} sh -c 'install -d -m 0700 {directory} && "
                        f"tar -C {directory} --no-same-owner -xpf -'")

    def test_01_pickup_location_must_exist(self):
        for options, message in (
            ({"cert_get_put_pickup_dir": "/nonexistent"}, "There is no readable store at /nonexistent/custom on getter"),
            ({"cert_get_put_pickup_host": "unknown"}, "put does not know where to pick up certificates"),
        ):
            self.assertIn(message, self.put(ok=False, **options).output)

    def test_02_open_store_or_key_is_an_error(self):
        self.get(**self.entries())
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

    def test_03_pickup_from_a_copy_on_another_host(self):
        """The inventory has no get host, and the copy has no account key."""
        copied = self.leave(app=70)
        for directory, links in (("/srv/copy", "-P"), ("/srv/plain", "-L")):
            self.copy_store(directory, "custom/live", "custom/archive", links=links)
            self.inside("chmod", "0700", f"{directory}/custom")
            self.leave(app=50)
            self.inside("rm", "/etc/tlsapp/fullchain.pem")
            type(self).get_host = None
            options = {"cert_get_put_pickup_host": self.first, "cert_get_put_pickup_dir": directory, "cert_get_put_pickup_become": True}
            self.put(**options)
            type(self).get_host = "getter"
            self.assertEqual(self.installed(), copied["app"])
            copied = self.leave(app=71)
        self.assertNotEqual(self.inside("test", "-e", "/srv/copy/custom/accounts", check=False).returncode, 0)

    def test_04_store_moves_to_the_permanent_get_host(self):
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

    def test_99_proof(self):
        self.fail("Deliberate: proves that this file turns the checks red.")


if __name__ == "__main__":
    unittest.main()
