# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Where the timer's directory may be."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins/plugin_utils"))

import paths  # noqa: E402

STATE = "/srv/state"
STORES = [f"{STATE}/{name}" for name in ("staging", "production", "custom")]


class TimerDirectoryTest(unittest.TestCase):
    def problem(self, timer, resolved=None, **links):
        """`links`: where the host's paths really lead, if elsewhere."""
        return paths.timer_directory_problem(timer, STATE, STORES, [resolved or timer, links.get("state", STATE), *(links.get(path.rsplit("/", 1)[1], path) for path in STORES)])

    def test_directories_of_its_own(self):
        for timer in (f"{STATE}/timer", f"{STATE}/deep/timer", "/srv/config/timer", "/srv/state-timer", f"{STATE}/production-timer", "/srv/state/timer/"):
            with self.subTest(timer=timer):
                self.assertEqual(self.problem(timer), "")

    def test_directories_that_hold_more(self):
        for timer, why in ((STATE, "state directory, or above"), (f"{STATE}/", "state directory, or above"), (f"{STATE}/.", "state directory, or above"), ("/srv", "state directory, or above"),
                           ("/", "state directory, or above"), (f"{STATE}/production", "a store, or above"), (f"{STATE}/production/timer", "in a store"), (f"{STATE}/staging/timer", "in a store"),
                           (f"{STATE}/custom/live", "in a store"), (f"{STATE}/timer/..", "without .."), ("/srv/x/../state", "without .."), ("timer", "absolute path"), ("", "absolute path")):
            with self.subTest(timer=timer):
                self.assertIn(why, self.problem(timer))

    def test_links_count_where_they_lead(self):
        self.assertIn("in a store", self.problem("/srv/link", resolved=f"{STATE}/staging/x"))
        self.assertIn("state directory, or above", self.problem("/srv/link", resolved="/srv"))
        # The state directory, or one store, is itself a link to another disk.
        self.assertIn("state directory, or above", self.problem("/big", state="/big/state"))
        self.assertIn("a store, or above", self.problem("/big/keys", production="/big/keys/production"))
        self.assertIn("in a store", self.problem("/big/production/timer", production="/big/production"))
        self.assertEqual(self.problem("/big/timer", state="/big/state", production="/fast/production"), "")

    def test_an_answer_that_is_too_short(self):
        with self.assertRaises(ValueError):
            paths.timer_directory_problem("/srv/timer", STATE, STORES, ["/srv/timer"])


if __name__ == "__main__":
    unittest.main()
