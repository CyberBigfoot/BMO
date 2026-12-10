"""PKI signing/validation round-trip with a self-signed identity."""
from __future__ import annotations

import pytest

from app.security import digital_signatures as ds

pytestmark = pytest.mark.skipif(not ds.is_available(),
                                reason="pyhanko not installed")


@pytest.fixture(scope="module")
def identity(tmp_path_factory):
    path = tmp_path_factory.mktemp("certs") / "id.pfx"
    ds.create_self_signed_pfx(path, "BMO Test Signer", "secret",
                              organization="BMO")
    return path


@pytest.fixture(scope="module")
def trust_root(tmp_path_factory, identity):
    pem = tmp_path_factory.mktemp("certs2") / "signer.pem"
    ds.export_certificate(identity, "secret", pem)
    return pem


def test_sign_and_validate(make_pdf, tmp_path, identity, trust_root):
    src = make_pdf()
    signed = tmp_path / "signed.pdf"
    field = ds.sign_pdf(src, signed, identity, "secret",
                        reason="Approval", location="Testville")
    assert field == "BMO-Signature-1"

    reports = ds.validate_pdf(signed, extra_trust_roots=[trust_root])
    assert len(reports) == 1
    r = reports[0]
    assert r["field"] == "BMO-Signature-1"
    assert r["intact"] and r["valid"] and r["trusted"]
    assert "BMO Test Signer" in r["signer"]


def test_untrusted_without_root(make_pdf, tmp_path, identity):
    src = make_pdf()
    signed = tmp_path / "signed.pdf"
    ds.sign_pdf(src, signed, identity, "secret")
    r = ds.validate_pdf(signed)[0]
    assert r["intact"] and r["valid"]
    assert not r["trusted"]          # self-signed, no trust root supplied


def test_tamper_detected(make_pdf, tmp_path, identity, trust_root):
    src = make_pdf()
    signed = tmp_path / "signed.pdf"
    ds.sign_pdf(src, signed, identity, "secret")
    # Corrupt a byte inside a content stream (covered by the signature's
    # ByteRange) without changing the file length.
    data = bytearray(signed.read_bytes())
    pos = data.find(b"stream")
    assert pos > 0
    data[pos + 10] ^= 0xFF
    signed.write_bytes(bytes(data))
    r = ds.validate_pdf(signed, extra_trust_roots=[trust_root])[0]
    assert not (r["intact"] and r["valid"] and r["trusted"])


def test_second_signature_gets_next_field(make_pdf, tmp_path, identity):
    src = make_pdf()
    s1, s2 = tmp_path / "s1.pdf", tmp_path / "s2.pdf"
    ds.sign_pdf(src, s1, identity, "secret")
    field = ds.sign_pdf(s1, s2, identity, "secret")
    assert field == "BMO-Signature-2"
    assert len(ds.validate_pdf(s2)) == 2


def test_wrong_password_raises(make_pdf, tmp_path, identity):
    with pytest.raises(Exception):
        ds.sign_pdf(make_pdf(), tmp_path / "x.pdf", identity, "wrong-pass")
