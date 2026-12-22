#!/usr/bin/python
# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: certbot_run
short_description: Run certbot, and return its output without any credential
description:
  - Reads the credential files on the managed host, so that their content never leaves it.
  - A failed command does not fail the module. Look at C(rc).
options:
  argv:
    description: The command and its arguments. They are visible in the process list, so they must hold no secret.
    type: list
    elements: str
    required: true
  credential_files:
    description: Files whose values are removed from the output. An empty path is ignored.
    type: list
    elements: str
    default: []
  environment_file:
    description:
      - A file of lines C(NAME=value) on the managed host, added to the environment of the command, as Podman's C(--env-file) does.
      - For a command that runs without Podman. Empty means none.
    type: str
    default: ""
attributes:
  check_mode:
    description: Runs nothing in check mode.
    support: none
author:
  - grumpyLab
"""

EXAMPLES = r"""
- name: Run certbot
  grumpylab.cert_get_put.certbot_run:
    argv: [podman, run, --rm, "{{ image }}", certificates]
    credential_files: [/etc/cert_get_put/credentials]
"""

RETURN = r"""
rc:
  description: Exit code of the command, or 127 when it could not be started.
  type: int
  returned: success
output:
  description: Standard output and error, without the credentials.
  type: str
  returned: success
"""

import os
import subprocess

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.grumpylab.cert_get_put.plugins.module_utils.environment import environment_variables
from ansible_collections.grumpylab.cert_get_put.plugins.module_utils.redaction import credential_values, redact


def main():
    module = AnsibleModule(argument_spec={
        "argv": {"type": "list", "elements": "str", "required": True},
        "credential_files": {"type": "list", "elements": "str", "default": [], "no_log": False},
        "environment_file": {"type": "str", "default": "", "no_log": False},
    })
    values = []
    for path in filter(None, module.params["credential_files"]):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                values += credential_values(handle.read())
        except OSError as error:
            module.fail_json(msg=f"cannot read {path}: {error.strerror}")
    environment = dict(os.environ)
    path = module.params["environment_file"]
    if path:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                variables, problems = environment_variables(handle.read())
        except OSError as error:
            module.fail_json(msg=f"cannot read {path}: {error.strerror}")
        if problems:
            module.fail_json(msg=f"{path}: {'; '.join(problems)}")
        environment.update(variables)
    try:
        result = subprocess.run(
            module.params["argv"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", check=False,
            env=environment,
        )
        rc, output = result.returncode, result.stdout + result.stderr
    except OSError as error:
        rc, output = 127, f"cannot start {module.params['argv'][0]}: {error.strerror}"
    module.exit_json(changed=rc == 0, rc=rc, output=redact(output, values))


if __name__ == "__main__":
    main()
