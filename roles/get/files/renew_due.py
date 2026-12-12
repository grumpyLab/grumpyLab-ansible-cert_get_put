# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Renew what is due in the store. cert-get-put.timer runs this in the certbot container.

`certbot renew` alone has its own rule for what is due. This script applies the
renewal windows of the certificate list, with the code that the get role uses,
and then has certbot renew exactly those certificates. Arguments are passed on
to certbot.

It renews certificates as they are. A changed or new entry takes a run of get.
"""

import json
import pathlib
import subprocess
import sys

import certificates

LIVE = pathlib.Path("/etc/letsencrypt/live")


def read(name):
    path = LIVE / name / "cert.pem"
    return path.read_text() if path.exists() else ""


def renew(entry, alert_days, arguments):
    """Return the failure and the warning for one certificate; both are empty when all is well."""
    name = entry["name"]
    pem = read(name)
    if not pem:
        return {"failure": f"{name}: there is no certificate yet; run get", "warning": ""}
    problem = certificates.window_problem(entry, pem)
    if problem:
        return {"failure": problem, "warning": ""}
    reasons = certificates.expiring(entry, pem)
    if not reasons:
        print(f"{name}: not due", flush=True)
        return {"failure": "", "warning": ""}
    print(f"{name}: {reasons[0]}", flush=True)
    result = subprocess.run(["certbot", "renew", f"--cert-name={name}", "--force-renewal", *arguments], check=False)
    return certificates.assess(entry, read(name), alert_days, result.returncode == 0)


def main(arguments):
    settings = json.loads(pathlib.Path(__file__).with_name("certificates.json").read_text())
    outcomes = [renew(entry, settings["alert_days"], arguments) for entry in settings["certificates"]]
    for outcome in outcomes:
        if outcome["warning"]:
            print(f"WARNING: {outcome['warning']}", flush=True)
    failures = [outcome["failure"] for outcome in outcomes if outcome["failure"]]
    for failure in failures:
        print(f"FAILED: {failure}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
