# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Put, check and rollback against a container that plays a Synology NAS (nas/synowebapi.py says how far)."""

import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import Case, podman  # noqa: E402
from certs import Authority, self_signed  # noqa: E402

NAME = "nas.example.com"
ARCHIVE = "/usr/syno/etc/certificate/_archive"
OURS = "/var/lib/cert_get_put/synology/nas"
WEB = {"display_name": "DSM Desktop Service", "service": "default", "subscriber": "system"}


class SynologyTest(Case):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "synology"
    target = "cert-get-put-test-synology"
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

    def test_01_check_mode_changes_nothing(self):
        self.supply()
        before = self.info()
        self.assertGreater(self.put("--check").changed[self.target], 0)
        self.assertEqual((self.info(), self.imports()), (before, 0))
        self.assertNotEqual(self.inside("test", "-e", OURS, check=False).returncode, 0)

    def test_02_a_first_import_that_is_refused_leaves_nothing(self):
        self.behave("refuse")
        before = self.info()
        self.fails("There was no certificate to return to")
        self.assertEqual(self.info(), before)
        self.assertEqual(self.inside("ls", "-A", OURS).stdout, "")
        self.assertEqual(self.served(), self.factory)
        self.behave()

    def test_03_first_import_waits_for_its_services(self):
        """The NAS goes on with its own certificate until a person assigns the new one, and the run says so."""
        certificate = (self.work / "cert.pem").read_text()
        self.fails("imported, but no service of the NAS uses it")
        self.assertEqual((self.stored(), self.served()), (certificate, self.factory))
        self.assertFalse(self.pending())
        self.assertEqual(set(self.info()), {"factory", self.number()})
        # Again, and not another import.
        before = self.imports()
        self.fails("no service of the NAS uses it")
        self.assertEqual(self.imports(), before)
        self.assign(self.number())
        self.assertEqual(self.put().changed[self.target], 0)
        self.put(playbook="check")
        self.assertEqual(self.served(), certificate)

    def test_04_the_files_are_private(self):
        listing = self.inside("stat", "-c", "%n %U:%G %a", OURS, f"{OURS}/privkey.pem").stdout
        self.assertEqual(listing, f"{OURS} root:root 700\n{OURS}/privkey.pem root:root 600\n")
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])

    def test_05_renewal_keeps_number_and_services(self):
        number, before = self.number(), self.imports()
        certificate = self.supply()
        self.assertGreater(self.put("--check").changed[self.target], 0)
        self.assertEqual(self.imports(), before)
        self.put()
        self.assertEqual((self.stored(), self.served(), self.number()), (certificate, certificate, number))
        self.assertEqual(self.info()[number]["services"], [WEB])
        self.assertEqual(self.imports(), before + 1)
        self.assertEqual(self.put().changed[self.target], 0)
        self.assertEqual(self.imports(), before + 1)
        self.put(playbook="check")

    def test_06_a_failed_renewal_returns_to_the_previous_certificate(self):
        before = self.served()
        for behavior, reason in (("refuse", "error 5510"), ("forget", "does not have the new certificate"), ("garbled", "cannot be read")):
            with self.subTest(behavior=behavior):
                self.supply()
                self.behave(behavior)
                output = self.put(ok=False).output
                self.assertIn(reason, output)
                self.assertNotIn("something else", output)  # what DSM printed is never shown
                self.assertEqual((self.stored(), self.served()), (before, before))
                self.assertEqual(self.inside("cat", f"{OURS}/cert.pem").stdout, before)
                self.assertFalse(self.pending())
        self.behave()
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])

    def test_07_a_port_that_keeps_the_old_certificate_returns_to_it(self):
        before = self.served()
        self.supply()
        self.behave("stuck")
        self.fails("The previous certificate is back")
        self.assertEqual((self.stored(), self.served()), (before, before))
        self.behave()

    def test_08_a_web_server_that_comes_back_late_is_waited_for(self):
        certificate = self.supply()
        self.behave(slow=4)
        self.put()
        self.assertEqual(self.served(), certificate)
        self.behave()

    def test_09_a_run_that_was_killed_is_finished_by_the_next(self):
        # Before the import: the files are there, and DSM knows nothing of them.
        certificate = self.supply()
        self.put(cert_get_put_files_only=True)
        self.assertTrue(self.pending())
        self.assertNotEqual(self.stored(), certificate)
        self.put()
        self.assertEqual((self.stored(), self.served(), self.pending()), (certificate, certificate, False))
        # After the import: DSM has it, and nobody accepted it yet.
        before = self.imports()
        self.inside("touch", "/var/lib/cert_get_put/installed/nas/pending")
        self.put()
        self.assertEqual((self.imports(), self.pending()), (before, False))

    def test_10_a_certificate_that_was_changed_in_dsm_comes_back(self):
        certificate = self.served()
        other, key = self_signed("other.example.net", days=30)
        type(self).secrets = self.secrets | {key.splitlines()[1]}
        for name, text in (("cert", other), ("fullchain", other), ("privkey", key)):
            self.write(f"{ARCHIVE}/{self.number()}/{name}.pem", text)
        self.inside("systemctl", "restart", "web")
        # The previous set is older than the accepted one, so a failure puts nothing back.
        self.behave("refuse")
        self.fails("Nothing was put back")
        self.assertEqual(self.inside("cat", f"{OURS}/cert.pem").stdout, certificate)
        self.behave()
        self.put()
        self.assertEqual((self.stored(), self.served()), (certificate, certificate))

    def test_11_two_with_our_description_stop_it(self):
        info, before = self.info(), self.imports()
        self.save({**info, "second": {"desc": "nas", "services": []}})
        self.fails("DSM has 2 certificates with the description 'nas'")
        self.assertEqual(self.imports(), before)
        self.save(info)

    def test_12_manual_rollback(self):
        before = self.served()
        certificate = self.supply()
        self.put()
        self.assertEqual(self.served(), certificate)
        # The files go back, and the import fails: the next rollback has to go on from there, though no file changes any more.
        self.behave("refuse")
        self.fails("error 5510", playbook="rollback", cert_get_put_only=["nas"])
        self.assertEqual((self.inside("cat", f"{OURS}/cert.pem").stdout, self.served()), (before, certificate))
        self.behave()
        self.put(playbook="rollback", cert_get_put_only=["nas"])
        self.assertEqual((self.stored(), self.served()), (before, before))
        self.put(playbook="check")

    def test_13_a_port_with_another_certificate_is_noticed_without_news(self):
        """Ours is assigned to another service only."""
        self.put()
        certificate, number = self.served(), self.number()
        self.assign("factory")
        info = self.info()
        info[number]["services"] = [{"display_name": "FTPS", "service": "ftpd", "subscriber": "smbftpd"}]
        self.save(info)
        self.fails("shows another certificate, for factory.example.net; is it assigned to this service?")
        self.fails("Nothing was put back")
        self.assertEqual(self.inside("cat", f"{OURS}/cert.pem").stdout, certificate)
        self.assign(number)
        self.put()

    def test_14_a_default_certificate_stays_the_default(self):
        number = self.number()
        self.write(f"{ARCHIVE}/DEFAULT", number)
        self.supply()
        self.put()
        self.assertEqual(self.default(), number)
        self.supply()
        self.behave("stuck")
        self.fails("The previous certificate is back")
        self.assertEqual(self.default(), number)
        self.behave()
        self.put()

    def test_15_a_killed_import_leaves_no_copy_of_the_key(self):
        self.supply()
        self.behave("die")
        self.put(ok=False)
        self.behave()
        self.write(f"{OURS}/.import-left/privkey.pem", "a key")
        self.write(f"{OURS}/.import-file", "a key")
        self.put()
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])

    def test_16_one_that_was_imported_by_hand_comes_back_after_a_failure(self):
        self.fresh(("by-hand", "nas"))
        self.assign("by-hand")
        before = self.served()
        certificate = self.supply()
        self.behave("stuck")
        self.fails("The previous certificate is back")
        self.assertEqual((self.stored(), self.served(), self.number()), (before, before, "by-hand"))
        self.behave()
        self.put()
        self.assertEqual(self.served(), certificate)
        self.put(playbook="rollback", cert_get_put_only=["nas"])
        self.assertEqual((self.stored(), self.served()), (before, before))

    def test_17_one_whose_files_cannot_be_kept_is_not_replaced(self):
        self.fresh(("by-hand", "nas"))
        self.inside("rm", f"{ARCHIVE}/by-hand/privkey.pem")
        before = self.imports()
        self.fails("its files cannot be read to keep them")
        self.assertEqual(self.imports(), before)

    def test_18_a_new_nas_takes_it_as_the_default(self):
        self.fresh()
        certificate = self.supply()
        self.put(**self.entry(default=True))
        number = self.number()
        self.assertEqual((self.default(), self.served()), (number, certificate))
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])  # no note is left
        before = self.imports()
        self.assertEqual(self.put(**self.entry(default=True)).changed[self.target], 0)
        self.assertEqual(self.imports(), before)

    def test_19_a_later_choice_of_the_owner_stays(self):
        info = self.info()
        self.write(f"{ARCHIVE}/DEFAULT", "factory")
        self.save({**info, "factory": {"desc": "", "services": []}})
        self.supply()
        self.put(**self.entry(default=True))
        self.assertEqual(self.default(), "factory")

    def test_20_a_new_nas_returns_to_its_own_certificate_after_a_failure(self):
        self.fresh()
        self.supply()
        self.behave("stuck")
        self.fails("The default certificate is again 'cn-factory'", **self.entry(default=True))
        self.assertEqual((self.default(), self.served(), self.info()["factory"]["desc"]), ("factory", self.factory, ""))
        # DSM still has the one that failed, but the first import never came to its end: the next run makes it the default.
        self.behave()
        certificate = self.supply()
        self.put(**self.entry(default=True))
        self.assertEqual((self.default(), self.served()), (self.number(), certificate))

    def test_21_a_killed_first_import_still_knows_the_default_before(self):
        self.fresh()
        self.supply()
        self.behave("die")
        self.put(ok=False, **self.entry(default=True))
        self.write(f"{OURS}/default-before", "factory")  # as after a kill of the whole run, which nobody cleaned up after
        self.behave("stuck")
        self.fails("The default certificate is again 'cn-factory'", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("factory", self.factory))

    def test_22_a_default_that_dsm_does_not_give_back_is_a_persons_work(self):
        self.fresh()
        self.supply()
        self.behave("stuck", "keep-default")
        self.fails("CHOOSE THE DEFAULT CERTIFICATE BY HAND", **self.entry(default=True))

    def test_23_with_more_certificates_the_default_is_left_alone(self):
        self.fresh(("other", "somebody's"))
        self.supply()
        self.fails("no service of the NAS uses it", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("factory", self.factory))

    def after_a_failed_first_import(self, keep_factory):
        """The note is left, and then the owner makes a certificate of their own the default."""
        self.fresh()
        self.supply()
        self.behave("stuck")
        self.fails("The default certificate is again 'cn-factory'", **self.entry(default=True))
        self.behave()
        self.assertEqual(self.inside("cat", f"{OURS}/default-before").stdout, "factory")
        certificate, key = self_signed("owner.example.net", days=300)
        type(self).secrets = self.secrets | {key.splitlines()[1]}
        for part, text in (("cert", certificate), ("fullchain", certificate), ("privkey", key)):
            self.write(f"{ARCHIVE}/owner/{part}.pem", text)
        self.save({**self.info(), "owner": {"desc": "mine", "services": []}})
        self.write(f"{ARCHIVE}/DEFAULT", "owner")
        self.assign("owner")
        if not keep_factory:
            info = self.info()
            del info["factory"]
            self.save(info)
            self.inside("mv", f"{ARCHIVE}/factory", "/run/factory")
        return certificate

    def test_24_the_owners_choice_after_a_failed_first_import_survives_the_next_failure(self):
        certificate = self.after_a_failed_first_import(keep_factory=True)
        for default in (True, False):  # also when the option has left the list meanwhile
            with self.subTest(default=default):
                self.supply()
                self.behave("refuse")
                self.fails("error 5510", **self.entry(default=default))
                self.assertEqual((self.default(), self.served()), ("owner", certificate))
        self.behave()
        self.fails("no service of the NAS uses it", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("owner", certificate))

    def test_25_a_certificate_in_the_place_of_the_nass_own_stays_the_default(self):
        certificate = self.after_a_failed_first_import(keep_factory=False)
        self.supply()
        self.behave("refuse")
        self.fails("error 5510", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("owner", certificate))
        self.behave()
        self.fails("no service of the NAS uses it", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("owner", certificate))
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])
        self.inside("mv", "/run/factory", f"{ARCHIVE}/factory")
        self.fresh()

    def test_26_the_factory_certificate_was_never_touched(self):
        self.assertEqual(self.inside("cat", f"{ARCHIVE}/factory/cert.pem").stdout, self.factory)
        self.assertEqual(self.info()["factory"]["desc"], "")

    def test_27_another_host_is_told_so(self):
        self.inside("mv", "/usr/syno/bin/synowebapi", "/usr/syno/bin/away")
        self.supply()
        self.fails("is this a Synology NAS?")
        self.inside("mv", "/usr/syno/bin/away", "/usr/syno/bin/synowebapi")


if __name__ == "__main__":
    unittest.main()
