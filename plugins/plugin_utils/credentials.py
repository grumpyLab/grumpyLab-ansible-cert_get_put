# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Build the files that hand credentials to certbot, on the Ansible controller.

Problems are returned, not raised, and name only the key: the caller runs this
under no_log, which would hide the message of an exception.
"""

from __future__ import annotations

import re

KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ACCOUNT_VALUE = re.compile(r"^[A-Za-z0-9._~:/+=@-]+$")


def _checked(values, setting, problems):
    if not isinstance(values, dict):
        problems.append(f"{setting} must be a mapping")
        return {}
    result = {}
    for key, value in values.items():
        if not isinstance(key, str) or not KEY.match(key):
            problems.append(f"{setting} has a key that is not a plain name")
        elif value is None or isinstance(value, (dict, list)) or not str(value).strip():
            problems.append(f"{setting}: '{key}' is empty or not a plain value")
        elif re.search(r"[\x00-\x1f]", str(value)):
            problems.append(f"{setting}: '{key}' has more than one line; use a file on the get host instead")
        else:
            result[key] = str(value)
    return result


def credential_files(credentials, environment, eab_kid="", eab_hmac_key=""):
    """Return {"problems": [...], "files": {name: text}} with a text for each file that is needed."""
    problems = []
    files = {}

    lines = []
    for key, value in _checked(credentials, "cert_get_put_dns_credentials", problems).items():
        mark = next((mark for mark in ('"', "'") if mark not in value), None)
        if mark is None or "%(" in value:
            problems.append(f"cert_get_put_dns_credentials: '{key}' has characters that certbot cannot read; use a file")
        else:
            lines.append(f"{key} = {mark}{value}{mark}\n")
    files["credentials"] = "".join(lines)

    variables = _checked(environment, "cert_get_put_dns_environment", problems)
    files["environment"] = "".join(f"{key}={value}\n" for key, value in variables.items())

    files["account"] = ""
    if eab_kid or eab_hmac_key:
        if not eab_kid or not eab_hmac_key:
            problems.append("cert_get_put_eab_kid and cert_get_put_eab_hmac_key belong together; one of them is empty")
        elif not ACCOUNT_VALUE.match(str(eab_kid)) or not ACCOUNT_VALUE.match(str(eab_hmac_key)):
            problems.append("cert_get_put_eab_kid or cert_get_put_eab_hmac_key has characters that do not belong there")
        else:
            files["account"] = f"eab-kid = {eab_kid}\neab-hmac-key = {eab_hmac_key}\n"
    return {"problems": problems, "files": {name: text for name, text in files.items() if text}}
