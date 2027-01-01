# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""The certificate list, the due decision, validation and the expiry report."""

import copy
import pathlib
import re
import sys
import textwrap
import unittest
from datetime import datetime, timedelta, timezone

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "plugins" / "plugin_utils")]

import certificates as logic  # noqa: E402
from certs import Authority, key_pem, new_key, self_signed  # noqa: E402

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

    def test_documents_name_real_playbooks_and_valid_lists(self):
        playbooks = {path.stem for path in (ROOT / "playbooks").glob("*.yml")}
        checked = 0
        for path in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *(ROOT / "examples/systemd").iterdir()]:
            text = path.read_text()
            for name in re.findall(r"(?:ansible-playbook|import_playbook:)[^\n`|]*? ?grumpylab\.cert_get_put\.(\w+)", text):
                self.assertIn(name, playbooks, path)
            for indent, block in re.findall(r"^( *)```yaml\n(.*?)^ *```", text, re.S | re.M):
                data = yaml.safe_load(textwrap.dedent(block))
                if isinstance(data, dict) and "cert_get_put_certificates" in data:
                    logic.renewal_windows(logic.normalize(data["cert_get_put_certificates"]), 21, 14)
                    checked += 1
        self.assertGreaterEqual(checked, 4)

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


class SynologyTargetTest(unittest.TestCase):
    """The method "synology" has keys of its own. What the other steps read of a target has the same form as for "file"."""

    @staticmethod
    def nas(**changes):
        return {"hosts": ["nas01"], "method": "synology", **changes}

    def problems(self, **changes):
        with self.assertRaises(logic.CertificateListError) as caught:
            logic.normalize([entry(targets=[self.nas(**changes)])])
        return "\n".join(caught.exception.problems)

    def test_defaults(self):
        item = logic.normalize([entry(targets=[self.nas(tls_check={"port": 5001})])])[0]["targets"][0]
        self.assertEqual((item["description"], item["default"], item["services"]), ("www", False, []))
        self.assertEqual(item["tls_check"], {"port": 5001, "address": "127.0.0.1", "server_name": "www.example.com"})
        folder = "/var/lib/cert_get_put/synology/www"
        self.assertEqual(item["directories"], [{"path": folder, "owner": "root", "group": "root", "mode": "0700"}])
        self.assertEqual([(file["content"], file["path"], file["mode"]) for file in item["files"]],
                         [("certificate", f"{folder}/cert.pem", "0644"), ("chain", f"{folder}/chain.pem", "0644"), ("key", f"{folder}/privkey.pem", "0600")])
        self.assertEqual(logic.certificate_path(item), f"{folder}/cert.pem")

    def test_the_id_is_in_the_folder_and_the_description(self):
        item = logic.normalize([entry(targets=[self.nas(id="web")])])[0]["targets"][0]
        self.assertEqual((item["description"], item["directories"][0]["path"]), ("www-web", "/var/lib/cert_get_put/synology/www-web"))
        self.assertEqual(logic.normalize([entry(targets=[self.nas(id="web", description="My NAS (web)")])])[0]["targets"][0]["description"], "My NAS (web)")

    def test_the_keys_of_one_method_are_unknown_to_the_other(self):
        for key, value in (("files", []), ("directories", []), ("services", [])):
            self.assertIn(f"unknown key '{key}'", self.problems(**{key: value}))
        for key, value in (("description", "x"), ("default", True)):
            with self.assertRaisesRegex(logic.CertificateListError, f"unknown key '{key}'"):
                logic.normalize([entry(targets=[target(**{key: value})])])

    def test_values(self):
        for description in ("", " x", 'a"b', "a\nb", "x" * 64, 5):
            self.assertIn("'description'", self.problems(description=description))
        self.assertIn("'default' must be true or false", self.problems(default="yes"))

    def test_two_certificates_cannot_share_a_description(self):
        """DSM knows them by it alone, so one would replace the other at every run."""
        listed = logic.normalize([entry(targets=[self.nas(description="web")]), entry(name="other", targets=[self.nas(description="web")])])
        with self.assertRaisesRegex(logic.CertificateListError, "the description 'web' on 'nas01' is already used by www"):
            logic.for_host(listed, "nas01", [])


class WindowTest(unittest.TestCase):
    """The renewal window and the alert threshold as settings."""

    FILES = {"type": "files", "certificate": "/c", "private_key": "/k"}

    def windows(self, *entries, window=21, alert=14):
        listed = logic.renewal_windows(logic.normalize(list(entries)), window, alert)
        return {item["name"]: item["renew_before_days"] for item in listed}

    def problems(self, *entries, **settings):
        with self.assertRaises(logic.CertificateListError) as caught:
            self.windows(*entries, **settings)
        self.assertIn("The renewal settings are not valid", str(caught.exception))
        return "\n".join(caught.exception.problems)

    def test_own_window_overrides_the_common_one(self):
        self.assertEqual(
            self.windows(entry(), entry(name="own", renew_before_days=40), entry(name="files", source=self.FILES)),
            {"www": 21, "own": 40, "files": None},
        )

    def test_threshold_must_be_lower_than_every_window(self):
        self.assertEqual(self.windows(entry(), window=15), {"www": 15})
        self.assertIn("www: the alert threshold cert_get_put_check_days (14) must be lower than "
                      "cert_get_put_renew_before_days (14)", self.problems(entry(), window=14))
        text = self.problems(entry(), entry(name="a", renew_before_days=14), entry(name="b", renew_before_days=3))
        self.assertIn("a: the alert threshold cert_get_put_check_days (14) must be lower than its renew_before_days (14)", text)
        self.assertIn("b: ", text)
        self.assertNotIn("www: ", text)

    def test_only_effective_windows_count(self):
        self.assertEqual(self.windows(entry(renew_before_days=30), window=10), {"www": 30})
        self.assertEqual(self.windows(entry(source=self.FILES), window=10), {"www": None})
        self.assertEqual(self.windows(window=10), {})

    def test_values(self):
        self.assertEqual(self.windows(entry(), window="30", alert="0"), {"www": 30})
        for wrong in ("soon", "", None, True, 2.5, -1, 0):
            self.assertIn("cert_get_put_renew_before_days must be a whole number", self.problems(entry(), window=wrong))
        self.assertIn("cert_get_put_check_days must be a whole number", self.problems(entry(), alert=-1))


class DueTest(unittest.TestCase):
    """What is requested. The default window is 21 days."""

    def setUp(self):
        self.entry = logic.renewal_windows(logic.normalize([entry()]), 21, 14)[0]

    def decide(self, names=("www.example.com",), window=21, force=False, **issue):
        return logic.decide({**self.entry, "renew_before_days": window}, CA.issue(list(names), **issue)[0], force)

    def reasons(self, **arguments):
        result = self.decide(**arguments)
        self.assertEqual(result["problem"], "")
        return result["reasons"]

    def test_missing(self):
        self.assertEqual(logic.decide(self.entry, ""), {"reasons": ["there is no certificate yet"], "problem": ""})

    def test_window(self):
        self.assertEqual(self.reasons(), [])
        self.assertEqual(self.reasons(age=68), [])
        self.assertEqual(self.reasons(age=70), ["20 days are left"])
        self.assertEqual(self.reasons(age=39, window=50), [])
        self.assertEqual(self.reasons(age=41, window=50), ["49 days are left"])

    def test_window_does_not_depend_on_the_lifetime(self):
        for days in (200, 100, 64, 47, 45):
            self.assertEqual(self.reasons(days=days, age=days - 22), [])
            self.assertEqual(self.reasons(days=days, age=days - 20), ["20 days are left"])

    def test_window_boundary(self):
        pem = CA.issue(["www.example.com"])[0]
        end = datetime.strptime(logic.describe(pem)["not_after"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        edge = end - timedelta(days=21)
        self.assertEqual(logic.due(self.entry, pem, edge - timedelta(seconds=1)), [])
        self.assertEqual(logic.due(self.entry, pem, edge), ["21 days are left"])

    def test_changed_entry_is_due(self):
        self.assertEqual(self.reasons(names=["www.example.com", "old.example.com"]), ["the names changed"])
        self.assertEqual(self.reasons(kind="rsa"), ["the key type changed"])

    def test_forced(self):
        self.assertEqual(self.reasons(force=True), ["it was forced"])

    def test_window_as_long_as_the_lifetime_is_never_requested(self):
        for window, age in ((90, 0), (90, 89), (365, 0)):
            result = self.decide(window=window, age=age)
            self.assertEqual(result["reasons"], [])
            self.assertIn(f"window ({window} days) must be more than a day shorter than the certificate's lifetime (90.0 days)", result["problem"])
        self.assertEqual(self.decide(window=88)["problem"], "")

    def test_window_that_renews_every_day_is_refused(self):
        """A 90-day certificate from a CA that dates it back by an hour and ends it a second early."""
        now = datetime.now(timezone.utc)
        pem = CA.issue(["www.example.com"], age=1 / 24, days=90 - 0.002)[0]
        self.assertTrue(logic.decide({**self.entry, "renew_before_days": 89}, pem, now=now)["problem"])
        settled = logic.decide({**self.entry, "renew_before_days": 88}, pem, now=now + timedelta(days=1))
        self.assertEqual(settled, {"reasons": [], "problem": ""})

    def test_forcing_gets_past_a_short_old_certificate(self):
        self.assertIn("cert_get_put_force", self.decide(days=6)["problem"])
        self.assertEqual(self.decide(days=6, force=True)["problem"], "")


class AssessTest(unittest.TestCase):
    """What a request means for the run. The default threshold is 14 days."""

    def setUp(self):
        self.entry = logic.renewal_windows(logic.normalize([entry()]), 21, 14)[0]

    def assess(self, pem=None, succeeded=False, names=("www.example.com",), alert=14, force=False, now=None, **issue):
        pem = CA.issue(list(names), **issue)[0] if pem is None else pem
        result = logic.assess(self.entry, pem, alert, succeeded, force, now)
        self.assertFalse(result["failure"] and result["warning"])
        return result

    def test_success(self):
        self.assertEqual(self.assess(succeeded=True), {"failure": "", "warning": ""})

    def test_failure_above_the_threshold_is_a_warning(self):
        self.assertIn("19 days are left", self.assess(age=71)["warning"])
        self.assertIn("next run tries again", self.assess(age=75)["warning"])

    def test_failure_at_or_below_the_threshold(self):
        self.assertIn("alert threshold is 14 days", self.assess(age=77)["failure"])
        self.assertIn("alert threshold", self.assess(age=95)["failure"])
        self.assertTrue(self.assess(age=77, alert=7)["warning"])

    def test_threshold_boundary(self):
        pem = CA.issue(["www.example.com"])[0]
        end = datetime.strptime(logic.describe(pem)["not_after"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        edge = end - timedelta(days=14)
        self.assertTrue(self.assess(pem, now=edge - timedelta(seconds=1))["warning"])
        self.assertTrue(self.assess(pem, now=edge)["failure"])

    def test_daily_retries_before_the_alert_equal_window_minus_threshold(self):
        pem = CA.issue(["www.example.com"])[0]
        start = datetime.now(timezone.utc) + timedelta(hours=7)
        outcomes = []
        for day in range(95):
            now = start + timedelta(days=day)
            if logic.due(self.entry, pem, now):
                outcomes.append(bool(self.assess(pem, now=now)["failure"]))
        self.assertEqual(outcomes.index(True), 21 - 14)

    def test_no_usable_certificate(self):
        self.assertIn("there is no certificate", self.assess("")["failure"])
        self.assertIn("not what the list asks for", self.assess(names=["old.example.com"])["failure"])
        self.assertIn("not what the list asks for", self.assess(kind="rsa")["failure"])

    def test_old_certificate_with_a_name_too_many_is_usable(self):
        self.assertTrue(self.assess(names=["www.example.com", "old.example.com"])["warning"])

    def test_failed_forced_request_is_a_failure(self):
        self.assertIn("it was forced", self.assess(force=True)["failure"])

    def test_successful_request_that_cannot_settle(self):
        self.assertIn("more than a day shorter", self.assess(succeeded=True, days=20)["failure"])
        self.assertIn("still due after certbot ran: the names changed", self.assess(succeeded=True, names=["x.example.com"])["failure"])


class DowngradeTest(unittest.TestCase):
    """An old copy of the store must not replace a better certificate."""

    def check(self, new, installed, alert=14):
        listed = logic.normalize([entry()])[0]
        return logic.downgrade(listed, CA.issue(["www.example.com"], age=90 - new)[0], installed, alert)

    def test_decision(self):
        healthy = CA.issue(["www.example.com"], age=10)[0]
        self.assertIn("older certificate, with 10 days left, than the installed one, with 80", self.check(10, healthy))
        self.assertEqual(self.check(20, healthy), "")
        self.assertIn("older", self.check(20, healthy, alert=21))
        self.assertEqual(self.check(10, CA.issue(["www.example.com"], age=85)[0]), "")
        self.assertEqual(self.check(10, ""), "")

    def test_installed_certificate_that_does_not_fit_is_replaced(self):
        self.assertEqual(self.check(10, CA.issue(["old.example.com"])[0]), "")
        self.assertEqual(self.check(10, CA.issue(["www.example.com"], kind="rsa")[0]), "")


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
    def report(self, installed, served=None, check=True, alert_days=14):
        listed = logic.normalize([entry(targets=[target(tls_check={"port": 443} if check else None)])])
        return logic.expiry_report(logic.for_host(listed, "web01", []), [installed], [served or {"skipped": True}], alert_days)

    def test_good(self):
        probe = {"certificates": [CA.issue(["www.example.com"])[0]]}
        rows = self.report(probe, probe)
        self.assertEqual([row["problem"] for row in rows], [None, None])
        self.assertEqual([row["where"] for row in rows], ["/etc/ssl/www.pem", "127.0.0.1:443"])
        self.assertEqual(rows[0]["days_left"], 90)

    def test_problems(self):
        old = {"certificates": [CA.issue(["www.example.com"], age=80)[0]]}
        new = {"certificates": [CA.issue(["www.example.com"])[0]]}
        self.assertEqual(self.report(old, check=False)[0]["problem"], "no more than 14 days left")
        self.assertEqual(self.report({"certificates": []}, check=False)[0]["problem"], "no certificate found")
        self.assertEqual(self.report(new, {"msg": "no TLS answer"})[1]["problem"], "no TLS answer")
        other = {"certificates": [CA.issue(["www.example.com"])[0]]}
        self.assertIn("does not serve", self.report(new, other)[1]["problem"])

    def test_a_certificate_for_another_name(self):
        right = {"certificates": [CA.issue(["www.example.com"])[0]]}
        wrong = {"certificates": [self_signed("other.example.com", days=30)[0]]}
        missing = "the certificate does not cover: www.example.com"
        other = "the service does not serve the installed certificate"
        # On disk and as served, each on its own.
        self.assertEqual([row["problem"] for row in self.report(wrong, wrong)], [missing, missing])
        # The right one is installed, so put would change nothing: the report also says that the service has another.
        self.assertEqual([row["problem"] for row in self.report(right, wrong)], [None, f"{missing}; {other}"])
        old = {"certificates": [CA.issue(["www.example.com"], age=80)[0]]}
        self.assertEqual(self.report(right, old)[1]["problem"], f"no more than 14 days left; {other}")
        self.assertEqual(self.report(wrong, right)[0]["problem"], missing)
        self.assertEqual(self.report(wrong)[0]["days_left"], 30)
        # Both faults are named.
        self.assertEqual(self.report(wrong, check=False, alert_days=31)[0]["problem"], f"{missing}; no more than 31 days left")
        wildcard = {"certificates": [CA.issue(["*.example.com"])[0]]}
        self.assertIsNone(self.report(wildcard, check=False)[0]["problem"])

    def test_a_certificate_with_only_a_common_name(self):
        # Clients look at the subject alternative names only, so the right common name doesn't help.
        probe = {"certificates": [self_signed("www.example.com", days=90, alternative_names=False)[0]]}
        self.assertEqual(self.report(probe, check=False)[0]["problem"], "the certificate does not cover: www.example.com")


if __name__ == "__main__":
    unittest.main()
