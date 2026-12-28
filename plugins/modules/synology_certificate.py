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
  - Synology does not document the import. An update of DSM may change it; then this module fails, and DSM keeps what it has.
options:
  description:
    description: The description that marks the certificate in DSM's list. No other certificate is touched.
    type: str
    required: true
  directory:
    description: Where the three files are, private to root.
    type: path
    required: true
  default:
    description: Also make it the default certificate of the NAS.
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
    return answer.get("data") or {}


def find(module, description):
    """DSM's entry with this description, or None."""
    data = ask(module, "SYNO.Core.Certificate.CRT", "list")
    if not isinstance(data.get("certificates"), list):
        raise DsmError("DSM's list of certificates has an unknown form")
    found = [item for item in data["certificates"] if item.get("desc") == description]
    if len(found) > 1:
        raise DsmError(f"DSM has {len(found)} certificates with the description '{description}'; give all but one another description")
    if found and not re.fullmatch(r"[A-Za-z0-9_-]+", str(found[0].get("id", ""))):
        raise DsmError("DSM's list of certificates has an unknown form")
    return found[0] if found else None


def import_files(module, entry, description, directory, default):
    """Hand DSM copies, because it may take the files away."""
    copies = tempfile.mkdtemp(prefix=".import-", dir=directory)
    try:
        values = {}
        for parameter, name in FILES:
            values[parameter] = os.path.join(copies, name)
            shutil.copyfile(os.path.join(directory, name), values[parameter])
        if entry:
            values["id"] = entry["id"]
        if default:
            values["as_default"] = "true"
        ask(module, "SYNO.Core.Certificate", "import", desc=description, **values)
    finally:
        shutil.rmtree(copies, ignore_errors=True)


def main():
    module = AnsibleModule(
        argument_spec={
            "description": {"type": "str", "required": True},
            "directory": {"type": "path", "required": True},
            "default": {"type": "bool", "default": False},
            "program": {"type": "path", "default": "/usr/syno/bin/synowebapi"},
            "archive": {"type": "path", "default": "/usr/syno/etc/certificate/_archive"},
        },
        supports_check_mode=True,
    )
    os.umask(0o077)
    description, directory, default = (module.params[name] for name in ("description", "directory", "default"))

    def installed(entry):
        return leaf(os.path.join(module.params["archive"], entry["id"], "cert.pem")) if entry else None

    def report(changed, entry):
        in_use = bool(entry and (entry.get("services") or entry.get("is_default")))
        module.exit_json(changed=changed, id=entry["id"] if entry else "", in_use=in_use)

    try:
        wanted = leaf(os.path.join(directory, "cert.pem"))
        missing = [name for parameter, name in FILES if not os.path.isfile(os.path.join(directory, name))]
        if not module.check_mode and (missing or not wanted):
            raise DsmError(f"there is no complete certificate in {directory}")
        entry = find(module, description)
        if entry and wanted and installed(entry) == wanted and (entry.get("is_default") or not default):
            report(False, entry)
        if module.check_mode:
            report(True, entry)
        import_files(module, entry, description, directory, default)
        entry = find(module, description)
        if installed(entry) != wanted:
            raise DsmError("DSM accepted the import, but does not have the new certificate")
        report(True, entry)
    except DsmError as error:
        module.fail_json(msg=str(error))
    except OSError as error:
        module.fail_json(msg=f"{error.strerror}: {error.filename}")


if __name__ == "__main__":
    main()
