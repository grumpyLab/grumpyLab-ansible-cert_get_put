# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A run that was cut off before systemd had read the timer's units, and a masked timer or service."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import TimerUnitsCase  # noqa: E402


class TimerCutOffAndMaskTest(TimerUnitsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer-cut-off-and-mask"
    target = "cert-get-put-test-timer-cut-off-and-mask"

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
            with self.subTest(before=before):
                if before == "others":
                    self.play("get")
                else:
                    self.without_units()
                for unit in units:
                    self.inside("cp", f"/root/written/{unit.rpartition('/')[2]}", unit)
                # A timer that isn't loaded is read from its file when somebody asks. The service comes from the generator, at a reload only.
                self.assertEqual(self.known(), (before == "none", False))
                self.play("get", **later)
                self.assertEqual(self.known(), (True, True))
                self.assertEqual(self.inside("systemctl", "is-active", "cert-get-put.timer").stdout.strip(), "active")
                self.assertEqual(self.play("get", **later).changed[self.target], 0)

    def test_02_a_mask_is_somebodys_decision(self):
        service, timer = "cert-get-put.service", "/etc/systemd/system/cert-get-put.timer"
        said = "is masked, so somebody has forbidden its start. The timer is left as it is."
        self.play("get")
        with self.subTest(unit="service"):
            self.inside("systemctl", "mask", service)
            self.assertEqual(self.loaded(service), "masked")
            before = self.timer()
            self.assertIn("ActiveState=active", before)
            for settings, changed in (({}, 0), (self.LATER, 1), ({}, 1)):  # nothing new, a new schedule, and back
                done = self.play("get", **settings)
                self.assertEqual(done.changed[self.target], changed)
                self.assertIn(f"{service} {said}", self.words(done))
                self.assertEqual((self.loaded(service), self.timer()), ("masked", before))
            self.inside("systemctl", "unmask", service)
            done = self.play("get")
            self.assertNotIn(said, self.words(done))
            self.assertEqual((done.changed[self.target], self.loaded(service), self.timer()), (0, "loaded", before))
        # The timer's own file is in /etc, where "systemctl mask" refuses: there a link in the file's place is the mask.
        with self.subTest(unit="timer"):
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


if __name__ == "__main__":
    unittest.main()
