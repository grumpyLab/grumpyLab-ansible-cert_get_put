# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Fetch the pinned gitleaks for this machine, and keep it only when its checksum is right.

    get_gitleaks.py FILE      where the program goes

The Makefile runs it, here and on GitHub, so the version stands in one place. For another version, change
VERSION and take the checksums from the release's own gitleaks_VERSION_checksums.txt.
"""

import hashlib
import io
import os
import pathlib
import platform
import sys
import tarfile
import tempfile
import urllib.request

VERSION = "8.30.1"
SHA256 = {
    "linux_x64": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "linux_arm64": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
    "darwin_x64": "dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
    "darwin_arm64": "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
}
URL = "https://github.com/gitleaks/gitleaks/releases/download/v{version}/gitleaks_{version}_{machine}.tar.gz"
PROCESSORS = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}


def this_machine():
    return f"{platform.system().lower()}_{PROCESSORS.get(platform.machine().lower(), platform.machine().lower())}"


def fetch(target, machine):
    if machine not in SHA256:
        raise ValueError(f"no gitleaks is pinned for {machine}; there is one for {', '.join(SHA256)}")
    url = URL.format(version=VERSION, machine=machine)
    with urllib.request.urlopen(url, timeout=60) as answer:
        archive = answer.read()
    found = hashlib.sha256(archive).hexdigest()
    if found != SHA256[machine]:
        raise ValueError(f"{url} has the checksum {found}, not {SHA256[machine]}; nothing was installed")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as files:
        program = files.extractfile("gitleaks").read()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Beside its place first, so that a run that is stopped leaves no half program there.
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".gitleaks-", delete=False) as new:
        new.write(program)
    os.chmod(new.name, 0o755)
    os.replace(new.name, target)


def main(arguments):
    if len(arguments) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        fetch(pathlib.Path(arguments[0]), this_machine())
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        print(f"get_gitleaks: {error}", file=sys.stderr)
        return 1
    print(f"Installed gitleaks {VERSION} as {arguments[0]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
