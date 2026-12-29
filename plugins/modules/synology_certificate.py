#!/usr/bin/python
# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: synology_certificate
short_description: Import a certificate into the list of a Synology NAS
description:
  - Imports C(cert.pem), C(chain.pem) and C(privkey.pem) of a directory with DSM's own program, as Control Panel does.
  - Replaces the one certificate that has the description, and keeps what is assigned to it. Adds one when there is none.
  - Changes nothing when DSM has this certificate already.
  - Synology documents none of the calls. An update of DSM may change them; then this module fails, and DSM keeps what it has.
options:
  state:
    description:
      - V(present) imports the files of O(directory).
      - V(kept) copies DSM's certificate with this description into O(directory), when nothing is there yet. Somebody imported it by hand,
        and it would otherwise be lost with the first import.
      - V(default_returned) makes the certificate the default again that was it before an import with O(default=true). When the default
        is neither that one nor ours, the owner of the NAS has chosen it since, and it stays.
      - V(accepted) forgets which one that was.
    type: str
    choices: [present, kept, default_returned, accepted]
    default: present
  description:
    description: The description that marks the certificate in DSM's list. No other certificate is touched.
    type: str
    required: true
  directory:
    description: Where the three files are, private to root.
    type: path
    required: true
  default:
    description:
      - Make it the default certificate, for a new NAS. This acts only when the certificate is added for the first time and the NAS
        has a single other one, its own. Later runs never take back what the owner of the NAS has chosen.
      - A certificate that is the default stays it, whatever this option says.
    type: bool
    default: false
  program:
    description: DSM's program for its own functions.
    type: path
    default: /usr/syno/bin/synowebapi
  archive:
    description: Where DSM keeps its certificates.
    type: path
    default: /usr/syno/etc/certificate/_archive
attributes:
  check_mode:
    description: Reports whether it would import, and imports nothing.
    support: full
author:
  - grumpyLab
"""

EXAMPLES = r"""
- name: Import the certificate
  grumpylab.cert_get_put.synology_certificate:
    description: www
    directory: /var/lib/cert_get_put/synology/www
  become: true
"""

RETURN = r"""
id:
  description: DSM's number of the certificate; empty when there is none yet.
  type: str
  returned: success
in_use:
  description: Whether a service of the NAS uses the certificate, or it is the default one.
  type: bool
  returned: success
returned_to:
  description: With O(state=default_returned), how DSM's list shows the certificate that is the default again.
  type: str
  returned: when there was one to return to
certificate:
  description: With O(state=default_returned), that certificate, without its key.
  type: str
  returned: when there was one to return to
"""

import json
import os
import re
import shutil
import tempfile

from ansible.module_utils.basic import AnsibleModule

PEM_CERTIFICATE = re.compile(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.DOTALL)
# DSM's parameter for each file.
FILES = (("key_tmp", "privkey.pem"), ("cert_tmp", "cert.pem"), ("inter_cert_tmp", "chain.pem"))
# The number of the certificate that was the default before ours, from before the first import until ours is accepted. In a
# file, so that a run that is killed leaves it to the next one.
NOTE = "default-before"
COPIES = ".import-"


class DsmError(Exception):
    """A problem to report. The text never includes what DSM printed, nor the content of a file."""


def leaf(path):
    """The first certificate of a PEM file without its line breaks, or None. Two files with the same one may be laid out differently."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            found = PEM_CERTIFICATE.search(handle.read())
    except FileNotFoundError:
        return None
    return "".join(found[1].split()) if found else None


def parse(output):
    """DSM's answer: one JSON object, after lines of its own that say what it does."""
    start = re.search(r"^\{", output, re.MULTILINE)
    if not start:
        raise ValueError("no answer")
    answer, end = json.JSONDecoder().raw_decode(output[start.start():])
    return answer


def ask(module, api, method, **values):
    """Call one of DSM's functions. Values are given as JSON, and files by their path, so no key is in the command."""
    program = module.params["program"]
    if not os.path.exists(program):
        raise DsmError(f"{program} is not there; is this a Synology NAS?")
    command = [program, "--exec-fastwebapi", f"api={api}", f"method={method}", "version=1"]
    code, output, errors = module.run_command(command + [f"{name}={json.dumps(value)}" for name, value in values.items()])
    try:
        answer = parse(output)
    except ValueError:
        raise DsmError(f"DSM's answer to {api} {method} cannot be read (exit code {code})") from None
    if answer.get("success") is not True:
        error = answer.get("error")
        number = error.get("code") if isinstance(error, dict) else error
        raise DsmError(f"DSM refused {api} {method}" + (f" (error {number})" if isinstance(number, int) else ""))
    data = answer.get("data")
    return data if isinstance(data, dict) else {}


def read_list(module):
    """DSM's certificates."""
    entries = ask(module, "SYNO.Core.Certificate.CRT", "list").get("certificates")
    if not isinstance(entries, list) or not all(isinstance(item, dict) and re.fullmatch(r"[A-Za-z0-9_-]+", str(item.get("id", ""))) for item in entries):
        raise DsmError("DSM's list of certificates has an unknown form")
    return entries


def find(entries, description):
    """The entry with this description, or None."""
    found = [item for item in entries if item.get("desc") == description]
    if len(found) > 1:
        raise DsmError(f"DSM has {len(found)} certificates with the description '{description}'; give all but one another description")
    return found[0] if found else None


def shown(entry):
    """How a person finds an entry in Control Panel."""
    subject = entry.get("subject")
    name = subject.get("common_name") if isinstance(subject, dict) else None
    words = [f"'{text}'" for text in (entry.get("desc"), name) if isinstance(text, str) and text]
    return " for ".join(words) or f"number {entry['id']}"


def write(path, text):
    """A file for root alone, whole or not at all."""
    handle, temporary = tempfile.mkstemp(prefix=COPIES, dir=os.path.dirname(path))
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except FileNotFoundError:
        return ""


def clear(directory):
    """Copies that a killed run has left: one of them is a key."""
    for name in os.listdir(directory) if os.path.isdir(directory) else ():
        if name.startswith(COPIES):
            path = os.path.join(directory, name)
            shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)


def import_files(module, entry, description, directory, default):
    """Hand DSM copies, because it may take the files away."""
    copies = tempfile.mkdtemp(prefix=COPIES, dir=directory)
    try:
        values = {}
        for parameter, name in FILES:
            if name == "chain.pem" and leaf(os.path.join(directory, name)) is None:
                continue  # one that was imported by hand may have none
            values[parameter] = os.path.join(copies, name)
            shutil.copyfile(os.path.join(directory, name), values[parameter])
        if entry:
            values["id"] = entry["id"]
        if default:
            values["as_default"] = "true"
        ask(module, "SYNO.Core.Certificate", "import", desc=description, **values)
    finally:
        shutil.rmtree(copies, ignore_errors=True)


def make_default(module, entry):
    """Without another import. The entry's own description goes along: DSM would take a missing or empty one as the new one."""
    ask(module, "SYNO.Core.Certificate.CRT", "set", id=entry["id"], desc=entry.get("desc") or "", as_default=True)
    now = [item for item in read_list(module) if item["id"] == entry["id"]]
    if not now or not now[0].get("is_default"):
        raise DsmError(f"DSM did not make the certificate {shown(entry)} the default one")


class Certificate:
    """Our certificate on this NAS."""

    def __init__(self, module):
        self.module = module
        self.description, self.directory, self.default = (module.params[name] for name in ("description", "directory", "default"))
        self.note = os.path.join(self.directory, NOTE)

    def archived(self, entry, name="cert.pem"):
        return os.path.join(self.module.params["archive"], entry["id"], name)

    def report(self, changed, entry):
        in_use = bool(entry and (entry.get("services") or entry.get("is_default")))
        return {"changed": changed, "id": entry["id"] if entry else "", "in_use": in_use}

    def present(self):
        wanted = leaf(os.path.join(self.directory, "cert.pem"))
        if not self.module.check_mode and not (wanted and os.path.isfile(os.path.join(self.directory, "privkey.pem"))):
            raise DsmError(f"there is no complete certificate in {self.directory}")
        entries = read_list(self.module)
        entry = find(entries, self.description)
        others = [item for item in entries if item is not entry]
        # With a note the first import never came to its end, so this is still the first one, unless the owner has put another
        # certificate in the place of the NAS's own meanwhile.
        before = read(self.note).strip()
        first = [item["id"] for item in others] == [before] if before else entry is None and len(others) == 1
        take = self.default and first and not (entry and entry.get("is_default"))
        same = bool(entry and wanted and leaf(self.archived(entry)) == wanted)
        if (same and not take) or self.module.check_mode:
            return self.report(not same or take, entry)
        if take and not before:
            write(self.note, others[0]["id"])
        # A certificate that is the default would lose that without the word: published scripts send it again each time.
        import_files(self.module, entry, self.description, self.directory, take or bool(entry and entry.get("is_default")))
        entry = find(read_list(self.module), self.description)
        if entry is None or leaf(self.archived(entry)) != wanted:
            raise DsmError("DSM accepted the import, but does not have the new certificate")
        return self.report(True, entry)

    def kept(self):
        if self.module.check_mode or os.path.exists(os.path.join(self.directory, "cert.pem")) or os.path.exists(self.note):
            return {"changed": False}
        entry = find(read_list(self.module), self.description)
        if entry is None:
            return {"changed": False}
        texts = {name: read(self.archived(entry, name)) for parameter, name in FILES}
        if not texts["privkey.pem"] or leaf(self.archived(entry)) is None:
            raise DsmError(f"DSM has a certificate with the description '{self.description}' already, and its files cannot be read to keep them. "
                           "Give it another description in Control Panel")
        for name in ("chain.pem", "privkey.pem", "cert.pem"):  # the certificate last: with it the copy counts as there
            write(os.path.join(self.directory, name), texts[name])
        return {"changed": True}

    def default_returned(self):
        before = read(self.note).strip()
        if not before:
            return {"changed": False}
        entries = read_list(self.module)
        ours = find(entries, self.description)
        now = [item["id"] for item in entries if item.get("is_default")]
        if now and now[0] not in (before, ours and ours["id"]):
            return {"changed": False}  # the owner has chosen another one since
        [entry] = [item for item in entries if item["id"] == before] or [None]
        if entry is None:
            raise DsmError(f"the certificate that was the default before (number {before}) is no longer in DSM's list")
        if not entry.get("is_default"):
            make_default(self.module, entry)
        return {"changed": True, "returned_to": shown(entry), "certificate": read(self.archived(entry))}

    def accepted(self):
        if not os.path.exists(self.note):
            return {"changed": False}
        os.unlink(self.note)
        return {"changed": True}


def main():
    module = AnsibleModule(
        argument_spec={
            "state": {"type": "str", "choices": ["present", "kept", "default_returned", "accepted"], "default": "present"},
            "description": {"type": "str", "required": True},
            "directory": {"type": "path", "required": True},
            "default": {"type": "bool", "default": False},
            "program": {"type": "path", "default": "/usr/syno/bin/synowebapi"},
            "archive": {"type": "path", "default": "/usr/syno/etc/certificate/_archive"},
        },
        supports_check_mode=True,
    )
    os.umask(0o077)
    try:
        if not module.check_mode:
            clear(module.params["directory"])
        result = getattr(Certificate(module), module.params["state"])()
    except DsmError as error:
        module.fail_json(msg=str(error))
    except OSError as error:
        module.fail_json(msg=f"{error.strerror}: {error.filename}")
    module.exit_json(**result)


if __name__ == "__main__":
    main()
