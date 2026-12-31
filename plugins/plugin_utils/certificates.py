# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Certificate list and X.509 logic, run on the Ansible controller.

The renewal timer also runs this file, inside the certbot container, so it needs
nothing but the standard library and cryptography.

The list format is defined in docs/specifications/data-specification.md. Error texts from this
file are shown to people, so they never include file contents or key material.
"""

from __future__ import annotations

import ipaddress
import math
import re
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

# Extension points: a new source or install method is added here and as a task
# file roles/put/tasks/source_<type>.yml or roles/put/tasks/method_<name>.yml.
SOURCE_TYPES = ("certbot", "files")
METHODS = ("file", "synology")

# Where the method "synology" keeps the files that it imports, one directory per install. The NAS itself keeps a
# certificate elsewhere, in its own list.
SYNOLOGY_DIRECTORY = "/var/lib/cert_get_put/synology"
SYNOLOGY_FILES = (("certificate", "cert.pem", "0644"), ("chain", "chain.pem", "0644"), ("key", "privkey.pem", "0600"))

KEY_TYPES = ("ecdsa", "rsa")
ACTIONS = ("reload", "restart")
CERTIFICATE_CONTENTS = ("certificate", "fullchain", "combined")
KEY_CONTENTS = ("key", "combined")
CONTENTS = ("certificate", "chain", "fullchain", "key", "combined")

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*(\.[a-z0-9_-]+)*$")
DNS_PATTERN = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+(?![0-9]+$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
DESCRIPTION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,62}$")
ACCOUNT_PATTERN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*\$?$")
UNIT_PATTERN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9:_.@\\-]*$")
MODE_PATTERN = re.compile(r"^0?[0-7]{3}$")
PEM_CERTIFICATE = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.DOTALL)

DAY = timedelta(days=1)


class CertificateListError(ValueError):
    """The certificate list, or a setting that goes with it, is not valid."""

    def __init__(self, problems, title="The certificate list is not valid"):
        self.problems = problems
        super().__init__(f"{title}:\n- " + "\n- ".join(problems))


# --- The list -----------------------------------------------------------------


class _Reader:
    """Reads one mapping, recording every problem instead of stopping at the first."""

    def __init__(self, value, where, problems, allowed):
        self.where = where
        self.problems = problems
        self.value = value if isinstance(value, dict) else {}
        if not isinstance(value, dict):
            self.problem("must be a mapping")
        for key in sorted(set(self.value) - set(allowed), key=str):
            self.problem(f"unknown key '{key}'")

    def problem(self, text):
        self.problems.append(f"{self.where}: {text}")

    def string(self, key, default=None, pattern=None, choices=None):
        value = self.value.get(key, default)
        if value is None:
            self.problem(f"'{key}' is required")
            return ""
        if not isinstance(value, str) or not value:
            self.problem(f"'{key}' must be a non-empty string")
            return ""
        if choices and value not in choices:
            self.problem(f"'{key}' must be one of: {', '.join(choices)}")
        if pattern and not pattern.match(value):
            self.problem(f"'{key}' has an invalid value '{value}'")
        return str(value)

    def path(self, key):
        value = self.string(key)
        if value and (not value.startswith("/") or ".." in value.split("/") or value.endswith("/")):
            self.problem(f"'{key}' must be an absolute path without '..' or a trailing slash")
        return value

    def mode(self, default=None, private=False):
        value = self.value.get("mode", default)
        if not isinstance(value, str) or not MODE_PATTERN.match(value):
            self.problem("'mode' must be a quoted octal string such as \"0640\"")
            return "0600"
        if private and int(value, 8) & 0o007:
            self.problem(f"mode {value} would let every user read a private key")
        return value.zfill(4)

    def integer(self, key, low, high):
        value = self.value.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            self.problem(f"'{key}' must be a whole number from {low} to {high}")
            return None
        return int(value)

    def list(self, key, required=False):
        value = self.value.get(key, [])
        if not isinstance(value, list):
            self.problem(f"'{key}' must be a list")
            return []
        if required and not value:
            self.problem(f"'{key}' needs at least one item")
        return value


def _names(reader, allow_addresses):
    result = []
    for name in reader.list("names", required=True):
        text = name.lower() if isinstance(name, str) else ""
        if not (DNS_PATTERN.match(text) and len(text) <= 253) and not (allow_addresses and _address(text)):
            reader.problem(f"'{name}' is not a valid DNS name")
        elif text in result:
            reader.problem(f"name '{text}' is listed twice")
        else:
            result.append(str(text))
    return result


def _address(text):
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def _source(value, where, problems):
    kind = value.get("type") if isinstance(value, dict) else None
    allowed = ("type", "host", "certificate", "chain", "private_key") if kind == "files" else ("type",)
    reader = _Reader(value, where, problems, allowed)
    source = {"type": reader.string("type", choices=SOURCE_TYPES)}
    if kind == "files":
        source["certificate"] = reader.path("certificate")
        source["private_key"] = reader.path("private_key")
        source["chain"] = reader.path("chain") if "chain" in reader.value else None
        source["host"] = reader.string("host") if "host" in reader.value else None
    return source


def _synology(reader, target, name):
    """The keys of the method "synology", and the files that it writes, in the form that every method has."""
    identity = _identity(name, target["id"])
    target["description"] = reader.string("description", default=identity or "unnamed", pattern=DESCRIPTION_PATTERN)
    target["default"] = reader.value.get("default", False)
    if not isinstance(target["default"], bool):
        reader.problem("'default' must be true or false")
    directory = f"{SYNOLOGY_DIRECTORY}/{identity}"
    target["directories"] = [{"path": directory, "owner": "root", "group": "root", "mode": "0700"}]
    target["files"] = [
        {"content": content, "path": f"{directory}/{file}", "owner": "root", "group": "root", "mode": mode}
        for content, file, mode in SYNOLOGY_FILES
    ]


def _target(value, where, problems, names, name):
    synology = isinstance(value, dict) and value.get("method") == "synology"
    own = ("description", "default") if synology else ("directories", "files", "services")
    reader = _Reader(value, where, problems, ("hosts", "id", "method", "tls_check", *own))
    target = {
        "id": reader.string("id", pattern=ID_PATTERN) if "id" in reader.value else None,
        "method": reader.string("method", default="file", choices=METHODS),
        "hosts": [],
        "directories": [],
        "files": [],
        "services": [],
        "tls_check": None,
    }
    for host in reader.list("hosts", required=True):
        if isinstance(host, str) and host:
            target["hosts"].append(str(host))
        else:
            reader.problem("'hosts' must hold inventory host or group names")
    if synology:
        _synology(reader, target, name)

    for index, item in enumerate(reader.list("directories")):
        entry = _Reader(item, f"{where}.directories[{index}]", problems, ("path", "owner", "group", "mode"))
        target["directories"].append({
            "path": entry.path("path"),
            "owner": entry.string("owner", default="root", pattern=ACCOUNT_PATTERN),
            "group": entry.string("group", default="root", pattern=ACCOUNT_PATTERN),
            "mode": entry.mode(default="0755"),
        })

    for index, item in enumerate([] if synology else reader.list("files", required=True)):
        entry = _Reader(item, f"{where}.files[{index}]", problems, ("content", "path", "owner", "group", "mode"))
        content = entry.string("content", choices=CONTENTS)
        private = content in KEY_CONTENTS
        target["files"].append({
            "content": content,
            "path": entry.path("path"),
            "owner": entry.string("owner", default="root", pattern=ACCOUNT_PATTERN),
            "group": entry.string("group", default="root", pattern=ACCOUNT_PATTERN),
            "mode": entry.mode(default="0600" if private else "0644", private=private),
        })
    paths = [item["path"] for item in target["files"]]
    for path in sorted({path for path in paths if path and paths.count(path) > 1}):
        reader.problem(f"path '{path}' is used twice")
    if target["files"] and not any(item["content"] in CERTIFICATE_CONTENTS for item in target["files"]):
        reader.problem(f"'files' needs one of: {', '.join(CERTIFICATE_CONTENTS)}")

    for index, item in enumerate(reader.list("services")):
        entry = _Reader(item, f"{where}.services[{index}]", problems, ("name", "action"))
        target["services"].append({
            "name": entry.string("name", pattern=UNIT_PATTERN),
            "action": entry.string("action", choices=ACTIONS),
        })

    if reader.value.get("tls_check") is not None:
        entry = _Reader(reader.value["tls_check"], f"{where}.tls_check", problems, ("port", "address", "server_name"))
        if "port" not in entry.value:
            entry.problem("'port' is required")
        default_name = next((name for name in names if not name.startswith("*.")), "localhost")
        target["tls_check"] = {
            "port": entry.integer("port", 1, 65535),
            "address": entry.string("address", default="127.0.0.1"),
            "server_name": entry.string("server_name", default=default_name),
        }
    return target


def normalize(certificates, inventory=None):
    """Check the list and fill in its defaults.

    inventory is Ansible's `groups` variable; when given, every host and group
    named in the list must exist, so a typing error cannot skip a host silently.
    """
    if not isinstance(certificates, list):
        raise CertificateListError(["it must be a list"])
    problems = []
    result = []
    seen = set()
    for index, value in enumerate(certificates):
        label = value.get("name") if isinstance(value, dict) else None
        where = label if isinstance(label, str) and label else f"entry {index + 1}"
        reader = _Reader(value, where, problems, ("name", "names", "key_type", "renew_before_days", "source", "targets"))
        name = reader.string("name", pattern=ID_PATTERN)
        if name in seen:
            reader.problem("this name is used by another entry")
        seen.add(name)
        source = _source(reader.value.get("source", {"type": "certbot"}), f"{where}.source", problems)
        from_certbot = source["type"] == "certbot"
        names = _names(reader, allow_addresses=not from_certbot)
        if not from_certbot and "renew_before_days" in reader.value:
            reader.problem("'renew_before_days' applies only to the certbot source")
        key_type = None
        if from_certbot or "key_type" in reader.value:
            key_type = reader.string("key_type", default="ecdsa", choices=KEY_TYPES)
        result.append({
            "name": name,
            "names": names,
            "key_type": key_type,
            "renew_before_days": reader.integer("renew_before_days", 1, 365),
            "source": source,
            "targets": [
                _target(item, f"{where}.targets[{position}]", problems, names, name)
                for position, item in enumerate(reader.list("targets"))
            ],
        })
    if inventory is not None:
        known = set(inventory) | set(inventory.get("all", [])) | {"localhost"}
        for entry in result:
            wanted = [host for target in entry["targets"] for host in target["hosts"]]
            if entry["source"].get("host"):
                wanted.append(entry["source"]["host"])
            for host in sorted(set(wanted) - known):
                problems.append(f"{entry['name']}: '{host}' is not a host or group in the inventory")
    if problems:
        raise CertificateListError(problems)
    return result


def _days_setting(value, name, low, problems):
    """Read a collection-wide number of days; -e name=value on the command line gives text."""
    text = str(value).strip()
    if isinstance(value, (bool, float)) or not re.fullmatch("[0-9]{1,4}", text) or int(text) < low:
        problems.append(f"{name} must be a whole number of days, {low} or more, not '{value}'")
        return None
    return int(text)


def renewal_windows(certificates, renew_before_days, alert_days):
    """Give every certbot entry of a normalized list its renewal window.

    The alert threshold must be lower than each window. Otherwise a certificate
    would be reported before its first renewal was even tried.
    """
    problems = []
    common = _days_setting(renew_before_days, "cert_get_put_renew_before_days", 1, problems)
    alert = _days_setting(alert_days, "cert_get_put_check_days", 0, problems)
    if problems:
        raise CertificateListError(problems, "The renewal settings are not valid")
    result = []
    for entry in certificates:
        if entry["source"]["type"] == "certbot":
            own = entry["renew_before_days"]
            window = own or common
            if alert >= window:
                origin = "its renew_before_days" if own else "cert_get_put_renew_before_days"
                problems.append(
                    f"{entry['name']}: the alert threshold cert_get_put_check_days ({alert}) "
                    f"must be lower than {origin} ({window})"
                )
            entry = {**entry, "renew_before_days": window}
        result.append(entry)
    if problems:
        raise CertificateListError(problems, "The renewal settings are not valid")
    return result


def _identity(name, identifier):
    """What tells the installs on one host apart: the entry's name, and the target's id if it has one."""
    return "-".join(part for part in (name, identifier) if part)


def for_host(certificates, host, groups):
    """Return one install plan per target of a normalized list that covers this host."""
    membership = {host, "all", *groups}
    plans = []
    problems = []
    ids = set()
    paths = {}
    descriptions = {}
    for entry in certificates:
        for target in entry["targets"]:
            if not membership & set(target["hosts"]):
                continue
            identity = _identity(entry["name"], target["id"])
            if identity in ids:
                problems.append(f"{entry['name']}: two targets cover host '{host}'; give one of them a different 'id'")
            ids.add(identity)
            for item in target["files"]:
                if item["path"] in paths:
                    problems.append(f"{identity}: '{item['path']}' on '{host}' is already used by {paths[item['path']]}")
                paths[item["path"]] = identity
            if target["method"] == "synology":
                description = target["description"]
                if description in descriptions:
                    problems.append(f"{identity}: the description '{description}' on '{host}' is already used by {descriptions[description]}")
                descriptions[description] = identity
            plans.append({"id": identity, "certificate": {k: v for k, v in entry.items() if k != "targets"}, "target": target})
    if problems:
        raise CertificateListError(problems)
    return plans


# --- X.509 --------------------------------------------------------------------


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _load(pem):
    return [x509.load_pem_x509_certificate(block.encode()) for block in PEM_CERTIFICATE.findall(pem or "")]


def _subject_names(certificate):
    try:
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set()
    return {name.lower() for name in names.get_values_for_type(x509.DNSName)} | {
        str(address) for address in names.get_values_for_type(x509.IPAddress)
    }


def _covers(available, name):
    address = _address(name)
    if address:
        return str(address) in available
    return name in available or (not name.startswith("*.") and "*." + name.partition(".")[2] in available)


def _not_covered(names, certificate):
    """Say which of the names a certificate does not cover, or return an empty text."""
    available = _subject_names(certificate)
    missing = [name for name in names if not _covers(available, name)]
    return "the certificate does not cover: " + ", ".join(missing) if missing else ""


def _key_type(public_key):
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        return "ecdsa"
    if isinstance(public_key, rsa.RSAPublicKey):
        return "rsa"
    return "other"


def _public_bytes(public_key):
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _days_left(certificate, now):
    return math.floor((certificate.not_valid_after_utc - now) / DAY)


def _pem(certificates):
    return "".join(item.public_bytes(serialization.Encoding.PEM).decode() for item in certificates)


def describe(pem, now=None):
    """Summarize the first certificate in some PEM text, or return None without one."""
    certificates = _load(pem)
    if not certificates:
        return None
    leaf = certificates[0]
    return {
        "names": sorted(_subject_names(leaf)),
        "not_after": leaf.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days_left": _days_left(leaf, _now(now)),
        "fingerprint": leaf.fingerprint(hashes.SHA256()).hex(),
    }


def _fits(entry, certificate):
    """Whether a certificate has the key type of an entry and covers all of its names."""
    available = _subject_names(certificate)
    return _key_type(certificate.public_key()) == entry["key_type"] and all(
        _covers(available, name) for name in entry["names"]
    )


def _ends_within(certificate, days, now):
    """The one comparison behind both the renewal window and the alert threshold."""
    return certificate.not_valid_after_utc - now <= days * DAY


def expiring(entry, pem, now=None):
    """Return the reason to renew this certificate because of its age, in a list that may be empty."""
    leaf = _load(pem)[0]
    moment = _now(now)
    if _ends_within(leaf, entry["renew_before_days"], moment):
        return [f"{_days_left(leaf, moment)} days are left"]
    return []


def due(entry, pem, now=None):
    """Return the reasons to request this certificate now; an empty list means nothing to do."""
    certificates = _load(pem)
    if not certificates:
        return ["there is no certificate yet"]
    leaf = certificates[0]
    reasons = []
    if _subject_names(leaf) != set(entry["names"]):
        reasons.append("the names changed")
    if _key_type(leaf.public_key()) != entry["key_type"]:
        reasons.append("the key type changed")
    return reasons + expiring(entry, pem, now)


def window_problem(entry, pem):
    """Say why this certificate is always, or almost always, in its renewal window, or return an empty text.

    A daily run would request such a certificate every time, and use up the CA's
    rate limit. A day of margin also covers a CA that dates certificates back by
    an hour. The lifetime is the CA's choice, so only an issued certificate shows it.
    """
    certificates = _load(pem)
    if not certificates:
        return ""
    lifetime = certificates[0].not_valid_after_utc - certificates[0].not_valid_before_utc
    if (entry["renew_before_days"] + 1) * DAY < lifetime:
        return ""
    return (
        f"{entry['name']}: the renewal window ({entry['renew_before_days']} days) must be more than a day "
        f"shorter than the certificate's lifetime ({lifetime / DAY:.1f} days), so this certificate is not renewed. Lower the window; or, if the CA "
        "now issues longer certificates, request one with cert_get_put_force."
    )


def decide(entry, pem, force=False, now=None):
    """Return whether to request a certificate: the reasons to, or the problem that forbids it."""
    if force:
        return {"reasons": due(entry, pem, now) + ["it was forced"], "problem": ""}
    problem = window_problem(entry, pem)
    return {"reasons": [] if problem else due(entry, pem, now), "problem": problem}


def assess(entry, pem, alert_days, succeeded, force=False, now=None):
    """Judge one request by the certificate that is in the store after it.

    Returns {"failure": text, "warning": text}; both are empty when all is well.
    A failed renewal is only a warning while the old certificate is still usable
    and has more days left than the alert threshold.
    """
    moment = _now(now)
    result = {"failure": "", "warning": ""}
    if succeeded:
        result["failure"] = window_problem(entry, pem)
        remaining = [] if result["failure"] else due(entry, pem, moment)
        if remaining:
            result["failure"] = f"{entry['name']}: still due after certbot ran: {', '.join(remaining)}"
        return result

    certificates = _load(pem)
    text = f"{entry['name']}: the request failed"
    if not certificates:
        result["failure"] = f"{text}, and there is no certificate"
        return result
    leaf = certificates[0]
    left = f"{_days_left(leaf, moment)} days are left"
    if not _fits(entry, leaf):
        result["failure"] = f"{text}, and the certificate in the store is not what the list asks for"
    elif _ends_within(leaf, alert_days, moment):
        result["failure"] = f"{text}, and only {left} (the alert threshold is {alert_days} days)"
    elif force:
        result["failure"] = f"{text}, and it was forced; the old certificate stays, with {left}"
    else:
        result["warning"] = f"{text}; the old certificate stays, {left}, and the next run tries again"
    return result


def bundle(entry, certificate_pem, chain_pem, key_pem, min_days=1, now=None):
    """Validate one certificate with its key and build each installable content.

    Problems are returned, not raised: the caller runs this under no_log, which
    would hide the message of an exception.
    """
    problems = []
    result = {"problems": problems, "contents": {}, "summary": None}
    try:
        certificates = _load(certificate_pem)
        chain = certificates[1:] + _load(chain_pem)
    except ValueError:
        problems.append("the certificate or chain is not valid PEM")
        return result
    if not certificates:
        problems.append("the source holds no certificate")
        return result
    leaf = certificates[0]
    try:
        key = serialization.load_pem_private_key((key_pem or "").encode(), password=None)
    except (ValueError, TypeError):
        problems.append("the private key is not an unencrypted PEM key")
        return result

    if _public_bytes(key.public_key()) != _public_bytes(leaf.public_key()):
        problems.append("the private key does not match the certificate")
    if entry.get("key_type") and _key_type(leaf.public_key()) != entry["key_type"]:
        problems.append(f"the key type is not {entry['key_type']}")
    names = _not_covered(entry["names"], leaf)
    if names:
        problems.append(names)
    moment = _now(now)
    if leaf.not_valid_before_utc > moment:
        problems.append("the certificate is not valid yet")
    if leaf.not_valid_after_utc - moment < min_days * DAY:
        problems.append(f"the certificate ends on {leaf.not_valid_after_utc:%Y-%m-%d}, in less than {min_days} days")
    for issued, issuer in zip([leaf, *chain], chain):
        try:
            issued.verify_directly_issued_by(issuer)
        except Exception:  # cryptography raises several unrelated types here
            problems.append("the chain is not in order: a certificate is not signed by the next one")
            break

    key_text = key_pem.strip() + "\n"
    result["summary"] = describe(certificate_pem, moment)
    result["contents"] = {
        "certificate": _pem([leaf]),
        "chain": _pem(chain),
        "fullchain": _pem([leaf, *chain]),
        "key": key_text,
        "combined": _pem([leaf, *chain]) + key_text,
    }
    return result


def downgrade(entry, pem, installed, alert_days, now=None):
    """Say why the installed certificate is better than this one, or return an empty text.

    A store that is out of date, such as an old copy, must not bring back a
    certificate that is about to end. A healthy one from certbot always has more
    days left than the alert threshold, so a real replacement passes.
    """
    moment = _now(now)
    new, old = _load(pem)[0], (_load(installed) or [None])[0]
    if old is None or not _ends_within(new, alert_days, moment) or old.not_valid_after_utc <= new.not_valid_after_utc:
        return ""
    if not _fits(entry, old):
        return ""
    return (
        f"the store has an older certificate, with {_days_left(new, moment)} days left, "
        f"than the installed one, with {_days_left(old, moment)}; is the store up to date?"
    )


def install_files(files, contents):
    """Pair each file of a target with its content."""
    result = []
    for item in files:
        content = contents.get(item["content"])
        if not content:
            raise ValueError(f"the source supplies no {item['content']} for {item['path']}")
        result.append({**item, "content": content})
    return result


def expiry_report(plans, installed, served, alert_days, now=None):
    """Combine the probes of the check role into one row per certificate and place."""
    rows = []

    def row(plan, where, probe):
        found = None
        if "certificates" not in probe:
            problem = str(probe.get("msg", "the probe failed"))
        else:
            found = describe("\n".join(probe["certificates"]), now)
            if not found:
                problem = "no certificate found"
            else:
                leaf = _load("\n".join(probe["certificates"]))[0]
                problem = "; ".join(filter(None, [
                    _not_covered(plan["certificate"]["names"], leaf),
                    f"no more than {alert_days} days left" if _ends_within(leaf, alert_days, _now(now)) else "",
                ])) or None
        rows.append({
            "certificate": plan["id"],
            "where": where,
            "days_left": found["days_left"] if found else None,
            "not_after": found["not_after"] if found else None,
            "problem": problem,
        })
        return found

    for plan, installed_probe, served_probe in zip(plans, installed, served):
        on_disk = row(plan, certificate_path(plan["target"]), installed_probe)
        check = plan["target"]["tls_check"]
        if check:
            in_use = row(plan, f"{check['address']}:{check['port']}", served_probe)
            if on_disk and in_use and on_disk["fingerprint"] != in_use["fingerprint"]:
                # Beside any other problem: it says that the service needs a reload, and put does none
                # while the installed files are right.
                other = "the service does not serve the installed certificate"
                rows[-1]["problem"] = "; ".join(filter(None, [rows[-1]["problem"], other]))
    return rows


def certificate_path(target):
    """Return the first installed file of a target that starts with the certificate."""
    return next(item["path"] for item in target["files"] if item["content"] in CERTIFICATE_CONTENTS)
