"""Document health and asynchronous cryptographic signature validation."""
from functools import partial
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QDialogButtonBox
from app.state.document_job import DocumentJob
from app.security import digital_signatures


def _validate(doc, report, cancelled, *, data, password):
    return digital_signatures.validate_pdf(data, password=password)


class HealthController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._running = set()

    def validate(self, state=None, show=True):
        state = state or self.window.current_state()
        if not state or not state.is_open:
            return
        if not state.has_signatures:
            state.signature_status = "No digital signatures"
            if show:
                self.show()
            return
        if id(state) in self._running:
            return
        revision = state.revision
        # Unchanged source bytes are required to validate a signed revision.
        # After edits, validate the actual current export, not the old disk file.
        validating_file = not state.is_modified
        data = state.export_bytes() if state.is_modified else state._signed_original
        state.signature_status = "Validating…"
        self._running.add(id(state))
        job = DocumentJob(revision, None, None, partial(_validate, data=data, password=state.password), parent=self.window)
        self.window._jobs.append(job)
        def completed(rev, outcome):
            self._running.discard(id(state))
            self.window._jobs = [j for j in self.window._jobs if j is not job]
            if state.is_open and state.revision == rev:
                reports = outcome.payload if outcome.ok else []
                state.signature_reports = reports
                state.signature_revision = rev
                if validating_file and reports and not any(r["intact"] for r in reports):
                    # Every signature in the file is already broken (an
                    # edited copy, reopened): saving changes loses nothing.
                    state.signatures_invalidated = True
                if not outcome.ok:
                    state.signature_status = "Validation failed: " + outcome.message
                elif not reports:
                    state.signature_status = "No verifiable digital signatures found"
                elif not all(r["intact"] and r["valid"] and r.get("docmdp_ok", False) for r in reports):
                    state.signature_status = "Invalid signature or validation error"
                elif not all(r["trusted"] for r in reports):
                    state.signature_status = "Cryptographically intact; signer trust not established"
                else:
                    state.signature_status = "Cryptographically valid; trusted signer"
                self.window.status.update_document(self.window.current_state(), self.window.current_canvas())
                if show:
                    self.show()
            job.deleteLater()
        job.completed.connect(completed)
        job.start()

    def show(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Signatures & security")
        dialog.resize(570, 390)
        layout = QVBoxLayout(dialog)
        page = state.doc[state.current_page]
        text = page.get_text().strip()
        fields = sum(1 for p in state.doc for _ in p.widgets() or [])
        status = state.signature_status
        if state.has_signatures and getattr(state, "signature_revision", -1) != state.revision:
            status = "Validation required for the current document revision"
        # Signatures and protection first: they are what this dialog is named for.
        facts = [state.display_name, "Signatures: " + status]
        for report in getattr(state, "signature_reports", []):
            facts.append(f"{report['field']}: {report['signer']} — {report['summary']}")
        facts += [("Password protection configured for next save" if state.enc else
                   "Password removal pending" if state.remove_encryption else
                   "Password protection verified at open/save" if state.was_encrypted else "No password protection"),
                  f"{state.page_count} pages · {fields} form fields",
                  "Current page: selectable text present" if text else "Current page: no text layer; OCR may help",
                  "Unsaved changes" if state.is_modified else "Saved"]
        facts.append("Signature checks are offline. Online revocation and long-term validation are not established by this check.")
        label = QLabel("\n\n".join(facts))
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label, 1)
        for title, action in (("Validate signatures", lambda: self.validate(show=True)),
                              ("OCR", self.window.ocr_document), ("Fill form", self.window.form_commands.fill),
                              ("Properties", self.window.show_properties), ("Accessibility preflight", self.window.run_preflight)):
            button = QPushButton(title)
            def run(_=False, action=action):
                dialog.accept()
                action()
            button.clicked.connect(run)
            layout.addWidget(button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
