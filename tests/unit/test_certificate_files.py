# Copyright 2026 jdkelleher
# SPDX-License-Identifier: Apache-2.0
"""Install, interruption and rollback logic of the certificate_files module."""

import getpass
import grp
import os
import pathlib
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins" / "modules"))

import certificate_files as module  # noqa: E402


class InstallTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name).resolve()
        self.cert, self.key = self.root / "www.crt", self.root / "www.key"
        self.ansible = types.SimpleNamespace(check_mode=False, set_default_selinux_context=lambda path, changed: changed)
        self.backup = module.Backup(self.ansible, str(self.root / "backup"))

    def files(self, version, **changes):
        base = {"owner": getpass.getuser(), "group": grp.getgrgid(os.getgid()).gr_name}
        return [
            {**base, "path": str(self.cert), "content": f"cert {version}", "mode": "0644", **changes},
            {**base, "path": str(self.key), "content": f"key {version}", "mode": "0600", **changes},
        ]

    def install(self, version, **changes):
        return module.install(self.ansible, self.backup, self.files(version, **changes))

    def content(self):
        return self.cert.read_text(), self.key.read_text()

    def test_first_install_then_unchanged(self):
        self.assertEqual(self.install(1), ([str(self.cert), str(self.key)], True))
        self.assertEqual(self.content(), ("cert 1", "key 1"))
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o600)
        self.assertTrue(self.backup.commit())
        self.assertEqual(self.install(1), ([], False))

    def test_backup_is_private(self):
        self.install(1)
        self.backup.commit()
        self.install(2)
        for path in (self.root / "backup").rglob("*"):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)

    def test_check_mode_writes_nothing(self):
        self.ansible.check_mode = True
        self.assertEqual(self.install(1), ([str(self.cert), str(self.key)], True))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_mode_alone_is_a_change_and_is_restored(self):
        self.install(1)
        self.backup.commit()
        self.assertEqual(self.install(1, mode="0640"), ([str(self.cert), str(self.key)], True))
        self.backup.restore()
        self.assertEqual(stat.S_IMODE(self.cert.stat().st_mode), 0o644)
        self.assertFalse(self.backup.pending)

    def test_interrupted_install_stays_pending_and_keeps_the_good_files(self):
        self.install(1)
        self.backup.commit()
        self.install(2)  # interrupted: never committed
        self.assertEqual(self.install(2), ([], True))
        self.install(3)
        self.backup.restore()
        self.assertEqual(self.content(), ("cert 1", "key 1"))

    def test_rollback_of_a_first_install_removes_the_files(self):
        self.install(1)
        with self.assertRaisesRegex(module.InstallError, "no earlier version"):
            self.backup.restore(keep_first=True)
        self.backup.restore()
        self.assertFalse(self.cert.exists() or self.key.exists())

    def test_failed_write_restores_everything(self):
        self.install(1)
        self.backup.commit()
        original = module.write

        def failing(ansible, path, data, *rest):
            if path == str(self.key) and data == b"key 2":
                raise OSError(28, "No space left on device")
            original(ansible, path, data, *rest)

        with mock.patch.object(module, "write", failing), self.assertRaisesRegex(module.InstallError, "were restored"):
            self.install(2)
        self.assertEqual(self.content(), ("cert 1", "key 1"))
        self.assertFalse(self.backup.pending)

    def test_refusals_change_nothing(self):
        with self.assertRaisesRegex(module.InstallError, "group 'no-such-group'"):
            self.install(1, group="no-such-group")
        self.key.symlink_to(self.cert)
        with self.assertRaisesRegex(module.InstallError, "not a regular file"):
            self.install(1)
        self.assertFalse(self.cert.exists())
        with self.assertRaisesRegex(module.InstallError, "no previous files"):
            self.backup.restore()


if __name__ == "__main__":
    unittest.main()
