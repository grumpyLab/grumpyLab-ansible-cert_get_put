# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The optional quadlet and timer, read by a real systemd. The renewal itself never starts."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ROOT, TOKEN, Case, example_provider, podman  # noqa: E402

CREDENTIALS = "/etc/cert_get_put/credentials"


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
            "cert_get_put_dns_credentials_file": CREDENTIALS,
            **example_provider("cloudflare"),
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

    def test_03_check_mode_works_on_a_new_host(self):
        self.play("get", "--check")
        self.assertNotEqual(self.inside("test", "-e", "/var/lib/cert_get_put", check=False).returncode, 0)

    def test_04_timer_is_enabled_and_service_waits(self):
        self.assertGreater(self.play("get").changed[self.target], 0)
        self.assertEqual(self.inside("systemctl", "is-enabled", "cert-get-put.timer").stdout.strip(), "enabled")
        self.assertEqual(self.inside("systemctl", "is-active", "cert-get-put.timer").stdout.strip(), "active")
        state = self.inside("systemctl", "show", "cert-get-put.service", "--property=ActiveState,ExecMainStartTimestamp")
        self.assertEqual(state.stdout, "ExecMainStartTimestamp=\nActiveState=inactive\n")
        self.inside("systemd-analyze", "verify", "/etc/systemd/system/cert-get-put.timer")

    def test_05_generated_service_has_the_shared_definition(self):
        unit = self.inside("systemctl", "cat", "cert-get-put.service").stdout
        image = example_provider("cloudflare")["cert_get_put_image"]
        start = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
        for part in (
            image, "--read-only", "--cap-drop all", "no-new-privileges",
            "/var/lib/cert_get_put/production:/etc/letsencrypt:z",
            f"{CREDENTIALS}:/run/cert_get_put/credentials:ro,z",
            "/var/lib/cert_get_put/timer:/opt/cert_get_put:ro,z", "--entrypoint=python3",
            "/opt/cert_get_put/renew_due.py --non-interactive --no-random-sleep-on-renew --authenticator=dns-cloudflare",
            "--dns-cloudflare-credentials=/run/cert_get_put/credentials --dns-cloudflare-propagation-seconds=30",
        ):
            self.assertIn(part, start.replace("--cap-drop=all", "--cap-drop all"))
        self.assertNotIn(TOKEN, unit)
        self.assertIn("Type=oneshot", unit)

    def test_06_second_run_changes_nothing(self):
        self.assertEqual(self.play("get").changed[self.target], 0)

    def test_07_a_timer_directory_of_its_own(self):
        """The default lies in the state directory; another path is the timer's alone."""
        self.inside("ln", "-s", "/var/lib/cert_get_put/staging", "/srv/link")
        for wrong in ("config/timer", "/var/lib/cert_get_put", "/var/lib", "/var/lib/cert_get_put/production/timer", "/var/lib/cert_get_put/staging/timer", "/srv/link/timer", "/srv/../var/lib"):
            self.assertIn("must be a directory of its own", self.play("get", ok=False, cert_get_put_timer_dir=wrong).output)
        self.assertEqual(self.inside("stat", "-c", "%a", "/var/lib").stdout.strip(), "755")
        options = {"cert_get_put_state_dir": "/srv/job/secrets/store", "cert_get_put_timer_dir": "/srv/job/config/timer"}
        self.play("get", **options)
        self.assertEqual(self.inside("stat", "-c", "%U %a", "/srv/job/config/timer", "/srv/job/config/timer/certificates.json").stdout, "root 700\nroot 600\n")
        self.assertNotEqual(self.inside("test", "-e", "/srv/job/secrets/store/timer", check=False).returncode, 0)
        unit = self.inside("systemctl", "cat", "cert-get-put.service").stdout
        self.assertIn("/srv/job/secrets/store/production:/etc/letsencrypt:z", unit)
        self.assertIn("/srv/job/config/timer:/opt/cert_get_put:ro,z", unit)
        self.assertNotIn("/var/lib/cert_get_put", unit)
        self.assertEqual(self.play("get", **options).changed[self.target], 0)

    def known(self):
        """What systemd itself goes by, whatever the files say."""
        timer = self.inside("systemctl", "show", "cert-get-put.timer", "--property=TimersCalendar").stdout
        service = self.inside("systemctl", "show", "cert-get-put.service", "--property=ExecStart").stdout
        return "07:00:00" in timer, "/srv/later/production" in service

    def test_08_a_run_that_was_cut_off_before_systemd_read_the_units(self):
        """Its files are there, so the next run finds nothing to write. Systemd has the units from before, or none at all."""
        later = {"cert_get_put_state_dir": "/srv/later", "cert_get_put_timer_schedule": "*-*-* 07:00:00"}
        units = ["/etc/containers/systemd/cert-get-put.container", "/etc/systemd/system/cert-get-put.timer"]
        self.play("get", **later)
        self.assertEqual(self.known(), (True, True))
        self.inside("mkdir", "/root/written")
        self.inside("cp", "-p", *units, "/root/written")
        for before in ("others", "none"):
            for cut_off_after in (1, 2):
                with self.subTest(before=before, files=cut_off_after):
                    self.play("get")
                    if before == "none":
                        self.inside("systemctl", "disable", "--now", "cert-get-put.timer")
                        self.inside("rm", *units)
                        self.inside("systemctl", "daemon-reload")
                    for unit in units[:cut_off_after]:
                        self.inside("cp", f"/root/written/{unit.rpartition('/')[2]}", unit)
                    # A timer that isn't loaded is read from its file when somebody asks. The service comes from the generator, at a reload only.
                    self.assertEqual(self.known(), (before == "none" and cut_off_after == 2, False))
                    self.play("get", **later)
                    self.assertEqual(self.known(), (True, True))
                    self.assertEqual(self.inside("systemctl", "is-active", "cert-get-put.timer").stdout.strip(), "active")
                    self.assertEqual(self.play("get", **later).changed[self.target], 0)

    def test_09_example_units_for_the_controller(self):
        """systemd accepts the example. The stand-in for ansible-playbook never runs."""
        self.inside("install", "-m", "0755", "/bin/true", "/usr/bin/ansible-playbook")
        units = sorted(path.name for path in (ROOT / "examples/systemd").iterdir())
        self.assertEqual(len(units), 4)
        for unit in units:
            podman("cp", ROOT / "examples/systemd" / unit, f"{self.target}:/etc/systemd/system/{unit}")
        result = self.inside("systemd-analyze", "verify", *(f"/etc/systemd/system/{unit}" for unit in units))
        for unit in units:
            self.assertNotIn(unit, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
