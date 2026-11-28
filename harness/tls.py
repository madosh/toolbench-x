"""HTTPS for the lab (`--tls`): a throwaway CA per run, one server certificate, and client trust.

Production tool traffic is HTTPS. Over a network, a client that opens a new connection per call
pays the TLS handshake on top of the TCP one, so plain-TCP runs understate that cost. With
`--tls` every lab server (backend, MCP servers, gateway, sidecar) serves HTTPS with a
certificate for 127.0.0.1 signed by a CA generated for this run, and every client verifies it.
The latency proxy forwards TCP bytes, so the TLS handshake crosses the simulated network like
any other bytes: TLS 1.3 adds one round trip to each new connection.

Client trust uses the standard `SSL_CERT_FILE` variable, which httpx, httpx2 (the MCP SDK) and
OpenSSL read when a client or a fresh process creates its SSL context. aiohttp (`utcp-http`)
builds its verified context once, at import, so the harness process also adds the CA to that
context. Nothing is ever sent with verification turned off.
"""

import datetime as dt
import ipaddress
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

CERT_ENV = "TBX_TLS_CERT"
KEY_ENV = "TBX_TLS_KEY"
VALIDITY = dt.timedelta(days=2)


@dataclass(frozen=True)
class TlsFiles:
    ca_cert: Path
    server_cert: Path
    server_key: Path


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def make_test_ca(directory: Path, now: dt.datetime | None = None, extra_ips: tuple[str, ...] = ()) -> TlsFiles:
    """Write a CA certificate and a 127.0.0.1/localhost server certificate signed by it.

    `extra_ips` adds addresses to the certificate, for servers reached from another machine.
    """
    now = now or dt.datetime.now(dt.UTC)
    directory.mkdir(parents=True, exist_ok=True)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(_name("toolbench-x test CA"))
        .issuer_name(_name("toolbench-x test CA"))
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + VALIDITY)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("127.0.0.1"))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + VALIDITY)
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    *(x509.IPAddress(ipaddress.ip_address(ip)) for ip in extra_ips),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    files = TlsFiles(directory / "ca.pem", directory / "server.pem", directory / "server.key")
    files.ca_cert.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    files.server_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    files.server_key.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return files


def _trust_in_aiohttp(ca_cert: Path) -> None:
    """aiohttp's verified default context is created at import; add the lab CA to it."""
    from aiohttp import connector

    connector._SSL_CONTEXT_VERIFIED.load_verify_locations(cafile=str(ca_cert))  # noqa: SLF001 - see module doc


def enable(files: TlsFiles) -> Callable[[], None]:
    """Make servers started from now on serve HTTPS and clients trust them. Returns an undo."""
    return _set_env(
        {"SSL_CERT_FILE": str(files.ca_cert), CERT_ENV: str(files.server_cert), KEY_ENV: str(files.server_key)},
        files.ca_cert,
    )


def trust(ca_cert: Path) -> Callable[[], None]:
    """Make clients trust servers another machine runs with this CA (no local HTTPS servers)."""
    return _set_env({"SSL_CERT_FILE": str(ca_cert)}, ca_cert)


def _set_env(updates: dict[str, str], ca_cert: Path) -> Callable[[], None]:
    previous = {k: os.environ.get(k) for k in updates}
    os.environ.update(updates)
    _trust_in_aiohttp(ca_cert)

    def undo() -> None:
        for k, v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    return undo


def server_files() -> tuple[str, str] | None:
    """(cert, key) when this server process should serve HTTPS."""
    cert, key = os.environ.get(CERT_ENV), os.environ.get(KEY_ENV)
    return (cert, key) if cert and key else None
