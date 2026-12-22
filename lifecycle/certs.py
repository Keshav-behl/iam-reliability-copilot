"""Issue and renew the TLS certificate from a local test certificate authority."""

import datetime as dt
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app import config


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _pem_key(key) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _write(path, content: bytes) -> None:
    """Replace a file in one step so nothing can read it half-written."""
    temporary = path.with_suffix(path.suffix + ".new")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def create_ca() -> None:
    config.CERTS.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    usage = x509.KeyUsage(
        digital_signature=True, key_cert_sign=True, crl_sign=True,
        content_commitment=False, key_encipherment=False, data_encipherment=False,
        key_agreement=False, encipher_only=False, decipher_only=False,
    )  # fmt: skip
    certificate = (
        x509.CertificateBuilder()
        .subject_name(_name("Test CA"))
        .issuer_name(_name("Test CA"))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=30))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(usage, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write(config.CERTS / "ca.key", _pem_key(key))
    _write(config.CERTS / "ca.crt", certificate.public_bytes(serialization.Encoding.PEM))


def issue_server_certificate(valid_hours: float = 24 * 30) -> int:
    """Write a new certificate for localhost. A negative duration makes an expired one."""
    ca_key = serialization.load_pem_private_key((config.CERTS / "ca.key").read_bytes(), None)
    ca = x509.load_pem_x509_certificate((config.CERTS / "ca.crt").read_bytes())
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(_name("localhost"))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=10))
        .not_valid_after(now + dt.timedelta(hours=valid_hours))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    _write(config.CERTS / "server.key", _pem_key(key))
    _write(config.CERTS / "server.crt", certificate.public_bytes(serialization.Encoding.PEM))
    return certificate.serial_number


def reload_gateway() -> None:
    from app import stack

    stack.compose("exec", "-T", "nginx", "nginx", "-t")
    stack.compose("exec", "-T", "nginx", "nginx", "-s", "reload")


def renew() -> None:
    """Issue a new certificate and load it without dropping connections. Undo on failure."""
    paths = [config.CERTS / "server.key", config.CERTS / "server.crt"]
    previous = [path.read_bytes() for path in paths]
    issue_server_certificate()
    try:
        reload_gateway()
    except Exception:
        for path, content in zip(paths, previous):
            _write(path, content)
        raise
