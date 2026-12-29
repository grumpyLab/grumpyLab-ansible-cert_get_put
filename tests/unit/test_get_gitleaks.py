# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The secret scan's program is kept only with the right checksum."""

import hashlib
import io
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests")]

import get_gitleaks  # noqa: E402


class GetGitleaksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        self.target = self.folder / "bin/gitleaks"
        program = b"#!/bin/sh\necho a scan\n"
        with tarfile.open(self.folder / "release.tar.gz", "w:gz") as archive:
            entry = tarfile.TarInfo("gitleaks")
            entry.size = len(program)
            archive.addfile(entry, io.BytesIO(program))
        self.sum = hashlib.sha256((self.folder / "release.tar.gz").read_bytes()).hexdigest()
        self.enterContext(mock.patch.object(get_gitleaks, "URL", (self.folder / "release.tar.gz").as_uri()))

    def test_the_right_checksum(self):
        with mock.patch.dict(get_gitleaks.SHA256, {"linux_x64": self.sum}):
            get_gitleaks.fetch(self.target, "linux_x64")
        self.assertEqual(subprocess.run([self.target], capture_output=True, text=True, check=True).stdout, "a scan\n")
        self.assertEqual([path.name for path in self.target.parent.iterdir()], ["gitleaks"])

    def test_another_checksum_installs_nothing(self):
        with self.assertRaisesRegex(ValueError, "nothing was installed"):
            get_gitleaks.fetch(self.target, "linux_x64")
        self.assertFalse(self.target.exists())

    def test_make_sees_the_failure(self):
        """A wrong checksum and a missing download end with an error, so make stops before the scan."""
        with mock.patch.object(get_gitleaks, "this_machine", return_value="linux_x64"), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(get_gitleaks.main([str(self.target)]), 1)
            (self.folder / "release.tar.gz").unlink()
            self.assertEqual(get_gitleaks.main([str(self.target)]), 1)
        self.assertFalse(self.target.exists())

    def test_a_machine_without_a_pin_is_named(self):
        with self.assertRaisesRegex(ValueError, "pinned for plan9_mips"):
            get_gitleaks.fetch(self.target, "plan9_mips")

    def test_the_names_of_machines(self):
        for system, processor, name in (("Linux", "x86_64", "linux_x64"), ("Linux", "aarch64", "linux_arm64"),
                                        ("Darwin", "arm64", "darwin_arm64"), ("Darwin", "x86_64", "darwin_x64")):
            with mock.patch("platform.system", return_value=system), mock.patch("platform.machine", return_value=processor):
                self.assertEqual(get_gitleaks.this_machine(), name)
                self.assertIn(name, get_gitleaks.SHA256)


if __name__ == "__main__":
    unittest.main()
