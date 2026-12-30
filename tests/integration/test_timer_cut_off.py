# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A run that was cut off before systemd had read the timer's units."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import TimerUnitsCase  # noqa: E402


class TimerCutOffTest(TimerUnitsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer-cut-off"
    target = "cert-get-put-test-timer-cut-off"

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


if __name__ == "__main__":
    unittest.main()
