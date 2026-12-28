# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Ansible filters over plugin_utils/certificates.py."""

from __future__ import annotations

import functools

from ansible.errors import AnsibleFilterError
from ansible_collections.grumpylab.cert_get_put.plugins.plugin_utils import certificates, credentials, paths


def _filter(function):
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ValueError as error:
            raise AnsibleFilterError(str(error)) from None

    return wrapper


class FilterModule:
    """Certificate list, validation and expiry filters."""

    def filters(self):
        return {
            "cert_normalize": _filter(certificates.normalize),
            "cert_renewal_windows": _filter(certificates.renewal_windows),
            "cert_for_host": _filter(certificates.for_host),
            "cert_decide": _filter(certificates.decide),
            "cert_assess": _filter(certificates.assess),
            "cert_credential_files": _filter(credentials.credential_files),
            "cert_bundle": _filter(certificates.bundle),
            "cert_downgrade": _filter(certificates.downgrade),
            "cert_install_files": _filter(certificates.install_files),
            "cert_path": _filter(certificates.certificate_path),
            "cert_describe": _filter(certificates.describe),
            "cert_expiry_report": _filter(certificates.expiry_report),
            "cert_timer_directory_problem": _filter(paths.timer_directory_problem),
        }
