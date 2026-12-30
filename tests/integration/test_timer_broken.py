# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A timer or a service that systemd can't load, and the repair."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import TimerUnitsCase  # noqa: E402


class TimerBrokenTest(TimerUnitsCase):
    name = "timer-broken"
    target = "cert-get-put-test-timer-broken"

    def refused(self, unit, **settings):
        """The first run, and the next one, which finds its files written already."""
        for run in (1, 2):
            self.assertIn(f"systemd cannot load {unit} (bad-setting)", self.words(self.play("get", ok=False, **settings)), run)

    def test_01_a_unit_that_systemd_cannot_load_fails_every_run(self):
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
