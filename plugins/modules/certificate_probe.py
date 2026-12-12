#!/usr/bin/python
# Copyright 2026 jdkelleher
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: certificate_probe
short_description: Read the certificates in a file or served by a TLS port
description:
  - Returns only certificate blocks. A private key in the same file never leaves the host.
  - Does not verify trust, so an expired or untrusted certificate can still be reported.
options:
  path:
    description: File to read. Use this or I(port).
    type: path
  port:
    description: TLS port to connect to.
    type: int
  address:
    description: Address to connect to, from the managed host.
    type: str
    default: 127.0.0.1
  server_name:
    description: Name to send as SNI.
    type: str
  timeout:
    description: Seconds to wait for the connection.
    type: int
    default: 10
attributes:
  check_mode:
    description: Changes nothing in any mode.
    support: full
author:
  - jdkelleher (@jdkelleher)
"""

EXAMPLES = r"""
- name: Read an installed certificate
  jdkelleher.cert_get_put.certificate_probe:
    path: /etc/ssl/example/fullchain.pem

- name: Read the certificate a service presents
  jdkelleher.cert_get_put.certificate_probe:
    port: 443
    server_name: www.example.com
"""

RETURN = r"""
exists:
  description: Whether the file exists. Always true for a port that answers.
  type: bool
  returned: success
certificates:
  description: Certificates in PEM form, in order. A port returns only the first one.
  type: list
  elements: str
  returned: success
"""

import os
import re
import socket
import ssl

from ansible.module_utils.basic import AnsibleModule

PEM_CERTIFICATE = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.DOTALL)


def served(address, port, server_name, timeout):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((address, port), timeout=timeout) as connection:
        with context.wrap_socket(connection, server_hostname=server_name) as tls:
            return ssl.DER_cert_to_PEM_cert(tls.getpeercert(binary_form=True))


def main():
    module = AnsibleModule(
        argument_spec={
            "path": {"type": "path"},
            "port": {"type": "int"},
            "address": {"type": "str", "default": "127.0.0.1"},
            "server_name": {"type": "str"},
            "timeout": {"type": "int", "default": 10},
        },
        mutually_exclusive=[("path", "port")],
        required_one_of=[("path", "port")],
        supports_check_mode=True,
    )
    params = module.params
    if params["port"]:
        try:
            certificate = served(params["address"], params["port"], params["server_name"], params["timeout"])
        except (OSError, ValueError) as error:
            module.fail_json(msg=f"no TLS answer from {params['address']}:{params['port']}: {error}")
        module.exit_json(changed=False, exists=True, certificates=[certificate])

    if not os.path.exists(params["path"]):
        module.exit_json(changed=False, exists=False, certificates=[])
    try:
        with open(params["path"], encoding="utf-8", errors="replace") as handle:
            found = PEM_CERTIFICATE.findall(handle.read())
    except OSError as error:
        module.fail_json(msg=f"cannot read {params['path']}: {error.strerror}")
    module.exit_json(changed=False, exists=True, certificates=found)


if __name__ == "__main__":
    main()
