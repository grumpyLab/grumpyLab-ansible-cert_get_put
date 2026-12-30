# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""What a run makes of the timer's units when systemd has older ones, masked ones, or can't load them."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import CREDENTIALS, TOKEN, TimerCase  # noqa: E402


class TimerUnitsTest(TimerCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer-units"
    target = "cert-get-put-test-timer-units"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inside("sh", "-c", f"umask 077 && mkdir -p /etc/cert_get_put && echo 'dns_cloudflare_api_token = {TOKEN}' > {CREDENTIALS}")

    def known(self):
        """What systemd itself goes by, whatever the files say."""
        timer = self.inside("systemctl", "show", "cert-get-put.timer", "--property=TimersCalendar").stdout
        service = self.inside("systemctl", "show", "cert-get-put.service", "--property=ExecStart").stdout
        return "07:00:00" in timer, "/srv/later/production" in service

    def test_01_a_run_that_was_cut_off_before_systemd_read_the_units(self):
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

    LATER = {"cert_get_put_timer_schedule": "*-*-* 07:00:00"}

    def timer(self):
        """Whether the timer is active, and since when."""
        return self.inside("systemctl", "show", "cert-get-put.timer", "--property=ActiveState,ActiveEnterTimestampMonotonic").stdout

    @staticmethod
    def words(done):
        """The output without the line breaks that Ansible puts into a long message."""
        return " ".join(done.output.split())

    def loaded(self, unit):
        return self.inside("systemctl", "show", unit, "--property=LoadState", "--value").stdout.strip()

    def test_02_a_mask_is_somebodys_decision(self):
        service, timer = "cert-get-put.service", "/etc/systemd/system/cert-get-put.timer"
        said = "is masked, so somebody has forbidden its start. The timer is left as it is."
        self.play("get")
        for how in ((), ("--runtime",)):
            with self.subTest(unit="service", how=how):
                self.inside("systemctl", "mask", *how, service)
                self.assertEqual(self.loaded(service), "masked")
                before = self.timer()
                self.assertIn("ActiveState=active", before)
                for settings, changed in (({}, 0), (self.LATER, 1), ({}, 1)):  # nothing new, a new schedule, and back
                    done = self.play("get", **settings)
                    self.assertEqual(done.changed[self.target], changed)
                    self.assertIn(f"{service} {said}", self.words(done))
                    self.assertEqual((self.loaded(service), self.timer()), ("masked", before))
                self.inside("systemctl", "unmask", *how, service)
                done = self.play("get")
                self.assertNotIn(said, self.words(done))
                self.assertEqual((done.changed[self.target], self.loaded(service), self.timer()), (0, "loaded", before))
        # The timer's own file is in /etc: "mask" refuses there, a runtime mask doesn't count, and a link in the file's place does.
        self.assertNotEqual(self.inside("systemctl", "mask", "cert-get-put.timer", check=False).returncode, 0)
        self.inside("systemctl", "mask", "--runtime", "cert-get-put.timer")
        self.assertEqual(self.loaded("cert-get-put.timer"), "loaded")
        self.assertEqual(self.play("get").changed[self.target], 0)
        self.inside("systemctl", "unmask", "--runtime", "cert-get-put.timer")
        for stopped in (False, True):
            with self.subTest(unit="timer", stopped=stopped):
                self.assertIn("ActiveState=active", self.timer())
                if stopped:
                    self.inside("systemctl", "stop", "cert-get-put.timer")
                self.inside("ln", "-sf", "/dev/null", timer)
                self.inside("systemctl", "daemon-reload")
                self.assertEqual(self.loaded("cert-get-put.timer"), "masked")
                before = self.timer()  # systemd itself ends a timer that runs when it reads the mask
                self.assertNotIn("ActiveState=active", before)
                for settings in ({}, self.LATER):
                    done = self.play("get", **settings)
                    self.assertEqual(done.changed[self.target], 0)
                    self.assertIn(f"cert-get-put.timer {said}", self.words(done))
                    self.assertEqual((self.inside("readlink", timer).stdout.strip(), self.timer()), ("/dev/null", before))
                self.inside("rm", timer)
                self.play("get")
                self.assertIn("ActiveState=active", self.timer())
                self.assertEqual(self.play("get").changed[self.target], 0)

    def refused(self, unit, **settings):
        """The first run, and the next one, which finds its files written already."""
        for run in (1, 2):
            self.assertIn(f"systemd cannot load {unit} (bad-setting)", self.words(self.play("get", ok=False, **settings)), run)

    def works(self):
        """The timer is there for the next start of the host, and has a next time."""
        self.assertEqual(self.inside("systemctl", "is-enabled", "cert-get-put.timer").stdout.strip(), "enabled")
        self.assertIn("ActiveState=active", self.timer())
        self.assertRegex(self.inside("systemctl", "show", "cert-get-put.timer", "--property=NextElapseUSecRealtime").stdout, r"=\S")
        self.assertEqual({self.loaded("cert-get-put.service"), self.loaded("cert-get-put.timer")}, {"loaded"})

    def without_units(self):
        """As on a new host."""
        self.inside("systemctl", "disable", "--now", "cert-get-put.timer")
        self.inside("rm", "/etc/containers/systemd/cert-get-put.container", "/etc/systemd/system/cert-get-put.timer")
        self.inside("systemctl", "daemon-reload")

    def test_03_a_unit_that_systemd_cannot_load_fails_every_run(self):
        """An error in somebody's drop-in, or a wrong schedule: nothing is renewed until it is repaired."""
        for new_host in (False, True):
            for unit, line in (("cert-get-put.service", "[Service]\\nExecStart="), ("cert-get-put.timer", "[Timer]\\nOnCalendar=")):
                with self.subTest(unit=unit, new_host=new_host):
                    self.play("get")
                    self.works()
                    if new_host:
                        self.without_units()
                    folder = f"/etc/systemd/system/{unit}.d"
                    self.inside("mkdir", folder)
                    self.inside("sh", "-c", f"printf '{line}\\n' > {folder}/own.conf")
                    self.inside("systemctl", "daemon-reload")
                    before = self.timer()
                    self.refused(unit)
                    self.assertEqual(self.timer(), before)
                    self.inside("rm", "-r", folder)
                    self.play("get")
                    self.works()
            with self.subTest(schedule="wrong", new_host=new_host):
                if new_host:
                    self.without_units()
                self.refused("cert-get-put.timer", cert_get_put_timer_schedule="every other blue moon")
                self.play("get")
                self.works()
        self.assertEqual(self.play("get").changed[self.target], 0)


if __name__ == "__main__":
    unittest.main()
