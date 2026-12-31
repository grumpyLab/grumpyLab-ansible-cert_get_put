# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The credentials are written without a temporary file, and no task writes a secret in another way."""

import base64
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import stat
import tempfile
import unittest
from unittest import mock

import yaml
from ansible.module_utils.testing import patch_module_args

ROOT = pathlib.Path(__file__).resolve().parents[2]
SECRET = "an-invented-token\n"
# Ansible's modules that put what they write into a temporary file, on the controller, on the host, or both.
WRITERS = {"copy", "template", "lineinfile", "blockinfile", "replace", "assemble", "script", "unarchive", "get_url"}

spec = importlib.util.spec_from_file_location("credentials_file", ROOT / "plugins/modules/credentials_file.py")
credentials_file = importlib.util.module_from_spec(spec)
spec.loader.exec_module(credentials_file)


def hidden_writers(tasks, hidden=False):
    """The names of the tasks that write under no_log, of their own or of a block around them, with one of these modules."""
    for task in tasks or []:
        here = hidden or task.get("no_log", False) is not False
        for part in ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers"):
            yield from hidden_writers(task.get(part), here)
        asked = [task.get(key) for key in ("action", "local_action")]
        names = set(task) | {(one.get("module") if isinstance(one, dict) else str(one).split()[0]) for one in asked if one}
        if here and {str(name).rpartition(".")[2] for name in names} & WRITERS:
            yield task.get("name", "a task without a name")


class ModuleTest(unittest.TestCase):
    def setUp(self):
        self.directory = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "credentials"

    def run_module(self, content=base64.b64encode(SECRET.encode()).decode(), **more):
        """(exit code, its answer); what it prints never has the secret."""
        out = io.StringIO()
        with patch_module_args({"path": str(self.path), "content": content, **more}), contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as end:
            credentials_file.main()
        self.assertNotIn(SECRET.strip(), out.getvalue())
        return end.exception.code, json.loads(out.getvalue())

    def test_the_file_is_closed_from_its_first_byte(self):
        seen = []
        real = os.fdopen

        def fdopen(handle, *arguments):
            seen.append((stat.S_IMODE(os.fstat(handle).st_mode), os.fstat(handle).st_size))
            return real(handle, *arguments)
        before = os.umask(0)
        self.addCleanup(os.umask, before)
        with mock.patch.object(credentials_file.os, "fdopen", fdopen):
            self.assertEqual(self.run_module()[0], 0)
        self.assertEqual(seen, [(0o600, 0)])
        self.assertEqual((self.path.read_text(), stat.S_IMODE(self.path.stat().st_mode)), (SECRET, 0o600))
        self.assertEqual([path.name for path in self.directory.iterdir()], ["credentials"])

    def test_what_is_there_is_not_written(self):
        elsewhere = self.directory / "elsewhere"
        for make in (lambda: self.path.write_text("somebody's"), lambda: self.path.symlink_to(elsewhere), self.path.mkdir):
            make()
            for check in (True, False):
                code, answer = self.run_module(_ansible_check_mode=check)
                self.assertEqual((code, answer["msg"]), (1, f"cannot write {self.path}: File exists"))
            self.assertFalse(elsewhere.exists())
            self.path.rmdir() if self.path.is_dir() else self.path.unlink()

    def test_a_write_that_fails_leaves_nothing(self):
        with mock.patch.object(credentials_file.os, "fchmod", side_effect=OSError(28, "No space left on device")):
            code, answer = self.run_module()
        self.assertEqual((code, answer["msg"]), (1, f"cannot write {self.path}: No space left on device"))
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_check_mode_and_a_wrong_content_write_nothing(self):
        self.assertEqual(self.run_module(_ansible_check_mode=True)[0], 0)
        self.assertIn("must be given in Base64", self.run_module(content="not Base64!")[1]["msg"])
        self.assertEqual(list(self.directory.iterdir()), [])


class TaskTest(unittest.TestCase):
    def test_no_task_writes_a_secret_through_a_temporary_file(self):
        """A task that handles a credential or a key has no_log (AGENTS.md), so this finds a new one."""
        files = [path for folder in ("roles", "playbooks") for path in sorted((ROOT / folder).rglob("*.yml"))]
        self.assertGreater(len(files), 10)
        found = [f"{path.relative_to(ROOT)}: {name}" for path in files if isinstance(data := yaml.safe_load(path.read_text()), list) for name in hidden_writers(data)]
        self.assertEqual(found, [], "use grumpylab.cert_get_put.credentials_file, or a module of this collection that takes the secret as an argument")

    def test_each_way_to_write_such_a_task_is_seen(self):
        for task, seen in (({"ansible.builtin.copy": {}, "no_log": True}, True), ({"template": {}, "no_log": "{{ hide }}"}, True), ({"copy": {}}, False), ({"copy": {}, "no_log": False}, False),
                           ({"no_log": True, "block": [{"name": "x", "copy": {}}]}, True), ({"block": [], "always": [{"copy": {}, "no_log": True}]}, True),
                           ({"action": "copy content=x dest=/a", "no_log": True}, True), ({"local_action": {"module": "ansible.builtin.copy"}, "no_log": True}, True),
                           ({"grumpylab.cert_get_put.credentials_file": {}, "no_log": True}, False)):
            with self.subTest(task=task):
                self.assertEqual(bool(list(hidden_writers([task]))), seen)


if __name__ == "__main__":
    unittest.main()
