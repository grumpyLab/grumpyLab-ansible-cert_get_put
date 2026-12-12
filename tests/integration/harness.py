# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Shared parts of the integration tests: containers, playbook runs and leak checks."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

BUILD = ROOT / "build" / "integration"
ANSIBLE_ENVIRONMENT = {
    "ANSIBLE_HOME": str(ROOT / "build/ansible-home"),
    "ANSIBLE_COLLECTIONS_PATH": str(ROOT / "build/collections"),
    "ANSIBLE_CONFIG": str(ROOT / "tests/ansible.cfg"),
}
TARGET_IMAGE = "localhost/cert-get-put-test-target"
# Not a real token: the fake Cloudflare API accepts exactly this text.
TOKEN = "test-token-for-the-fake-api-only"


def run(*command, check=True, **options):
    result = subprocess.run([str(part) for part in command], capture_output=True, text=True, **options)
    if check and result.returncode:
        raise AssertionError(f"{command} failed:\n{result.stdout}\n{result.stderr}")
    return result


def podman(*arguments, **options):
    return run("podman", *arguments, **options)


def remove(*containers):
    podman("rm", "--force", "--time=0", "--ignore", *containers)


def clean_up(*command):
    """Tidy after the tests. A failure is shown but does not fail them.

    Rootless Podman on some hosts may not stop its own network helper, and then
    reports an error for a container that it did remove.
    """
    result = podman(*command, check=False)
    if result.returncode:
        print(f"clean-up: podman {' '.join(command)}: {result.stderr.strip()}", file=sys.stderr)


class Play:
    """The outcome of one ansible-playbook run."""

    def __init__(self, result):
        self.returncode = result.returncode
        self.output = result.stdout + result.stderr
        self.changed = {m[1]: int(m[2]) for m in re.finditer(r"^(\S+)\s+: ok=\d+\s+changed=(\d+)", result.stdout, re.M)}


class Case(unittest.TestCase):
    """A test with its own work directory and inventory."""

    name = ""
    target = ""

    @classmethod
    def setUpClass(cls):
        cls.work = BUILD / cls.name
        shutil.rmtree(cls.work, ignore_errors=True)
        cls.work.mkdir(parents=True, mode=0o700)
        cls.settings = {}
        cls.secrets = set()

    @classmethod
    def start_target(cls):
        podman("build", "--quiet", "--tag", TARGET_IMAGE, ROOT / "tests/integration/target")
        remove(cls.target)
        cls.addClassCleanup(clean_up, "rm", "--force", "--time=0", "--ignore", cls.target)
        podman("run", "--detach", "--name", cls.target, "--systemd=always", "--network=none", TARGET_IMAGE)
        for _ in range(60):
            state = cls.inside("systemctl", "is-system-running", check=False).stdout.strip()
            if state in ("running", "degraded"):
                return
            time.sleep(1)
        raise AssertionError(f"systemd did not start in {cls.target}: {state}")

    @classmethod
    def inside(cls, *command, **options):
        return podman("exec", cls.target, *command, **options)

    def inventory(self):
        local = {"ansible_connection": "local", "ansible_python_interpreter": sys.executable}
        hosts = {"getter": local}
        if self.target:
            hosts[self.target] = {"ansible_connection": "containers.podman.podman", "ansible_user": "root"}
        return {"all": {"hosts": hosts, "children": {"cert_get": {"hosts": {"getter": {}}}}}}

    def play(self, name, *arguments, ok=True, environment=None, **settings):
        """Run one of the collection's playbooks, and check that nothing secret is printed."""
        (self.work / "inventory.json").write_text(json.dumps(self.inventory()))
        (self.work / "settings.json").write_text(json.dumps({**self.settings, **settings}))
        result = Play(subprocess.run(
            [pathlib.Path(sys.executable).parent / "ansible-playbook", "-vvv", "--diff",
             "-i", self.work / "inventory.json", "-e", f"@{self.work / 'settings.json'}",
             *arguments, f"grumpylab.cert_get_put.{name}"],
            capture_output=True, text=True, env={**os.environ, **ANSIBLE_ENVIRONMENT, **(environment or {})},
        ))
        self.assertNotIn("PRIVATE KEY", result.output)
        for secret in self.secrets | {TOKEN}:
            self.assertNotIn(secret, result.output)
        self.assertEqual(result.returncode == 0, ok, result.output[-6000:])
        return result
