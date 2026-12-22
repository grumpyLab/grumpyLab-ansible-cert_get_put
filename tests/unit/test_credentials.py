# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The files that hand credentials to certbot, and their removal from output and from commits."""

import base64
import json
import pathlib
import re
import secrets
import subprocess
import sys
import unittest
from urllib.parse import quote

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "plugins/plugin_utils"), str(ROOT / "plugins/module_utils")]

from credentials import credential_files  # noqa: E402
from environment import environment_variables  # noqa: E402
from redaction import credential_values, redact  # noqa: E402


class FilesTest(unittest.TestCase):
    def problems(self, *arguments):
        result = credential_files(*arguments)
        return "; ".join(result["problems"])

    def test_several_fields_and_variables(self):
        result = credential_files({"dns_x_user": "me", "dns_x_secret": 'a#b"c= d', "dns_x_port": 53}, {"X_KEY": "a b#c"}, "kid", "a_b-c=")
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["files"], {
            "credentials": "dns_x_user = \"me\"\ndns_x_secret = 'a#b\"c= d'\ndns_x_port = \"53\"\n",
            "environment": "X_KEY=a b#c\n",
            "account": "eab-kid = kid\neab-hmac-key = a_b-c=\n",
        })

    def test_environment_file_reads_back(self):
        # What the local runner hands to certbot is what Podman's --env-file would.
        text = credential_files({}, {"X_KEY": "a b#c", "Y": "'q'=1"})["files"]["environment"]
        self.assertEqual(environment_variables(text), ({"X_KEY": "a b#c", "Y": "'q'=1"}, []))
        self.assertEqual(environment_variables("\n  # note\n  Z=1\n"), ({"Z": "1"}, []))

    def test_environment_file_problems_hide_the_line(self):
        variables, problems = environment_variables("A=1\nsecret-value-here\n2B=x\n")
        self.assertEqual(variables, {"A": "1"})
        self.assertEqual(problems, ["line 2 is not NAME=value", "line 3 is not NAME=value"])

    def test_only_needed_files(self):
        self.assertEqual(credential_files({}, {}), {"problems": [], "files": {}})

    def test_problems_name_the_key_and_never_the_value(self):
        hidden = "hidden-value"
        for arguments, part in (
            (({"dns_x_token": ""}, {}), "'dns_x_token' is empty"),
            (({"dns_x_token": None}, {}), "'dns_x_token' is empty"),
            (({}, {"X_KEY": hidden + "\nOTHER=1"}), "'X_KEY' has more than one line"),
            (({"dns_x_token": hidden + "'\""}, {}), "cannot read"),
            (({"dns_x_token": hidden + "%(x)s"}, {}), "cannot read"),
            (({"a b": hidden}, {}), "not a plain name"),
            ((hidden, {}), "must be a mapping"),
            (({}, {}, "kid", ""), "belong together"),
            (({}, {}, "kid", hidden + " x"), "do not belong there"),
        ):
            text = self.problems(*arguments)
            self.assertIn(part, text)
            self.assertNotIn(hidden, text)


class RedactionTest(unittest.TestCase):
    def test_every_value_of_every_format(self):
        texts = (
            '# comment\n[section]\ndns_x_user = first-value\ndns_x_secret = "second/value+=="\ndns_x_port = 53\n',
            "X_USER=first-value\nexport X_SECRET=second/value+==\n",
            json.dumps({"user": "first-value", "nested": [{"key": "second/value+=="}], "flag": True, "port": 53}),
            "first-value\nsecond/value+==\n",
        )
        for text in texts:
            output = redact("port 53: first-value and second/value+==.", credential_values(text))
            self.assertEqual(output, "port 53: (removed) and (removed).", text)

    def test_files_that_the_collection_writes(self):
        value = "a#b = c"
        for text in credential_files({"dns_x_secret": value}, {"X": value}, "kid-1", "hmac-value")["files"].values():
            for secret in (value, "kid-1", "hmac-value"):
                if secret in text:
                    self.assertNotIn(secret, redact(f"<{secret}>", credential_values(text)))

    def test_other_forms_of_a_value(self):
        value = "se cret/+\\value="
        for form in (quote(value), quote(value, safe=""), json.dumps(value), repr(value), base64.b64encode(value.encode()).decode()):
            self.assertNotIn(form.strip("\"'"), redact(f"x {form} y", [value]))

    def test_base64_at_every_alignment(self):
        """What stays must be the same for any value of that length, so that it tells nothing."""
        for length in range(4, 12):
            first, second = "fake-Value/1"[:length], "Zq~?>9+x_7Yk"[:length]
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                for before in ("", "u", "us", "user:", "robot:", "a-name:"):
                    for after in ("", "x", "xy", ":rest"):
                        with self.subTest(length=length, before=before, after=after):
                            outputs = {
                                redact(f"Basic {encode((before + value + after).encode()).decode()} end", [value])
                                for value in (first, second)
                            }
                            self.assertEqual(len(outputs), 1, outputs)
                            output = outputs.pop()
                            self.assertRegex(output, r"^Basic \S*\(removed\)\S* end$")

    def test_base64_of_user_and_password(self):
        header = base64.b64encode(b"robot:fake-password").decode()
        self.assertEqual(redact(f"Authorization: Basic {header}", ["fake-password"]), "Authorization: Basic cm9ib3Q6(removed)")
        for encoding in ("utf-8", "latin-1"):
            header = base64.b64encode("me:f\u00e4ke-w\u00f6rd".encode(encoding)).decode()
            self.assertRegex(redact(header, ["f\u00e4ke-w\u00f6rd"]), r"^bWU6\(removed\)$")

    def test_other_text_stays(self):
        text = "Renewing www.example.com: see /etc/letsencrypt/live/www/cert.pem == done"
        self.assertEqual(redact(text, ["fake-password", "robot"]), text)

    def test_key_with_several_lines(self):
        lines = ["-----BEGIN KEY-----", "bGluZSBvbmU", "bGluZSB0d28", "-----END KEY-----"]
        text = json.dumps({"private_key": "\n".join(lines)})
        output = redact("part: bGluZSB0d28", credential_values(text))
        self.assertEqual(output, "part: (removed)")


class ExampleTest(unittest.TestCase):
    def test_examples(self):
        names = {path.stem for path in (ROOT / "examples/providers").glob("*.yml")}
        self.assertEqual(names, {"cloudflare", "rfc2136", "route53"})
        for name in names:
            data = yaml.safe_load((ROOT / f"examples/providers/{name}.yml").read_text())
            self.assertEqual(data["cert_get_put_dns_plugin"], f"dns-{name}")
            self.assertRegex(data["cert_get_put_image"], rf"^docker\.io/certbot/dns-{name}@sha256:[0-9a-f]{{64}}$")
            result = credential_files(data.get("cert_get_put_dns_credentials", {}), data.get("cert_get_put_dns_environment", {}))
            self.assertEqual(result["problems"], [])

    def test_no_code_knows_a_provider(self):
        """No role, playbook or plugin has the name of a provider in its code."""
        for path in [*(ROOT / "roles").rglob("*"), *(ROOT / "playbooks").rglob("*"), *(ROOT / "plugins").rglob("*.py")]:
            if path.is_file() and path.suffix != ".pyc":
                lines = [line for line in path.read_text().lower().splitlines() if not line.lstrip().startswith("#")]
                for name in ("cloudflare", "route53"):
                    self.assertNotIn(name, "\n".join(lines), path)


class SecretScanTest(unittest.TestCase):
    def found(self, text):
        result = subprocess.run(
            ["gitleaks", "stdin", "--config", str(ROOT / ".gitleaks.toml"), "--redact=100", "--no-banner"],
            input=text, capture_output=True, text=True, check=False,
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode == 1

    def test_credentials_of_any_provider(self):
        for first in ("", "/", "+"):  # Base64 can start with any of its characters
            value = first + base64.b64encode(secrets.token_bytes(40)).decode()
            for line in (
                f"dns_cloudflare_api_token = {value}", f'dns_rfc2136_secret: "{value}"', f"dns_ovh_application_secret = {value}",
                f"dns_other_password={value}", f"vault_dns_other_password: {value}",
                f"eab-hmac-key = {value}", f"cert_get_put_eab_hmac_key: {value}", f"CERT_GET_PUT_EAB_HMAC_KEY={value}",
            ):
                with self.subTest(name=re.split("[ =:]", line)[0], first=first):
                    self.assertTrue(self.found(line))

    def test_references_are_fine(self):
        for path in (ROOT / "examples/providers").glob("*.yml"):
            self.assertFalse(self.found(path.read_text()), path)


if __name__ == "__main__":
    unittest.main()
