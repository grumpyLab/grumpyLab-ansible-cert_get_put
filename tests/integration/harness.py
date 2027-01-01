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

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from certs import Authority  # noqa: E402

BUILD = ROOT / "build" / "integration"
ANSIBLE_ENVIRONMENT = {
    "ANSIBLE_HOME": str(ROOT / "build/ansible-home"),
    "ANSIBLE_COLLECTIONS_PATH": str(ROOT / "build/collections"),
    "ANSIBLE_CONFIG": str(ROOT / "tests/ansible.cfg"),
}
TARGET_IMAGE = "localhost/cert-get-put-test-target"
NETWORK = "cert-get-put-test"
ACME, DNS = "cert-get-put-test-acme", "cert-get-put-test-dns"
# Pebble, the ACME server made for testing clients.
ACME_IMAGE = "ghcr.io/letsencrypt/pebble@sha256:0c81f05db371f436c97fb894bd6d2ab8fc9c8e2ce40f8bef8a8e15941bcd75ef"
PYTHON_IMAGE = "docker.io/library/python@sha256:b47659d21a60135f52f162f9a9234784dcef99bdbaf6cd57c8486bfd0eddb29d"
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


def example_provider(name):
    return yaml.safe_load((ROOT / f"examples/providers/{name}.yml").read_text())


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
    # The directory with the target's Containerfile, and the name of the image.
    target_directory, target_image = "target", TARGET_IMAGE
    # Off for most tests, so that they also cover Ansible's temporary files. A long
    # test turns it on: Podman keeps a process for minutes after every `exec`, and
    # they can use up the memory of a small Podman machine.
    pipelining = False

    @classmethod
    def setUpClass(cls):
        cls.work = BUILD / cls.name
        shutil.rmtree(cls.work, ignore_errors=True)
        cls.work.mkdir(parents=True, mode=0o700)
        cls.settings = {}
        cls.secrets = set()

    @classmethod
    def start_target(cls):
        podman("build", "--quiet", "--tag", cls.target_image, ROOT / "tests/integration" / cls.target_directory)
        remove(cls.target)
        cls.addClassCleanup(clean_up, "rm", "--force", "--time=0", "--ignore", cls.target)
        podman("run", "--detach", "--name", cls.target, "--systemd=always", "--network=none", cls.target_image)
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
            # Nobody is there to answer a prompt.
            stdin=subprocess.DEVNULL, capture_output=True, text=True, env={**os.environ, **ANSIBLE_ENVIRONMENT, "ANSIBLE_PIPELINING": str(self.pipelining), **(environment or {})},
        ))
        self.assertNotIn("PRIVATE KEY", result.output)
        for secret in self.secrets | {TOKEN}:
            self.assertNotIn(secret, result.output)
        self.assertEqual(result.returncode == 0, ok, result.output[-6000:])
        return result


class AcmeCase(Case):
    """A test that requests certificates, from a local ACME server and a fake Cloudflare API.

    Every container is on an internal Podman network, which has no route out, so
    the test cannot reach a real certificate authority or DNS provider.
    """

    # The certificates of the test: name in the list, and DNS name.
    names = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.authority = Authority()
        if cls.target:
            cls.start_target()
        remove(ACME, DNS)
        podman("network", "rm", "--force", NETWORK)
        cls.addClassCleanup(clean_up, "network", "rm", "--force", NETWORK)
        cls.addClassCleanup(clean_up, "rm", "--force", "--time=0", "--ignore", ACME, DNS)
        podman("network", "create", "--internal", NETWORK)
        provider = cls.start_provider()
        cls.start_authority()
        time.sleep(2)
        cls.state = cls.work / "state"
        cls.settings = {
            "cert_get_put_environment": "custom",
            "cert_get_put_acme_server": f"https://{ACME}:14000/dir",
            "cert_get_put_state_dir": str(cls.state),
            "cert_get_put_get_become": False,
            "cert_get_put_agree_tos": True,
            "cert_get_put_podman_extra_args": [f"--network={NETWORK}"],
            # Without a profile Pebble picks one at random, and one of them lasts six days.
            "cert_get_put_certbot_extra_args": ["--no-verify-ssl", "--required-profile=default"],
            **provider,
            # The DNS servers of the tests answer with a new record at once.
            "cert_get_put_dns_propagation_seconds": 0,
        }

    @classmethod
    def start_authority(cls):
        podman("run", "--detach", "--name", ACME, "--network", NETWORK, "--env", "PEBBLE_VA_ALWAYS_VALID=1",
               "--env", "PEBBLE_VA_NOSLEEP=1", "--env", "PEBBLE_WFE_NONCEREJECT=0", ACME_IMAGE)

    @classmethod
    def start_provider(cls):
        """Start a DNS provider, and return the settings for it: here the Cloudflare example and a fake API."""
        podman("run", "--detach", "--name", DNS, "--network", NETWORK, "--env", f"FAKE_TOKEN={TOKEN}",
               "--volume", f"{ROOT / 'tests/integration/services'}:/srv:ro,z", PYTHON_IMAGE,
               "python", "/srv/fake_cloudflare.py")
        return {**example_provider("cloudflare"), "cert_get_put_dns_environment": {"CLOUDFLARE_BASE_URL": f"http://{DNS}:8080"}}

    def get(self, *arguments, ok=True, token=TOKEN, playbook="get", **settings):
        return self.play(playbook, *arguments, ok=ok, environment={"CERT_GET_PUT_DNS_TOKEN": token}, **settings)

    def stored(self, name):
        return (self.state / f"custom/live/{name}/fullchain.pem").read_text()

    def leave(self, **days_left):
        """Give stored certificates this many days, and return their text."""
        for name, days in days_left.items():
            if not (self.state / f"custom/live/{name}").exists():
                self.plant(name)
            certificate, chain, key = self.authority.issue([self.names[name]], days=90, age=90 - days)
            type(self).secrets = self.secrets | {key.splitlines()[1]}
            for part, text in (("cert", certificate), ("chain", chain), ("fullchain", certificate + chain), ("privkey", key)):
                (self.state / f"custom/live/{name}/{part}.pem").resolve().write_text(text)
        return {name: self.stored(name) for name in days_left}

    def plant(self, name):
        """Make certbot know a certificate that it never requested, by the example of "app"."""
        store = self.state / "custom"
        for kind in ("archive", "live"):
            (store / kind / name).mkdir(mode=0o700)
        for part in ("cert", "chain", "fullchain", "privkey"):
            (store / f"archive/{name}/{part}1.pem").touch(mode=0o600)
            (store / f"live/{name}/{part}.pem").symlink_to(f"../../archive/{name}/{part}1.pem")
        settings = (store / "renewal/app.conf").read_text()
        (store / f"renewal/{name}.conf").write_text(re.sub(r"/app\b", f"/{name}", settings))


class RenewalCase(AcmeCase):
    """A test that gives stored certificates an age, and makes the requests for one name fail.

    The test puts a certificate with the wanted number of days left in the store,
    in place of the one that certbot got.

    The name "flaky" cannot be validated as long as the DNS provider refuses
    example.net. It must not get a certificate from the ACME server before its test
    ends: Pebble sometimes accepts a name again without a new validation, and the
    request would then succeed.
    """

    pipelining = True
    names = {"app": "app.example.com", "other": "other.example.com", "flaky": "flaky.example.net", "new": "new.example.net"}
    # Comes before the other target host, and gets only the certificate "new".
    first = "cert-get-put-test-first"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        podman("exec", DNS, "touch", "/tmp/refuse-example.net")

    def inventory(self):
        inventory = super().inventory()
        # The same container under a second name, so that the plays see two target hosts.
        hosts = inventory["all"]["hosts"]
        inventory["all"]["hosts"] = {self.first: {**hosts[self.target], "ansible_host": self.target}, **hosts}
        return inventory

    def entries(self, *names, windows=None):
        result = []
        for name in names or ("flaky", "app"):
            entry = {"name": name, "names": [self.names[name]], "targets": [{
                "hosts": [self.first if name == "new" else self.target],
                "directories": [{"path": f"/etc/{name}"}],
                "files": [
                    {"content": "fullchain", "path": f"/etc/{name}/fullchain.pem"},
                    {"content": "key", "path": f"/etc/{name}/key.pem"},
                ],
            }]}
            if name in (windows or {}):
                entry["renew_before_days"] = windows[name]
            result.append(entry)
        return {"cert_get_put_certificates": result}

    def site(self, *arguments, **options):
        return self.get(*arguments, playbook="site", **options)

    def installed(self, name):
        return self.inside("cat", f"/etc/{name}/fullchain.pem").stdout


class JobsCase(AcmeCase):
    """A test that runs get and put on their own, for a real service and for a second host."""

    names = {"app": "app.example.com", "other": "other.example.com"}
    # The same container under a second name, as a host that only gets "other".
    first = "cert-get-put-test-first"
    get_host = "getter"
    pipelining = True

    def inventory(self):
        inventory = super().inventory()
        hosts = inventory["all"]["hosts"]
        inventory["all"]["hosts"] = {self.first: {**hosts[self.target], "ansible_host": self.target}, **hosts}
        inventory["all"]["children"] = {"cert_get": {"hosts": {self.get_host: {}}}} if self.get_host else {}
        return inventory

    def entries(self):
        return {"cert_get_put_certificates": [
            {"name": "other", "names": [self.names["other"]], "targets": [{
                "hosts": [self.first],
                "directories": [{"path": "/etc/other"}],
                "files": [{"content": "combined", "path": "/etc/other/combined.pem"}],
            }]},
            {"name": "app", "names": [self.names["app"]], "targets": [{
                "hosts": [self.target],
                "directories": [{"path": "/etc/tlsapp", "group": "tlsapp", "mode": "0750"}],
                "files": [
                    {"content": "fullchain", "path": "/etc/tlsapp/fullchain.pem"},
                    {"content": "key", "path": "/etc/tlsapp/key.pem", "group": "tlsapp", "mode": "0640"},
                ],
                "services": [{"name": "tlsapp", "action": "restart"}],
                "tls_check": {"port": 8443},
            }]},
        ]}

    def put(self, *arguments, playbook="put", **options):
        return self.play(playbook, *arguments, **{**self.entries(), **options})

    def installed(self, path="/etc/tlsapp/fullchain.pem"):
        return self.inside("cat", path).stdout


CREDENTIALS = "/etc/cert_get_put/credentials"


class TimerCase(Case):
    """A get host with a real systemd and the timer. The renewal itself never starts."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.start_target()
        cls.settings = {
            "cert_get_put_timer_enabled": True,
            "cert_get_put_environment": "production",
            "cert_get_put_dns_credentials_file": CREDENTIALS,
            **example_provider("cloudflare"),
        }

    def inventory(self):
        inventory = super().inventory()
        inventory["all"]["children"]["cert_get"]["hosts"] = {self.target: {}}
        return inventory


class TimerUnitsCase(TimerCase):
    """The same, with the credentials there, and with questions to systemd about the units."""

    pipelining = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inside("sh", "-c", f"umask 077 && mkdir -p /etc/cert_get_put && echo 'dns_cloudflare_api_token = {TOKEN}' > {CREDENTIALS}")

    LATER = {"cert_get_put_timer_schedule": "*-*-* 07:00:00"}

    def timer(self):
        """Whether the timer is active, and since when."""
        return self.inside("systemctl", "show", "cert-get-put.timer", "--property=ActiveState,ActiveEnterTimestampMonotonic").stdout

    @staticmethod
    def words(done):
        """The output without the line breaks that Ansible puts into a long message."""
        return " ".join(done.output.split())

    def loaded(self, unit):
        return self.inside("systemctl", "show", unit, "--property=LoadState", "--value").stdout.strip()

    def works(self):
        """The timer is there for the next start of the host, and has a next time."""
        self.assertEqual(self.inside("systemctl", "is-enabled", "cert-get-put.timer").stdout.strip(), "enabled")
        self.assertIn("ActiveState=active", self.timer())
        self.assertRegex(self.inside("systemctl", "show", "cert-get-put.timer", "--property=NextElapseUSecRealtime").stdout, r"=\S")
        self.assertEqual({self.loaded("cert-get-put.service"), self.loaded("cert-get-put.timer")}, {"loaded"})

    def without_units(self):
        """As on a new host."""
        self.inside("systemctl", "disable", "--now", "cert-get-put.timer")
        self.inside("rm", "/etc/containers/systemd/cert-get-put.container", "/etc/systemd/system/cert-get-put.timer")
        self.inside("systemctl", "daemon-reload")
