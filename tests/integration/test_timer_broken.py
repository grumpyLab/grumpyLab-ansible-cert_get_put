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

    def refused(self, unit, runs=1, **settings):
        for run in range(runs):
            self.assertIn(f"systemd cannot load {unit} (bad-setting)", self.words(self.play("get", ok=False, **settings)), run)

    def test_01_a_unit_that_systemd_cannot_load_fails_every_run(self):
        """An error in somebody's drop-in, or a wrong schedule: nothing is renewed until it is repaired."""
        self.play("get")
        self.works()
        for unit, line in (("cert-get-put.service", "[Service]\\nExecStart="), ("cert-get-put.timer", "[Timer]\\nOnCalendar=")):
            with self.subTest(unit=unit):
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
        for new_host in (False, True):
            with self.subTest(schedule="wrong", new_host=new_host):
                if new_host:
                    self.without_units()
                # The second run finds its files written already. On a host with a timer that one once passed.
                self.refused("cert-get-put.timer", runs=2, cert_get_put_timer_schedule="every other blue moon")
                self.play("get")
                self.works()
        self.assertEqual(self.play("get").changed[self.target], 0)


if __name__ == "__main__":
    unittest.main()
