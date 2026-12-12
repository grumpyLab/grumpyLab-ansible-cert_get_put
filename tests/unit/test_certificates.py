# Copyright 2026 jdkelleher
# SPDX-License-Identifier: Apache-2.0
"""The certificate list, the due decision, validation and the expiry report."""

import copy
import pathlib
import sys
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "plugins" / "plugin_utils")]

import certificates as logic  # noqa: E402
from certs import Authority, key_pem, new_key  # noqa: E402

CA = Authority()
MINIMAL = {
    "name": "www",
    "names": ["www.example.com"],
    "targets": [{"hosts": ["web01"], "files": [{"content": "combined", "path": "/etc/ssl/www.pem"}]}],
}


def entry(**changes):
    return {**copy.deepcopy(MINIMAL), **changes}


def target(**changes):
    return {**copy.deepcopy(MINIMAL["targets"][0]), **changes}


class ListTest(unittest.TestCase):
    def problems(self, *entries, inventory=None):
        with self.assertRaises(logic.CertificateListError) as caught:
            logic.normalize(list(entries), inventory)
        return "\n".join(caught.exception.problems)

    def test_defaults(self):
        result = logic.normalize([entry()])[0]
        self.assertEqual(result["source"], {"type": "certbot"})
        self.assertEqual(result["key_type"], "ecdsa")
        item = result["targets"][0]
        self.assertEqual(item["method"], "file")
        self.assertEqual(
            item["files"][0],
            {"content": "combined", "path": "/etc/ssl/www.pem", "owner": "root", "group": "root", "mode": "0600"},
        )

    def test_example_list_is_valid(self):
        data = yaml.safe_load((ROOT / "examples/group_vars/all/certificates.yml").read_text())
        inventory = {
            "all": ["web01.example.com", "web02.example.com", "directory.example.com", "podman01.example.com"],
            "web": ["web01.example.com", "web02.example.com"],
        }
        result = logic.normalize(data["cert_get_put_certificates"], inventory)
        self.assertEqual([item["name"] for item in result], ["www", "ldap", "intranet"])
        self.assertEqual(
            [plan["id"] for plan in logic.for_host(result, "web01.example.com", ["web"])], ["www", "intranet"]
        )

    def test_empty_list(self):
        self.assertEqual(logic.normalize([]), [])

    def test_every_problem_is_reported_at_once(self):
        text = self.problems(
            entry(name="../www", names=["not a name", "www.example.com", "www.example.com"], key_type="dsa", colour="red")
        )
        for part in ("invalid value '../www'", "not a valid DNS name", "listed twice", "must be one of: ecdsa, rsa", "unknown key 'colour'"):
            self.assertIn(part, text)

    def test_names_are_unique(self):
        self.assertIn("used by another entry", self.problems(entry(), entry()))

    def test_readable_key_is_refused(self):
        for content in ("key", "combined"):
            files = [{"content": "certificate", "path": "/a"}, {"content": content, "path": "/b", "mode": "0644"}]
            self.assertIn("every user read a private key", self.problems(entry(targets=[target(files=files)])))

    def test_unquoted_mode_is_refused(self):
        files = [{"content": "fullchain", "path": "/a", "mode": 0o644}]
        self.assertIn("quoted octal", self.problems(entry(targets=[target(files=files)])))

    def test_paths(self):
        for path in ("relative", "/etc/../shadow", "/etc/"):
            files = [{"content": "fullchain", "path": path}]
            self.assertIn("absolute path", self.problems(entry(targets=[target(files=files)])))

    def test_a_target_needs_a_certificate(self):
        self.assertIn("needs one of", self.problems(entry(targets=[target(files=[{"content": "key", "path": "/a"}])])))

    def test_unknown_method_source_and_action(self):
        text = self.problems(
            entry(source={"type": "magic"}, targets=[target(method="api", services=[{"name": "nginx", "action": "stop"}])])
        )
        self.assertIn("must be one of: certbot, files", text)
        self.assertIn("must be one of: file", text)
        self.assertIn("must be one of: reload, restart", text)

    def test_unknown_host(self):
        self.assertIn("'web01' is not a host or group", self.problems(entry(), inventory={"all": ["web02"]}))

    def test_addresses_only_without_certbot(self):
        self.assertIn("not a valid DNS name", self.problems(entry(names=["192.0.2.1"])))
        source = {"type": "files", "certificate": "/c", "private_key": "/k"}
        self.assertEqual(logic.normalize([entry(names=["192.0.2.1"], source=source)])[0]["names"], ["192.0.2.1"])

    def test_targets_by_group_and_conflicts(self):
        both = [target(hosts=["web"]), target(hosts=["web01"], files=[{"content": "fullchain", "path": "/other"}])]
        listed = logic.normalize([entry(targets=both)])
        with self.assertRaisesRegex(logic.CertificateListError, "different 'id'"):
            logic.for_host(listed, "web01", ["web"])
        both[1]["id"] = "second"
        listed = logic.normalize([entry(targets=both)])
        self.assertEqual([plan["id"] for plan in logic.for_host(listed, "web01", ["web"])], ["www", "www-second"])
        self.assertEqual([plan["id"] for plan in logic.for_host(listed, "web02", ["web"])], ["www"])
        self.assertEqual(logic.for_host(listed, "db01", []), [])

    def test_two_entries_cannot_share_a_path(self):
        listed = logic.normalize([entry(), entry(name="other")])
        with self.assertRaisesRegex(logic.CertificateListError, "already used by www"):
            logic.for_host(listed, "web01", [])


class DueTest(unittest.TestCase):
    def reasons(self, names=("www.example.com",), changes=None, **issue):
        listed = logic.normalize([entry(**(changes or {}))])[0]
        return logic.due(listed, CA.issue(list(names), **issue)[0])

    def test_missing(self):
        self.assertEqual(logic.due(logic.normalize([entry()])[0], ""), ["there is no certificate yet"])

    def test_fresh_certificate_is_not_due(self):
        self.assertEqual(self.reasons(), [])
        self.assertEqual(self.reasons(age=59), [])

    def test_last_third_of_the_lifetime_is_due(self):
        self.assertEqual(self.reasons(age=61), ["29 days are left"])
        self.assertEqual(self.reasons(days=45, age=29), [])
        self.assertEqual(self.reasons(days=45, age=31), ["14 days are left"])

    def test_changed_entry_is_due(self):
        self.assertEqual(self.reasons(names=["www.example.com", "old.example.com"]), ["the names changed"])
        self.assertEqual(self.reasons(kind="rsa"), ["the key type changed"])

    def test_own_threshold(self):
        self.assertEqual(self.reasons(changes={"renew_before_days": 50}, age=39), [])
        self.assertEqual(self.reasons(changes={"renew_before_days": 50}, age=41), ["49 days are left"])

    def test_threshold_longer_than_the_lifetime_never_loops(self):
        with self.assertRaisesRegex(ValueError, "not shorter than"):
            self.reasons(changes={"renew_before_days": 91})


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.entry = logic.normalize([entry()])[0]
        self.certificate, self.chain, self.key = CA.issue(["www.example.com"])

    def problems(self, certificate=None, chain=None, key=None, changes=None):
        result = logic.bundle(
            {**self.entry, **(changes or {})},
            self.certificate if certificate is None else certificate,
            self.chain if chain is None else chain,
            self.key if key is None else key,
        )
        return "; ".join(result["problems"])

    def test_contents(self):
        result = logic.bundle(self.entry, self.certificate, self.chain, self.key)
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["contents"]["certificate"], self.certificate)
        self.assertEqual(result["contents"]["fullchain"], self.certificate + self.chain)
        self.assertEqual(result["contents"]["combined"], self.certificate + self.chain + self.key)
        again = logic.bundle(self.entry, self.certificate + self.chain, "", self.key)
        self.assertEqual(again["contents"], result["contents"])

    def test_wrong_key(self):
        self.assertIn("does not match", self.problems(key=key_pem(new_key())))

    def test_unreadable_input_never_shows_the_key(self):
        text = self.problems(key=self.key.replace("END PRIVATE", "END BROKEN"))
        self.assertIn("not an unencrypted PEM key", text)
        self.assertNotIn(self.key.splitlines()[1], text)
        self.assertIn("no certificate", self.problems(certificate="nothing"))

    def test_names(self):
        self.assertIn("does not cover: api.example.com", self.problems(changes={"names": ["api.example.com"]}))
        wildcard, chain, key = CA.issue(["*.example.com"])
        self.assertEqual(self.problems(wildcard, chain, key), "")
        self.assertIn("does not cover", self.problems(wildcard, chain, key, {"names": ["a.b.example.com"]}))

    def test_dates(self):
        self.assertIn("in less than 1 days", self.problems(*CA.issue(["www.example.com"], age=90)))
        self.assertIn("not valid yet", self.problems(*CA.issue(["www.example.com"], age=-5)))

    def test_chain_from_another_authority(self):
        self.assertIn("chain is not in order", self.problems(chain=Authority().issue(["x.example.com"])[1]))

    def test_missing_content(self):
        with self.assertRaisesRegex(ValueError, "no chain for /a"):
            logic.install_files([{"content": "chain", "path": "/a"}], {"chain": ""})


class ReportTest(unittest.TestCase):
    def report(self, installed, served=None, check=True, min_days=14):
        listed = logic.normalize([entry(targets=[target(tls_check={"port": 443} if check else None)])])
        return logic.expiry_report(logic.for_host(listed, "web01", []), [installed], [served or {"skipped": True}], min_days)

    def test_good(self):
        probe = {"certificates": [CA.issue(["www.example.com"])[0]]}
        rows = self.report(probe, probe)
        self.assertEqual([row["problem"] for row in rows], [None, None])
        self.assertEqual([row["where"] for row in rows], ["/etc/ssl/www.pem", "127.0.0.1:443"])
        self.assertEqual(rows[0]["days_left"], 90)

    def test_problems(self):
        old = {"certificates": [CA.issue(["www.example.com"], age=80)[0]]}
        new = {"certificates": [CA.issue(["www.example.com"])[0]]}
        self.assertEqual(self.report(old, check=False)[0]["problem"], "less than 14 days left")
        self.assertEqual(self.report({"certificates": []}, check=False)[0]["problem"], "no certificate found")
        self.assertEqual(self.report(new, {"msg": "no TLS answer"})[1]["problem"], "no TLS answer")
        other = {"certificates": [CA.issue(["www.example.com"])[0]]}
        self.assertIn("does not serve", self.report(new, other)[1]["problem"])


if __name__ == "__main__":
    unittest.main()
