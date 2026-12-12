# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A second DNS provider, with several credentials: a real BIND that takes signed updates (RFC 2136).

Here the ACME server really looks up the record, and accepts only accounts that
are bound with a key (EAB).
"""

import base64
import json
import pathlib
import secrets
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ACME, ACME_IMAGE, DNS, NETWORK, ROOT, AcmeCase, example_provider, podman, run  # noqa: E402

NAMESERVER_IMAGE = "localhost/cert-get-put-test-nameserver"
CONFIGURATION = """
options {{ directory "/var/cache/bind"; recursion no; listen-on {{ any; }}; listen-on-v6 {{ none; }}; dnssec-validation no; }};
key "cert-get-put." {{ algorithm hmac-sha512; secret "{secret}"; }};
zone "example.com" {{
    type primary;
    file "/var/lib/bind/example.com";
    update-policy {{ grant cert-get-put. subdomain example.com. TXT; }};
}};
"""
ZONE = """$TTL 60
@ IN SOA ns.example.com. hostmaster.example.com. 1 3600 600 86400 60
@ IN NS ns.example.com.
ns IN A 192.0.2.53
"""


class ProviderTest(AcmeCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "provider"
    target = "cert-get-put-test-provider"

    @classmethod
    def start_provider(cls):
        cls.key = base64.b64encode(secrets.token_bytes(64)).decode()
        cls.binding = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode()
        cls.secrets = {cls.key, cls.binding}
        files = cls.work / "nameserver"
        files.mkdir()
        (files / "named.conf").write_text(CONFIGURATION.format(secret=cls.key))
        (files / "example.com").write_text(ZONE)
        podman("build", "--quiet", "--tag", NAMESERVER_IMAGE, ROOT / "tests/integration/nameserver")
        podman("run", "--detach", "--name", DNS, "--network", NETWORK, "--volume", f"{files}:/etc/test:ro,z", NAMESERVER_IMAGE)
        networks = json.loads(podman("inspect", DNS).stdout)[0]["NetworkSettings"]["Networks"]
        cls.address = networks[NETWORK]["IPAddress"]
        settings = example_provider("rfc2136")
        settings["cert_get_put_dns_credentials"]["dns_rfc2136_server"] = cls.address
        return {**settings, "cert_get_put_eab_kid": "customer-1", "cert_get_put_eab_hmac_key": cls.binding}

    @classmethod
    def start_authority(cls):
        configuration = cls.work / "pebble.json"
        configuration.write_text(json.dumps({"pebble": {
            "listenAddress": "0.0.0.0:14000",
            "managementListenAddress": "0.0.0.0:15000",
            "certificate": "test/certs/localhost/cert.pem",
            "privateKey": "test/certs/localhost/key.pem",
            "httpPort": 5002,
            "tlsPort": 5001,
            "externalAccountBindingRequired": True,
            "externalAccountMACKeys": {"customer-1": cls.binding},
            "profiles": {"default": {"description": "90 days", "validityPeriod": 7776000}},
        }}))
        podman("run", "--detach", "--name", ACME, "--network", NETWORK, "--env", "PEBBLE_VA_NOSLEEP=1",
               "--env", "PEBBLE_WFE_NONCEREJECT=0", "--volume", f"{configuration}:/pebble.json:ro,z", ACME_IMAGE,
               "-config", "/pebble.json", "-dnsserver", f"{cls.address}:53")

    def request(self, ok=True, key=None, **settings):
        entries = [{"name": "app", "names": ["app.example.com", "*.app.example.com"]}]
        return self.get(ok=ok, token=key or self.key, **{"cert_get_put_certificates": entries, **settings})

    def test_00_proof(self):
        self.fail("Deliberate, to prove that the job check fails; the next commits remove it.")

    def test_01_a_provider_must_be_chosen(self):
        for options in ({"cert_get_put_dns_plugin": ""}, {"cert_get_put_image": ""}, {"cert_get_put_image": "docker.io/certbot/dns-rfc2136:latest"}):
            self.assertIn("No usable DNS provider", self.request(ok=False, **options).output)
        self.assertIn("No usable credentials for dns-rfc2136: there are none",
                      self.request(ok=False, cert_get_put_dns_credentials={}).output)
        self.assertIn("belong together", self.request(ok=False, cert_get_put_eab_hmac_key="").output)
        self.assertFalse(self.state.exists())

    def test_02_account_must_be_bound(self):
        result = self.request(ok=False, cert_get_put_eab_kid="", cert_get_put_eab_hmac_key="")
        self.assertIn("certbot failed", result.output)

    def test_03_wrong_key_is_reported_and_hidden(self):
        wrong = base64.b64encode(secrets.token_bytes(64)).decode()
        type(self).secrets = self.secrets | {wrong}
        self.assertIn("certbot failed", self.request(ok=False, key=wrong).output)
        self.assertNotIn("adding an RR", podman("logs", DNS).stderr)

    def test_04_request_with_several_credentials(self):
        self.assertGreater(self.request().changed["getter"], 0)
        self.assertTrue((self.state / "custom/live/app/cert.pem").exists())
        log = podman("logs", DNS).stderr
        self.assertIn("adding an RR at '_acme-challenge.app.example.com' TXT", log)
        self.assertEqual(log.count("adding an RR"), log.count("deleting an RR"))
        self.assertEqual(self.request().changed["getter"], 0)

    def test_05_no_credential_stays_behind(self):
        for secret in (self.key, self.binding):
            self.assertEqual(run("grep", "-rlF", secret, self.state, check=False).stdout, "")
        self.assertEqual(list(self.state.glob("credentials.*")), [])

    def test_06_the_bound_account_needs_the_key_no_more(self):
        self.request(cert_get_put_force=True, cert_get_put_eab_kid="", cert_get_put_eab_hmac_key="")


if __name__ == "__main__":
    unittest.main()
