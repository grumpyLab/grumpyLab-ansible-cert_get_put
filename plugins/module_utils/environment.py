# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Read a file of environment variables, as Podman's --env-file does.

Used by the module certbot_run with the local runner, which has no Podman to read
the file. It needs nothing but the standard library.
"""

from __future__ import annotations

import re

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def environment_variables(text):
    """Return ({name: value}, problems) for lines `NAME=value`.

    Blank lines and lines that start with `#` are skipped. The value is taken as it
    is, quotes included. A problem names the line by its number, never its text,
    which may hold a credential.
    """
    variables, problems = {}, []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.lstrip()
        if not line or line.startswith("#"):
            continue
        name, equals, value = line.partition("=")
        if not equals or not NAME.fullmatch(name):
            problems.append(f"line {number} is not NAME=value")
            continue
        variables[name] = value
    return variables, problems
