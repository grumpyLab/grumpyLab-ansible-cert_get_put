# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""A Synology NAS that is new or has other certificates: what was imported by hand, and which one is the default."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from synology import ARCHIVE, OURS, SynologyCase  # noqa: E402
from certs import self_signed  # noqa: E402


class SynologyDefaultTest(SynologyCase):
    """The tests run in order; each one starts from the state the previous one left."""

    name = "synology-default"
    target = "cert-get-put-test-synology-default"

    def test_01_one_that_was_imported_by_hand_comes_back_after_a_failure(self):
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

    def test_02_one_whose_files_cannot_be_kept_is_not_replaced(self):
        self.fresh(("by-hand", "nas"))
        self.inside("rm", f"{ARCHIVE}/by-hand/privkey.pem")
        before = self.imports()
        self.fails("its files cannot be read to keep them")
        self.assertEqual(self.imports(), before)

    def test_03_a_new_nas_takes_it_as_the_default(self):
        self.fresh()
        certificate = self.supply()
        self.put(**self.entry(default=True))
        number = self.number()
        self.assertEqual((self.default(), self.served()), (number, certificate))
        self.assertEqual(self.inside("ls", "-A", OURS).stdout.split(), ["cert.pem", "chain.pem", "privkey.pem"])  # no note is left
        before = self.imports()
        self.assertEqual(self.put(**self.entry(default=True)).changed[self.target], 0)
        self.assertEqual(self.imports(), before)

    def test_04_a_later_choice_of_the_owner_stays(self):
        info = self.info()
        self.write(f"{ARCHIVE}/DEFAULT", "factory")
        self.save({**info, "factory": {"desc": "", "services": []}})
        self.supply()
        self.put(**self.entry(default=True))
        self.assertEqual(self.default(), "factory")

    def test_05_a_new_nas_returns_to_its_own_certificate_after_a_failure(self):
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

    def test_06_a_killed_first_import_still_knows_the_default_before(self):
        self.fresh()
        self.supply()
        self.behave("die")
        self.put(ok=False, **self.entry(default=True))
        self.write(f"{OURS}/default-before", "factory")  # as after a kill of the whole run, which nobody cleaned up after
        self.behave("stuck")
        self.fails("The default certificate is again 'cn-factory'", **self.entry(default=True))
        self.assertEqual((self.default(), self.served()), ("factory", self.factory))

    def test_07_a_default_that_dsm_does_not_give_back_is_a_persons_work(self):
        self.fresh()
        self.supply()
        self.behave("stuck", "keep-default")
        self.fails("CHOOSE THE DEFAULT CERTIFICATE BY HAND", **self.entry(default=True))

    def test_08_with_more_certificates_the_default_is_left_alone(self):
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

    def test_09_the_owners_choice_after_a_failed_first_import_survives_the_next_failure(self):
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

    def test_10_a_certificate_in_the_place_of_the_nass_own_stays_the_default(self):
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

    def test_11_the_factory_certificate_was_never_touched(self):
        self.assertEqual(self.inside("cat", f"{ARCHIVE}/factory/cert.pem").stdout, self.factory)
        self.assertEqual(self.info()["factory"]["desc"], "")


if __name__ == "__main__":
    unittest.main()
