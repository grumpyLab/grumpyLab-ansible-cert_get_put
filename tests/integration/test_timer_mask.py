# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A masked timer, or a masked service."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import TimerUnitsCase  # noqa: E402


class TimerMaskTest(TimerUnitsCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "timer-mask"
    target = "cert-get-put-test-timer-mask"

    def test_01_a_mask_is_somebodys_decision(self):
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


if __name__ == "__main__":
    unittest.main()
