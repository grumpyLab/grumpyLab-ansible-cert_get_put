# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A run without an error leaves a timer that will fire, whatever state it finds."""

import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import TimerUnitsCase  # noqa: E402


class TimerStateTest(TimerUnitsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer-state"
    target = "cert-get-put-test-timer-state"

    def state(self):
        return self.inside("systemctl", "show", "cert-get-put.timer", "--property=SubState", "--value").stdout.strip()

    def drop_in(self, unit, *lines):
        self.inside("mkdir", "-p", f"/etc/systemd/system/{unit}.d")
        self.inside("sh", "-c", 'printf "%s\\n" "$@" > "$0"', f"/etc/systemd/system/{unit}.d/own.conf", *lines)
        self.inside("systemctl", "daemon-reload")

    def no_drop_in(self, unit):
        self.inside("rm", "-r", f"/etc/systemd/system/{unit}.d")
        self.inside("systemctl", "daemon-reload")

    def repaired(self):
        """Everything is loaded again, active and enabled, and it would never fire. One run wakes it, and the next has nothing to do."""
        self.assertEqual((self.loaded("cert-get-put.timer"), self.loaded("cert-get-put.service")), ("loaded", "loaded"))
        self.assertIn("ActiveState=active", self.timer())
        self.assertEqual(self.state(), "elapsed")
        self.assertEqual(self.play("get").changed[self.target], 1)
        self.works()
        self.assertEqual(self.state(), "waiting")
        before = self.timer()
        self.assertEqual((self.play("get").changed[self.target], self.timer()), (0, before))

    def test_01_a_repair_by_hand(self):
        self.play("get")
        self.works()
        self.drop_in("cert-get-put.timer", "[Timer]", "OnCalendar=")
        self.no_drop_in("cert-get-put.timer")
        self.repaired()

    def test_02_a_repair_that_was_cut_off_after_systemd_had_read_the_files(self):
        self.inside("cp", "-p", "/etc/systemd/system/cert-get-put.timer", "/root/right.timer")
        self.play("get", ok=False, cert_get_put_timer_schedule="every other blue moon")
        self.inside("cp", "-p", "/root/right.timer", "/etc/systemd/system/cert-get-put.timer")
        self.inside("systemctl", "daemon-reload")
        self.repaired()

    def test_03_a_repair_while_the_service_was_masked(self):
        self.play("get", ok=False, cert_get_put_timer_schedule="every other blue moon")
        self.inside("systemctl", "mask", "cert-get-put.service")
        self.assertIn("is masked", self.words(self.play("get")))
        self.inside("systemctl", "unmask", "cert-get-put.service")
        self.repaired()

    def test_04_stopped_by_hand(self):
        self.inside("systemctl", "disable", "--now", "cert-get-put.timer")
        self.assertEqual(self.state(), "dead")
        self.assertEqual(self.play("get").changed[self.target], 1)
        self.works()

    def test_05_its_service_runs_at_this_moment(self):
        """Then it has no next time either, and nothing is wrong with it."""
        self.drop_in("cert-get-put.service", "[Service]", "ExecStart=", "ExecStart=/bin/sleep 900", "ExecStop=", "ExecStopPost=")
        self.drop_in("cert-get-put.timer", "[Timer]", "OnCalendar=", "OnCalendar=*:*:*", "RandomizedDelaySec=0", "AccuracySec=1s")
        self.inside("systemctl", "restart", "cert-get-put.timer")
        for _ in range(30):
            if self.state() == "running":
                break
            time.sleep(1)
        process = self.inside("systemctl", "show", "cert-get-put.service", "--property=MainPID").stdout
        self.assertNotEqual(process, "MainPID=0\n")
        before = self.timer()
        for _ in range(2):
            self.assertEqual(self.play("get").changed[self.target], 0)
            self.assertEqual((self.state(), self.timer()), ("running", before))
        self.assertEqual(self.inside("systemctl", "show", "cert-get-put.service", "--property=MainPID").stdout, process)
        for unit in ("cert-get-put.timer", "cert-get-put.service"):
            self.no_drop_in(unit)
        self.inside("systemctl", "stop", "cert-get-put.timer", "cert-get-put.service")

    def test_06_a_schedule_that_is_over(self):
        for run in (1, 2):
            done = self.play("get", ok=False, cert_get_put_timer_schedule="2020-01-01 03:00:00")
            self.assertIn("cert-get-put.timer has no next time (it is elapsed), so nothing is renewed", self.words(done), run)
        self.play("get")
        self.works()
        self.assertEqual(self.play("get").changed[self.target], 0)


if __name__ == "__main__":
    unittest.main()
