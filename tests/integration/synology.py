# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Shared parts of the tests for a Synology NAS."""

import json
import pathlib

from harness import Case, podman
from certs import Authority, self_signed

NAME = "nas.example.com"
ARCHIVE = "/usr/syno/etc/certificate/_archive"
OURS = "/var/lib/cert_get_put/synology/nas"
WEB = {"display_name": "DSM Desktop Service", "service": "default", "subscriber": "system"}


class SynologyCase(Case):
    """A test against a container that plays a Synology NAS (nas/synowebapi.py says how far)."""

    target_directory, target_image = "nas", "localhost/cert-get-put-test-nas"
    pipelining = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.authority = Authority()
        cls.start_target()
        cls.factory, key = self_signed("factory.example.net", days=3650)
        cls.secrets = {key.splitlines()[1]}
        for name, text in (("cert", cls.factory), ("fullchain", cls.factory), ("privkey", key)):
            cls.write(f"{ARCHIVE}/factory/{name}.pem", text)
        cls.write(f"{ARCHIVE}/DEFAULT", "factory")
        cls.save({"factory": {"desc": "", "services": [WEB]}})

    @classmethod
    def write(cls, path, text):
        cls.inside("mkdir", "-p", str(pathlib.PurePosixPath(path).parent))
        podman("exec", "--interactive", cls.target, "tee", path, input=text)

    @classmethod
    def save(cls, info):
        cls.write(f"{ARCHIVE}/INFO", json.dumps(info))

    def info(self):
        return json.loads(self.inside("cat", f"{ARCHIVE}/INFO").stdout)

    def supply(self):
        """A new certificate from the source; returns its text."""
        certificate, chain, key = self.authority.issue([NAME])
        for name, text in (("cert", certificate), ("chain", chain), ("privkey", key)):
            (self.work / f"{name}.pem").write_text(text)
        type(self).secrets = self.secrets | {key.splitlines()[1]}
        return certificate

    def entry(self, **target):
        return {
            "cert_get_put_get_become": False,
            "cert_get_put_synology_wait_seconds": 8,
            "cert_get_put_certificates": [{
                "name": "nas",
                "names": [NAME],
                "source": {
                    "type": "files",
                    "certificate": str(self.work / "cert.pem"),
                    "chain": str(self.work / "chain.pem"),
                    "private_key": str(self.work / "privkey.pem"),
                },
                "targets": [{"hosts": [self.target], "method": "synology", "tls_check": {"port": 5001}, **target}],
            }],
        }

    def put(self, *arguments, playbook="put", ok=True, **settings):
        return self.play(playbook, *arguments, ok=ok, **{**self.entry(), **settings})

    def number(self):
        [number] = [number for number, entry in self.info().items() if entry["desc"] == "nas"]
        return number

    def stored(self):
        """The certificate that DSM has under our description."""
        return self.inside("cat", f"{ARCHIVE}/{self.number()}/cert.pem").stdout

    def served(self):
        ask = "import ssl; print(ssl.get_server_certificate(('127.0.0.1', 5001)), end='')"
        return self.inside("python3", "-c", ask).stdout

    def imports(self):
        return self.inside("cat", "/run/calls", check=False).stdout.count("import")

    def behave(self, *names, slow=None):
        """What the stand-in does wrong from now on; nothing without a name."""
        self.inside("rm", "-f", *(f"/run/{name}" for name in ("refuse", "forget", "stuck", "garbled", "slow", "keep-default", "die")))
        for name in names:
            self.inside("touch", f"/run/{name}")
        if slow:
            self.write("/run/slow", str(slow))

    def default(self):
        return self.inside("cat", f"{ARCHIVE}/DEFAULT").stdout

    def fresh(self, *others):
        """The NAS as it came, or with more certificates in its list, and nothing of ours on it."""
        self.behave()
        self.inside("sh", "-c", f"rm -rf /var/lib/cert_get_put; cd {ARCHIVE}; for one in *; do [ $one = factory ] || rm -rf $one; done")
        info = {"factory": {"desc": "", "services": [WEB]}}
        for name, description in others:
            certificate, key = self_signed(f"{name}.example.net", days=300)
            type(self).secrets = self.secrets | {key.splitlines()[1]}
            for part, text in (("cert", certificate), ("fullchain", certificate), ("privkey", key)):
                self.write(f"{ARCHIVE}/{name}/{part}.pem", text)
            info[name] = {"desc": description, "services": []}
        self.write(f"{ARCHIVE}/DEFAULT", "factory")
        self.save(info)
        self.inside("systemctl", "restart", "web")

    def assign(self, number):
        """By hand, in Control Panel."""
        info = self.info()
        for name, entry in info.items():
            entry["services"] = [WEB] if name == number else []
        self.save(info)
        self.inside("systemctl", "restart", "web")

    def pending(self):
        return self.inside("test", "-e", "/var/lib/cert_get_put/installed/nas/pending", check=False).returncode == 0

    def fails(self, message, *arguments, **settings):
        # Ansible may break a long message; a line's end counts as a space here.
        self.assertIn(message, " ".join(self.put(*arguments, ok=False, **settings).output.replace("\\n", " ").split()))
