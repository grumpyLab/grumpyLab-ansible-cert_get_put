# Copyright 2026 grumpyLab
# SPDX-License-Identifier: Apache-2.0
"""Throwaway certificates for the tests. Nothing here is trusted by anything."""

import ipaddress
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID


def new_key(kind="ecdsa"):
    if kind == "rsa":
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return ec.generate_private_key(ec.SECP256R1())


def key_pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def pem(certificate):
    return certificate.public_bytes(serialization.Encoding.PEM).decode()


def _subject(text):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def self_signed(name, days, alternative_names=True):
    """Return (certificate, key) PEM texts, as a service makes them for itself before it has a real certificate."""
    key, start = new_key(), datetime.now(timezone.utc) - timedelta(minutes=1)
    builder = (
        x509.CertificateBuilder()
        .subject_name(_subject(name))
        .issuer_name(_subject(name))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=days, minutes=2))
    )
    if alternative_names:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
    return pem(builder.sign(key, hashes.SHA256())), key_pem(key)


class Authority:
    """A root and one intermediate that signs leaf certificates."""

    def __init__(self):
        self.root_key, self.key = new_key(), new_key()
        self.root = self._authority("Test Root", self.root_key, "Test Root", self.root_key)
        self.intermediate = self._authority("Test Intermediate", self.key, "Test Root", self.root_key)

    @staticmethod
    def _authority(name, key, issuer, issuer_key):
        now = datetime.now(timezone.utc)
        return (
            x509.CertificateBuilder()
            .subject_name(_subject(name))
            .issuer_name(_subject(issuer))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=400))
            .not_valid_after(now + timedelta(days=4000))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(issuer_key, hashes.SHA256())
        )

    def issue(self, names, days=90, age=0, kind="ecdsa", key=None):
        """Return (certificate, chain, key) PEM texts; `days` is the total lifetime, `age` the part already used."""
        key = key or new_key(kind)
        start = datetime.now(timezone.utc) - timedelta(days=age, minutes=1)
        alternative = []
        for name in names:
            try:
                alternative.append(x509.IPAddress(ipaddress.ip_address(name)))
            except ValueError:
                alternative.append(x509.DNSName(name))
        certificate = (
            x509.CertificateBuilder()
            .subject_name(_subject(names[0]))
            .issuer_name(self.intermediate.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start)
            .not_valid_after(start + timedelta(days=days, minutes=2))
            .add_extension(x509.SubjectAlternativeName(alternative), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        return pem(certificate), pem(self.intermediate), key_pem(key)
