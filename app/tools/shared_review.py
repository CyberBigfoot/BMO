"""Folder-based review with immutable versions and append-only events.

The chosen folder supplies transport and access control (SMB or a user's sync
client). This is coordination, not an authenticated hosted signing service.
"""
from __future__ import annotations
import hashlib
import io
import json
import os
from pathlib import Path
import re
import time
import uuid
import fitz


class ReviewConflict(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32,64}", value):
        raise ValueError("Invalid review identifier.")
    return value


def _atomic(path, data):
    temporary = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Unique event names and content-addressed blob names avoid overwrites.
        if path.exists():
            if path.read_bytes() != data:
                raise ReviewConflict("A review file already exists with different contents.")
        else:
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class Project:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        self.info = json.loads((self.folder / "project.json").read_text(encoding="utf-8"))
        if self.info.get("format") != "BMO review 1":
            raise ValueError("This folder is not a supported BMO review project.")
        _id(self.info["id"])

    @classmethod
    def create(cls, parent, title, data, author):
        folder = Path(parent).resolve() / ("BMO-review-" + uuid.uuid4().hex[:12])
        folder.mkdir()
        (folder / "documents").mkdir()
        (folder / "events").mkdir()
        info = {"format": "BMO review 1", "id": uuid.uuid4().hex, "title": title,
                "created": time.time()}
        _atomic(folder / "project.json", json.dumps(info, ensure_ascii=False).encode("utf-8"))
        project = cls(folder)
        project.publish(data, author, expected=None, note="Initial version")
        return project

    def events(self):
        files = list((self.folder / "events").glob("*.json"))
        if len(files) > 10000:
            raise ValueError("This project exceeds the 10,000-event display limit.")
        events = []
        for path in files:
            if path.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("A review event exceeds the size limit.")
            event = json.loads(path.read_text(encoding="utf-8"))
            if event.get("project") != self.info["id"] or event.get("id") != path.stem:
                raise ValueError("A review event has an invalid project or file identity.")
            _id(event["id"])
            events.append(event)
        return sorted(events, key=lambda e: (float(e["time"]), e["id"]))

    def _event(self, kind, author, **values):
        if not author.strip() or len(author) > 200:
            raise ValueError("Enter a reviewer name of 1–200 characters.")
        event = {"id": uuid.uuid4().hex, "project": self.info["id"], "time": time.time(),
                 "kind": kind, "author": author.strip(), **values}
        _atomic(self.folder / "events" / (event["id"] + ".json"),
                json.dumps(event, ensure_ascii=False, indent=2).encode("utf-8"))
        return event

    def versions(self):
        return [e for e in self.events() if e["kind"] == "version"]

    def heads(self):
        versions = self.versions()
        parents = {v["parent"] for v in versions if v.get("parent")}
        return [v for v in versions if v["id"] not in parents]

    def head(self):
        heads = self.heads()
        if len(heads) > 1:
            raise ReviewConflict("Concurrent versions were published. Compare the branches and create a new project from the chosen result.")
        return heads[0] if heads else None

    def document(self, version):
        data = (self.folder / "documents" / (_id(version["sha256"]) + ".pdf")).read_bytes()
        if digest(data) != version["sha256"]:
            raise ValueError("A shared document failed its integrity check. Wait for sync or restore a valid copy.")
        return data

    def publish(self, data, author, *, expected, note=""):
        current = self.head()
        if (current["id"] if current else None) != expected:
            raise ReviewConflict("A new version arrived. Refresh and review it before publishing.")
        with fitz.open(stream=data, filetype="pdf") as doc:
            if len(doc) < 1:
                raise ValueError("Publish a PDF with at least one page.")
        sha = digest(data)
        _atomic(self.folder / "documents" / (sha + ".pdf"), data)
        return self._event("version", author, parent=expected, sha256=sha, note=note[:4000])

    def comment(self, version_id, author, page, text, reply_to=None):
        version = next((v for v in self.versions() if v["id"] == version_id), None)
        if not version or not text.strip() or len(text) > 10000:
            raise ValueError("Choose a version and enter a comment of 1–10,000 characters.")
        with fitz.open(stream=self.document(version), filetype="pdf") as doc:
            if not 1 <= page <= len(doc):
                raise ValueError("The comment page is outside this version.")
        if reply_to and not any(e["id"] == reply_to and e["kind"] == "comment" and e["version"] == version_id for e in self.events()):
            raise ValueError("Choose a comment on this version to reply to.")
        return self._event("comment", author, version=version_id, page=page, text=text.strip(), reply_to=reply_to)

    def resolve(self, comment_id, author, resolved):
        if not any(e["kind"] == "comment" and e["id"] == comment_id for e in self.events()):
            raise ValueError("Comment not found.")
        return self._event("resolution", author, comment=comment_id, resolved=bool(resolved))

    def comments(self, version_id):
        events = self.events()
        states = {e["comment"]: e["resolved"] for e in events if e["kind"] == "resolution"}
        return [{**e, "resolved": states.get(e["id"], False)} for e in events
                if e["kind"] == "comment" and e["version"] == version_id]

    def request_signatures(self, version_id, author, signers):
        if not 1 <= len(signers) <= 20 or any(not s.strip() or len(s) > 200 for s in signers):
            raise ValueError("Enter 1–20 signer names or email addresses in signing order.")
        if not any(v["id"] == version_id for v in self.versions()):
            raise ValueError("Document version not found.")
        return self._event("request", author, version=version_id, signers=[s.strip() for s in signers])

    def request_state(self, request_id):
        events = self.events()
        request = next((e for e in events if e["id"] == request_id and e["kind"] == "request"), None)
        if not request:
            raise ValueError("Signing request not found.")
        receipts = [e for e in events if e["kind"] == "receipt" and e["request"] == request_id]
        orders = [e["order"] for e in receipts]
        if len(set(orders)) != len(orders) or sorted(orders) != list(range(len(orders))):
            raise ReviewConflict("Conflicting signing receipts require manual reconciliation.")
        return request, sorted(receipts, key=lambda e: e["order"])

    def invitation(self, request_id, *, reminder=False):
        request, receipts = self.request_state(request_id)
        order = len(receipts)
        if order >= len(request["signers"]):
            raise ValueError("This signing request is complete.")
        sha = receipts[-1]["sha256"] if receipts else next(v["sha256"] for v in self.versions() if v["id"] == request["version"])
        return (f"{'Reminder: ' if reminder else ''}Signature requested: {self.info['title']}\n\n"
                f"To: {request['signers'][order]}\nSigner {order+1} of {len(request['signers'])}\n"
                f"Project: {self.folder}\nDocument: {self.folder / 'documents' / (sha+'.pdf')}\n"
                f"SHA-256: {sha}\nRequest: {request_id}\n\n"
                "Please sign this exact PDF with a certificate and return the signed PDF to the coordinator. "
                "The coordinator must verify your identity and certificate through a trusted channel.\n")

    def receive(self, request_id, data, author, *, expected_order):
        """Record a verified incremental signature return; identity is separately reviewed."""
        from app.security.digital_signatures import validate_pdf
        from pyhanko.pdf_utils.reader import PdfFileReader
        request, receipts = self.request_state(request_id)
        if len(receipts) != expected_order or expected_order >= len(request["signers"]):
            raise ReviewConflict("The signing order changed. Refresh the request before recording a return.")
        base = receipts[-1] if receipts else next(v for v in self.versions() if v["id"] == request["version"])
        previous = self.document(base)
        if not data.startswith(previous) or len(data) == len(previous):
            raise ValueError("The returned PDF must append a signature to the exact requested version.")
        before = PdfFileReader(io.BytesIO(previous))
        after = PdfFileReader(io.BytesIO(data))
        old_names = {s.field_name for s in before.embedded_signatures}
        new = [s for s in after.embedded_signatures if s.field_name not in old_names]
        if len(new) != 1:
            raise ValueError("Record exactly one new certificate signature per signer return.")
        reports = validate_pdf(data)
        if not reports or not all(r["intact"] and r["valid"] and r.get("docmdp_ok", False) for r in reports):
            raise ValueError("Signature integrity or permitted-change validation failed.")
        latest = next(r for r in reports if r["field"] == new[0].field_name)
        if latest.get("coverage") != "ENTIRE_FILE":
            raise ValueError("The new signature must cover the complete returned file.")
        sha = digest(data)
        _atomic(self.folder / "documents" / (sha + ".pdf"), data)
        # Check again after validation, which may take several seconds.
        if len(self.request_state(request_id)[1]) != expected_order:
            raise ReviewConflict("Another coordinator recorded a return while validation ran.")
        return self._event("receipt", author, request=request_id, order=expected_order, sha256=sha,
            parent_sha256=base["sha256"], expected_signer=request["signers"][expected_order],
            validation=reports, identity="Coordinator acknowledged identity separately; not verified by BMO")

    def completion_record(self, request_id):
        request, receipts = self.request_state(request_id)
        return {"format": "BMO signing coordination record 1", "project": self.info,
                "request": request, "receipts": receipts,
                "complete": len(receipts) == len(request["signers"]),
                "limitations": "Folder access and identities are externally managed. Event files are not a trusted timestamped audit trail. Certificate trust and revocation require separate review."}


def receive_work(doc, report, cancelled, *, folder, request_id, data, author, expected_order):
    report(0, 0, "Checking the returned signature and document version")
    return Project(folder).receive(request_id, data, author, expected_order=expected_order)
