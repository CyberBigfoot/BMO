"""Cryptographic (PKI) digital signatures — signing and validation via pyHanko.

Complements the *visual* signatures in :mod:`app.security.signatures`: these are
real PDF digital signatures (PKCS#7/PAdES) that Adobe & co. show in their
signature panel with a trust verdict.

- :func:`sign_pdf` appends an incremental signature using a PKCS#12 (.pfx/.p12)
  credential, so prior signatures stay valid.
- :func:`validate_pdf` reports, per signature: intact (document unchanged since
  signing), valid (cryptographically sound) and trusted (chains to a trust
  root — the system store by default, or explicitly provided roots).
- :func:`create_self_signed_pfx` mints a self-signed signing identity so users
  without a CA-issued certificate can still sign (readers will mark it
  untrusted until the certificate is added to their trust list — that is how
  self-signed identities work everywhere).
"""
from __future__ import annotations

import datetime
import io
from pathlib import Path
from typing import Any


def is_available() -> bool:
    try:
        import pyhanko  # noqa: F401
        return True
    except ImportError:
        return False


def unavailable_message() -> str:
    return ("Digital signature support needs the 'pyhanko' package "
            "(pip install pyhanko).")


# -------------------------------------------------------------------- signing
def sign_pdf(src: str | Path, dst: str | Path, pfx_path: str | Path,
             passphrase: str = "", *, field_name: str | None = None,
             reason: str = "", location: str = "") -> str:
    """Sign *src* into *dst* with the PKCS#12 credential. Returns the name of
    the signature field that was created/filled."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    signer = signers.SimpleSigner.load_pkcs12(
        str(pfx_path), passphrase=passphrase.encode() if passphrase else None)
    if signer is None:
        raise ValueError("Could not load the certificate — wrong password, "
                         "or the file has no private key.")

    src, dst = Path(src), Path(dst)
    with open(src, "rb") as inf:
        writer = IncrementalPdfFileWriter(inf)
        if not field_name:
            field_name = _next_field_name(src)
        meta = signers.PdfSignatureMetadata(
            field_name=field_name,
            reason=reason or None,
            location=location or None,
        )
        with open(dst, "wb") as outf:
            signers.sign_pdf(writer, meta, signer=signer, output=outf)
    return field_name


def _next_field_name(path: Path) -> str:
    """A signature field name that does not collide with existing ones."""
    existing: set[str] = set()
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        with open(path, "rb") as fh:
            reader = PdfFileReader(fh)
            existing = {s.field_name for s in reader.embedded_signatures}
    except Exception:
        pass
    n = 1
    while f"BMO-Signature-{n}" in existing:
        n += 1
    return f"BMO-Signature-{n}"


# ----------------------------------------------------------------- validation
def validate_pdf(path: str | Path,
                 extra_trust_roots: list[str | Path] | None = None,
                 *, password: str | None = None) -> list[dict[str, Any]]:
    """Validate every digital signature in *path*.

    Returns one dict per signature with ``field``, ``signer``, ``signed_at``,
    ``intact``, ``valid``, ``trusted`` and a human ``summary``. Empty list =
    no digital signatures present.
    """
    from pyhanko.keys import load_cert_from_pemder
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    roots = [load_cert_from_pemder(str(p)) for p in (extra_trust_roots or [])]
    # No explicit roots → certvalidator falls back to the system trust store.
    vc = ValidationContext(extra_trust_roots=roots, allow_fetching=False)

    reports: list[dict[str, Any]] = []
    with (io.BytesIO(path) if isinstance(path, bytes) else open(path, "rb")) as fh:
        reader = PdfFileReader(fh)
        if reader.encrypted:
            reader.decrypt(password or "")
        for sig in reader.embedded_signatures:
            entry: dict[str, Any] = {
                "field": sig.field_name, "signer": "", "signed_at": "",
                "intact": False, "valid": False, "trusted": False,
                "summary": "",
            }
            try:
                status = validate_pdf_signature(sig, signer_validation_context=vc)
                entry["intact"] = bool(status.intact)
                entry["valid"] = bool(status.valid)
                entry["trusted"] = bool(status.trusted)
                entry["docmdp_ok"] = bool(status.docmdp_ok)
                entry["coverage"] = status.coverage.name if status.coverage else "UNKNOWN"
                entry["modification_level"] = status.modification_level.name if status.modification_level else "NONE"
                cert = status.signing_cert
                if cert is not None:
                    entry["signer"] = cert.subject.human_friendly
                dt = getattr(status, "signer_reported_dt", None)
                if dt:
                    entry["signed_at"] = dt.strftime("%Y-%m-%d %H:%M")
                entry["summary"] = status.summary()
            except Exception as exc:
                entry["summary"] = f"Validation error: {exc}"
            reports.append(entry)
    return reports


# ------------------------------------------------------ self-signed identity
def create_self_signed_pfx(target: str | Path, common_name: str,
                           passphrase: str, *, organization: str = "",
                           days: int = 1095) -> Path:
    """Create a self-signed signing identity as a password-protected .pfx."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, common_name or "BMO User")]
    if organization:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization))
    name = x509.Name(attrs)
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None),
                       critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=True,
            key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=False, crl_sign=False,
            encipher_only=False, decipher_only=False), critical=True)
        .sign(key, hashes.SHA256())
    )
    data = pkcs12.serialize_key_and_certificates(
        name=(common_name or "BMO User").encode(),
        key=key, cert=cert, cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(
            passphrase.encode()) if passphrase
        else serialization.NoEncryption(),
    )
    target = Path(target)
    target.write_bytes(data)
    return target


def export_certificate(pfx_path: str | Path, passphrase: str,
                       target: str | Path) -> Path:
    """Export the public certificate (PEM) from a .pfx, e.g. to hand to peers
    who want to trust a self-signed identity."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    data = Path(pfx_path).read_bytes()
    _key, cert, _extra = pkcs12.load_key_and_certificates(
        data, passphrase.encode() if passphrase else None)
    if cert is None:
        raise ValueError("No certificate found in the file.")
    target = Path(target)
    target.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return target
