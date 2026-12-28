# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""What the synology_certificate module asks of DSM's program, and what it makes of the answers."""

import ast
import json
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins" / "modules"))

import synology_certificate as module  # noqa: E402

LINE = "[Line 255] Exec WebAPI:  api=x, version=1, method=y, runner=\n"


def pem(text):
    return f"-----BEGIN CERTIFICATE-----\n{text}\n-----END CERTIFICATE-----\n"


class Dsm:
    """Stands in for Ansible's module object, and for the program behind it."""

    def __init__(self, program, *answers):
        self.params = {"program": program}
        self.answers, self.commands, self.copies = list(answers), [], {}

    def run_command(self, command):
        self.commands.append(command)
        for argument in command:
            name, separator, value = argument.partition("=")
            if name.endswith("_tmp"):
                self.copies[name] = pathlib.Path(json.loads(value)).read_text()
        answer = self.answers.pop(0)
        return 0, LINE + (answer if isinstance(answer, str) else json.dumps(answer, indent=1)), "a line on stderr"


def listed(*entries):
    return {"success": True, "data": {"certificates": list(entries)}}


class AnswerTest(unittest.TestCase):
    def ask(self, answer):
        return module.ask(Dsm(__file__, answer), "SYNO.X", "list")

    def test_the_answer_comes_after_other_lines(self):
        self.assertEqual(self.ask({"success": True, "data": {"a": 1}}), {"a": 1})
        self.assertEqual(self.ask('{"success": true}\n[Line 300] a line after it\n'), {})

    def test_a_refusal_names_the_number_only(self):
        for error, text in (({"code": 5510, "errors": "secret-looking"}, "DSM refused SYNO.X list (error 5510)"), ({}, "DSM refused SYNO.X list"),
                            ("secret-looking", "DSM refused SYNO.X list")):
            with self.assertRaises(module.DsmError) as caught:
                self.ask({"success": False, "error": error})
            self.assertEqual(str(caught.exception), text)

    def test_what_cannot_be_read_is_never_shown(self):
        for answer in ("", "secret-looking", '{"success": tr', "text {}"):
            with self.assertRaises(module.DsmError) as caught:
                self.ask(answer)
            self.assertEqual(str(caught.exception), "DSM's answer to SYNO.X list cannot be read (exit code 0)")

    def test_without_the_program(self):
        with self.assertRaisesRegex(module.DsmError, "is this a Synology NAS"):
            module.ask(Dsm("/nowhere/synowebapi"), "SYNO.X", "list")


class ListTest(unittest.TestCase):
    def find(self, *entries):
        return module.find(Dsm(__file__, listed(*entries)), "www")

    def test_only_the_exact_description_counts(self):
        ours = {"id": "aB3_-x", "desc": "www"}
        self.assertEqual(self.find({"id": "1", "desc": ""}, ours, {"id": "2", "desc": "www old"}, {"id": "3", "desc": "WWW"}), ours)
        self.assertIsNone(self.find({"id": "1", "desc": "www2"}, {"id": "2"}))

    def test_two_stop_it(self):
        with self.assertRaisesRegex(module.DsmError, "DSM has 2 certificates with the description 'www'"):
            self.find({"id": "1", "desc": "www"}, {"id": "2", "desc": "www"})

    def test_an_unknown_form_stops_it(self):
        for answer in ({"success": True}, {"success": True, "data": {"certificates": {}}}, listed({"id": "../x", "desc": "www"}), listed({"desc": "www"})):
            with self.assertRaisesRegex(module.DsmError, "unknown form"):
                module.find(Dsm(__file__, answer), "www")


class ImportTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = pathlib.Path(directory.name)
        for name in ("privkey", "cert", "chain"):
            (self.directory / f"{name}.pem").write_text(f"text of {name}")

    def run_import(self, entry=None, default=False, answer=None):
        dsm = Dsm(__file__, answer or {"success": True})
        try:
            module.import_files(dsm, entry, "my nas", str(self.directory), default)
        finally:
            self.assertEqual({path.name for path in self.directory.iterdir()}, {"privkey.pem", "cert.pem", "chain.pem"})  # no copy is left
        [command] = dsm.commands
        self.assertNotIn("text of", " ".join(command))
        self.assertEqual(dsm.copies, {"key_tmp": "text of privkey", "cert_tmp": "text of cert", "inter_cert_tmp": "text of chain"})
        return [part for part in command[1:] if "_tmp=" not in part]

    def test_a_new_one_and_a_known_one(self):
        common = ["--exec-fastwebapi", "api=SYNO.Core.Certificate", "method=import", "version=1", 'desc="my nas"']
        self.assertEqual(self.run_import(), common)
        self.assertEqual(self.run_import({"id": "aB3"}), [*common, 'id="aB3"'])
        self.assertEqual(self.run_import(default=True), [*common, 'as_default="true"'])

    def test_the_copies_go_also_after_a_refusal(self):
        with self.assertRaises(module.DsmError):
            self.run_import(answer={"success": False})


class CompareTest(unittest.TestCase):
    def test_the_layout_of_the_text_does_not_count(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second, other = (pathlib.Path(directory, name) for name in ("first", "second", "other"))
            first.write_text(pem("AAAA\nBBBB"))
            second.write_text("a note\r\n" + pem("AAAABB\r\nBB") + pem("CCCC"))
            other.write_text(pem("AAAACCCC"))
            self.assertEqual(module.leaf(first), module.leaf(second))
            self.assertNotEqual(module.leaf(first), module.leaf(other))
            self.assertIsNone(module.leaf(pathlib.Path(directory, "none")))
            other.write_text("no certificate")
            self.assertIsNone(module.leaf(other))


class TargetPythonTest(unittest.TestCase):
    def test_what_runs_on_a_target_keeps_to_the_oldest_python_that_ansible_takes_there(self):
        """The syntax only. ansible-core 2.22 takes Python 3.9 on a target, and a NAS may have nothing newer."""
        for path in sorted((ROOT / "plugins/modules").glob("*.py")):
            with self.subTest(path=path.name):
                ast.parse(path.read_text(), feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
