"""Preserve an existing PDF encryption envelope, including unknown passwords.

The original encryption dictionary and authenticated key are kept in memory.
This small adapter uses pypdf's pinned writer internals because re-encrypting
with only the opening password would silently change the other password.
Neither keys nor passwords are persisted in application settings.
"""
from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, ByteStringObject


class EncryptionEnvelope:
    def __init__(self, data: bytes, password: str = "") -> None:
        self.reader = PdfReader(BytesIO(data))
        if not self.reader.is_encrypted or not self.reader.decrypt(password):
            raise ValueError("Could not preserve the document's encryption.")

    def protect(self, plain: bytes) -> bytes:
        writer = PdfWriter(clone_from=PdfReader(BytesIO(plain)))
        writer._encryption = self.reader._encryption
        writer._ID = ArrayObject([
            ByteStringObject(value.original_bytes)
            for value in self.reader.trailer["/ID"]
        ])
        writer._encrypt_entry = self.reader.trailer["/Encrypt"].clone(writer)
        writer._add_object(writer._encrypt_entry)
        output = BytesIO()
        writer.write(output)
        return output.getvalue()
