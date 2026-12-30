#!/usr/bin/python
# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: credentials_file
short_description: Write a new file with credentials, and no copy of them on the way
description:
  - Ansible's own modules C(copy) and C(template) put the content into a temporary file first, on the controller and on the
    managed host, and a run that is killed can leave it there.
  - This module gets the content with its arguments. With C(pipelining) they go through the connection's standard input, so
    they are in no other file. Without it Ansible writes every module with its arguments to a temporary file for a moment,
    on the controller and on the managed host.
  - The file belongs to the user who runs the module, and nobody else can read it, from before its first byte.
options:
  path:
    description: The file. It must not be there yet, and its directory must be.
    type: path
    required: true
  content:
    description: The text, encoded with Base64, so that Ansible takes nothing in it for a structure or a template.
    type: str
    required: true
attributes:
  check_mode:
    description: Writes nothing in check mode.
    support: full
author:
  - grumpyLab
"""

EXAMPLES = r"""
- name: Write the credentials
  grumpylab.cert_get_put.credentials_file:
    path: "{{ private_directory }}/credentials"
    content: "{{ credentials | b64encode }}"
  no_log: true
"""

RETURN = r""" # """

import base64
import binascii
import os

from ansible.module_utils.basic import AnsibleModule


def write(path, content):
    """All of it or nothing. A file or a link that is there already is neither written nor followed."""
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(handle, "wb") as file:
            os.fchmod(handle, 0o600)
            file.write(content)
    except BaseException:
        os.unlink(path)
        raise


def main():
    module = AnsibleModule(supports_check_mode=True, argument_spec={
        "path": {"type": "path", "required": True},
        "content": {"type": "str", "required": True, "no_log": True},
    })
    path = module.params["path"]
    try:
        content = base64.b64decode(module.params["content"], validate=True)
    except (binascii.Error, ValueError):
        module.fail_json(msg=f"{path}: the content must be given in Base64 (b64encode)")
    try:
        if module.check_mode and os.path.lexists(path):
            module.fail_json(msg=f"cannot write {path}: File exists")
        if not module.check_mode:
            write(path, content)
    except OSError as error:
        module.fail_json(msg=f"cannot write {path}: {error.strerror}")
    module.exit_json(changed=True)


if __name__ == "__main__":
    main()
