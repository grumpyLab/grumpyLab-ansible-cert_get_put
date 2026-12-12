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


def _base64_patterns(value):
    """Yield (length, pattern) for the value as a part of any Base64 text.

    Base64 turns three bytes into four characters. What stands before the value,
    such as the user in the header "user:password", therefore shifts it to one of
    three alignments. Only the characters that depend on nothing but the value
    identify it. Those at either end also hold bits of a neighbor; they go too.
    """
    encodings = {value.encode()}
    try:
        encodings.add(value.encode("latin-1"))  # what some HTTP clients send
    except UnicodeEncodeError:
        pass
    for data in encodings:
        for shift in range(3):
            first = (8 * shift + 5) // 6
            bits = 8 * (shift + len(data))
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                own = encode(b"\0" * shift + data).decode()[first:bits // 6]
                before = "[A-Za-z0-9+/_-]?" if shift else ""
                after = "[A-Za-z0-9+/_-]?" if bits % 6 else ""
                yield len(own), before + re.escape(own) + after + "=*"


def redact(text, values):
    """Replace each value, also in the forms in which tools print or send it."""
    patterns = set()
    for value in values:
        for form in (value, quote(value, safe=""), quote(value), json.dumps(value)[1:-1], repr(value)[1:-1]):
            patterns.add((len(form), re.escape(form)))
        patterns.update(_base64_patterns(value))
    for _length, pattern in sorted(patterns, reverse=True):
        text = re.sub(pattern, REMOVED, text)
    return text
