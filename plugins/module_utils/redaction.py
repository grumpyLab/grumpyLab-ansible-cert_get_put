# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Remove every credential from a text before anyone sees it.

Used by the module certbot_run on the get host, and by renew_due.py in the
certbot container. It needs nothing but the standard library.
"""

from __future__ import annotations

import base64
import json
import re
from urllib.parse import quote

REMOVED = "(removed)"
# Replacing shorter values, such as a port number, would only garble the text.
SHORTEST = 4


def _json_texts(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [text for item in value for text in _json_texts(item)]
    return [] if value is None or isinstance(value, bool) else [str(value)]


def credential_values(text):
    """Return every value in the text of a credentials file.

    The file may be JSON, or have lines such as `key = value` and `KEY=value`. Any
    other line counts as a value itself, like the lines of a private key.
    """
    try:
        found = _json_texts(json.loads(text))
    except ValueError:
        found = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line[0] in "#;[":
                continue
            match = re.match(r"(?:export\s+)?[A-Za-z_][\w.-]*\s*[=:]\s*(.*)", line)
            value = match.group(1).strip() if match else line
            found.append(value)
            found.append(value.strip("\"'"))
            found.append(re.split(r"\s+#", value)[0].strip().strip("\"'"))
    return [line.strip() for value in found for line in [value, *value.splitlines()] if len(line.strip()) >= SHORTEST]


def redact(text, values):
    """Replace each value, also in the forms in which tools print or send it."""
    forms = set()
    for value in values:
        forms |= {
            value,
            quote(value, safe=""),
            quote(value),
            json.dumps(value)[1:-1],
            repr(value)[1:-1],
            base64.b64encode(value.encode()).decode(),
        }
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, REMOVED)
    return text
