# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Put, check and rollback on a Synology NAS: import, renewal, failures and the way back."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from synology import ARCHIVE, OURS, WEB, SynologyCase  # noqa: E402
from certs import self_signed  # noqa: E402


class SynologyTest(SynologyCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "synology"
    target = "cert-get-put-test-synology"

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

    def test_16_the_factory_certificate_was_never_touched(self):
        self.assertEqual(self.inside("cat", f"{ARCHIVE}/factory/cert.pem").stdout, self.factory)
        self.assertEqual(self.info()["factory"]["desc"], "")


if __name__ == "__main__":
    unittest.main()
