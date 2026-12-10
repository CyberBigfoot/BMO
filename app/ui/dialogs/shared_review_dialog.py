"""Explicit shared-folder review and signature request coordination."""
from functools import partial
import json
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QLabel, QPushButton, QListWidget, QListWidgetItem, QTabWidget, QWidget,
    QInputDialog, QMessageBox, QFileDialog, QDialogButtonBox, QPlainTextEdit)
from app.state.document_state import DocumentState
from app.tools.shared_review import Project, receive_work
from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
from app.ui import messages
from app.utils.plain_errors import plain


def current_bytes(state):
    return state._signed_original if state.has_signatures and not state.is_modified else state.export_bytes()


class SharedReviewDialog(QDialog):
    def __init__(self, project, window):
        super().__init__(window)
        self.project, self.window = project, window
        self.setWindowTitle("Shared review — " + str(project.info["title"]))
        self.resize(900, 650)
        root = QVBoxLayout(self)
        note = QLabel("This folder stores shared documents, comments and signing records. Access is managed by your folder or sync service. "
                      "Reviewer names are self-reported. Invitations and reminders are drafts; BMO does not send them.")
        note.setWordWrap(True)
        root.addWidget(note)
        form = QFormLayout()
        self.author = QLineEdit()
        self.author.setAccessibleName("Your reviewer name")
        form.addRow("Your name", self.author)
        location = QLineEdit(str(project.folder))
        location.setReadOnly(True)
        form.addRow("Project folder", location)
        root.addLayout(form)
        tabs = QTabWidget()
        root.addWidget(tabs, 1)
        self.versions, version_layout = self._tab(tabs, "Versions")
        self.comments, comment_layout = self._tab(tabs, "Comments")
        self.requests, request_layout = self._tab(tabs, "Signature requests")
        self.versions.currentItemChanged.connect(lambda *a: self._comments())
        self._buttons(version_layout, [("Open selected version", self._open), ("Publish current document", self._publish)])
        self._buttons(comment_layout, [("Add comment", self._comment), ("Reply", lambda: self._comment(True)),
                                       ("Resolve / reopen", self._resolve), ("Export comments as XFDF", self._xfdf)])
        self._buttons(request_layout, [("New ordered request", self._request), ("Invitation draft", self._draft),
                                       ("Reminder draft", lambda: self._draft(True))])
        self._buttons(request_layout, [("Record signed return", self._receive), ("Export completion record", self._record)])
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(self.error)
        self._buttons(root, [("Refresh from folder", self._refresh)])
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._refresh()

        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _tab(self, tabs, name):
        body = QWidget()
        layout = QVBoxLayout(body)
        listing = QListWidget()
        listing.setAccessibleName(name)
        layout.addWidget(listing, 1)
        tabs.addTab(body, name)
        return listing, layout

    def _buttons(self, layout, entries):
        row = QHBoxLayout()
        for title, callback in entries:
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, f=callback: self._guard(f))
            row.addWidget(button)
        layout.addLayout(row)

    def _guard(self, function):
        try:
            function()
            self.error.setText("")
        except Exception as exc:
            self.error.setText(plain(exc, "Shared review"))

    @staticmethod
    def _selected(listing):
        item = listing.currentItem()
        if not item:
            raise ValueError("Select an item first.")
        return item.data(Qt.ItemDataRole.UserRole)

    @staticmethod
    def _item(listing, label, event):
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, event)
        listing.addItem(item)

    def _refresh(self):
        old = self.versions.currentItem()
        selected = old.data(Qt.ItemDataRole.UserRole)["id"] if old else None
        self.versions.clear()
        heads = {e["id"] for e in self.project.heads()}
        for number, event in enumerate(self.project.versions(), 1):
            self._item(self.versions, f"Version {number}{' · current branch' if event['id'] in heads else ''} · {event['author']} · {event['note']}", event)
            if event["id"] == selected:
                self.versions.setCurrentRow(self.versions.count()-1)
        if self.versions.currentRow() < 0:
            self.versions.setCurrentRow(self.versions.count()-1)
        self.requests.clear()
        for request in (e for e in self.project.events() if e["kind"] == "request"):
            _, receipts = self.project.request_state(request["id"])
            status = "Complete" if len(receipts) == len(request["signers"]) else f"Next: {request['signers'][len(receipts)]}"
            self._item(self.requests, f"{status} · {len(receipts)}/{len(request['signers'])} returns · {request['id'][:8]}", request)
        self._comments()
        if len(heads) > 1:
            self.error.setText("Concurrent document branches detected. Open and compare them before starting a reconciled project.")

    def _comments(self):
        self.comments.clear()
        if not self.versions.currentItem():
            return
        for event in self.project.comments(self._selected(self.versions)["id"]):
            self._item(self.comments, f"{'✓ ' if event['resolved'] else ''}{'Reply · ' if event.get('reply_to') else ''}"
                       f"Page {event['page']} · {event['author']}: {event['text']}", event)

    def _open(self):
        version = self._selected(self.versions)
        self.project.document(version)
        from app.state.document_state import PasswordRequired
        from app.ui.dialogs.password_dialog import PasswordDialog
        state = DocumentState()
        path = self.project.folder / "documents" / (version["sha256"] + ".pdf")
        try:
            state.open_path(path)
        except PasswordRequired:
            password = PasswordDialog.get_password(str(self.project.info["title"]), False, self)
            if password is None:
                return
            state.open_path(path, password)
        # Shared content-addressed versions must never be edited in place.
        state.path = None
        state.opened_sha256 = None
        self.window._add_tab(state)

    def _publish(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            raise ValueError("Open the document to publish first.")
        expected = self._selected(self.versions)["id"]
        note, ok = QInputDialog.getText(self, "Publish document version",
                                       "What changed in this version? Reviewers see this note:")
        if ok:
            self.project.publish(current_bytes(state), self.author.text(), expected=expected, note=note)
            self._refresh()

    def _comment(self, reply=False):
        version = self._selected(self.versions)
        target = self._selected(self.comments) if reply else None
        page, ok = QInputDialog.getInt(self, "Comment page", "Which page is your comment about?",
                                       target["page"] if target else 1, 1, 100000)
        if not ok:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Reply" if reply else "Add comment",
                                                 "Your reply:" if reply else "Your comment:")
        if ok:
            self.project.comment(version["id"], self.author.text(), page, text, target["id"] if target else None)
            self._comments()

    def _resolve(self):
        event = self._selected(self.comments)
        self.project.resolve(event["id"], self.author.text(), not event["resolved"])
        self._comments()

    def _xfdf(self):
        import xml.etree.ElementTree as ET
        from app.tools.xfdf import XFDF_NS
        version = self._selected(self.versions)
        root = ET.Element("xfdf", xmlns=XFDF_NS)
        annots = ET.SubElement(root, "annots")
        for comment in self.project.comments(version["id"]):
            element = ET.SubElement(annots, "text", page=str(comment["page"]-1), rect="18,18,36,36",
                                    title=comment["author"], name=comment["id"])
            ET.SubElement(element, "contents").text = ("[Resolved] " if comment["resolved"] else "") + comment["text"]
        path, _ = QFileDialog.getSaveFileName(self, "Export shared comments", "review.xfdf", "XFDF (*.xfdf)")
        if path:
            Path(path).write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))

    def _request(self):
        version = self._selected(self.versions)
        text, ok = QInputDialog.getMultiLineText(self, "Ordered signature request", "Signer names or email addresses, one per line, in order:")
        if ok:
            self.project.request_signatures(version["id"], self.author.text(), [s.strip() for s in text.splitlines() if s.strip()])
            self._refresh()

    def _draft(self, reminder=False):
        text = self.project.invitation(self._selected(self.requests)["id"], reminder=reminder)
        dialog = QDialog(self)
        dialog.setWindowTitle("Reminder draft" if reminder else "Invitation draft")
        dialog.resize(730, 460)
        layout = QVBoxLayout(dialog)
        body = QPlainTextEdit(text)
        layout.addWidget(body)
        copy = QPushButton("Copy draft")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(body.toPlainText()))
        layout.addWidget(copy)
        dialog.exec()

    def _receive(self):
        request = self._selected(self.requests)
        _, receipts = self.project.request_state(request["id"])
        if len(receipts) == len(request["signers"]):
            raise ValueError("This request is complete.")
        path, _ = QFileDialog.getOpenFileName(self, "Returned signed PDF", "", "PDF (*.pdf)")
        if not path:
            return
        data = Path(path).read_bytes()
        base = receipts[-1] if receipts else next(v for v in self.project.versions() if v["id"] == request["version"])
        preview = PdfPreviewDialog(self.project.document(base), data, "Review signer return",
            f"Expected signer: {request['signers'][len(receipts)]}. Review all pages and independently confirm the signer identity. "
            "Apply acknowledges that review and starts cryptographic checks. Certificate trust remains visible in the completion record.", self)
        if not preview.exec():
            return
        self.setEnabled(False)
        def done(revision, result):
            self.setEnabled(True)
            if result.ok:
                self._refresh()
            elif not result.cancelled:
                self.error.setText(plain(result.message, "Shared review"))
        self.window._run_job("Validate signer return", partial(receive_work, folder=str(self.project.folder),
            request_id=request["id"], data=data, author=self.author.text(), expected_order=len(receipts)), source=None, on_done=done)

    def _record(self):
        record = self.project.completion_record(self._selected(self.requests)["id"])
        path, _ = QFileDialog.getSaveFileName(self, "Export signing record", "signing-record.json", "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")


def open_review(window):
    try:
        choice, ok = QInputDialog.getItem(
            window, "Shared review",
            "Join a review someone shared with you, or start one for this document?",
            ["Open a project folder", "Create from current document"], 0, False)
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(window, "Choose project folder" if choice.startswith("Open") else "Choose a parent folder for the shared project")
        if not folder:
            return
        if choice.startswith("Open"):
            project = Project(folder)
        else:
            state = window.current_state()
            if not state or not state.is_open:
                raise ValueError("Open a document before creating its review project.")
            author, ok = QInputDialog.getText(window, "Create shared review",
                                              "Your name, shown next to your comments:")
            if not ok:
                return
            project = Project.create(folder, state.display_name, current_bytes(state), author)
        SharedReviewDialog(project, window).exec()
    except Exception as exc:
        messages.report(window, "Shared review", "", exc)
