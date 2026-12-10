"""Focused interaction coverage for the reusable BMO home workspace."""
from __future__ import annotations

import os
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtWidgets import QApplication, QLabel

from app.ui.home_workspace import HomeWorkspace, pdf_paths_from_mime_data, resume_hint


class _RecentStore:
    """Small in-memory substitute for ``RecentFiles`` used by the widget."""

    def __init__(self, entries: list[dict]) -> None:
        self.entries = deepcopy(entries)

    def items(self) -> list[dict]:
        pinned = [entry for entry in self.entries if entry.get("pinned")]
        recent = [entry for entry in self.entries if not entry.get("pinned")]
        return deepcopy(pinned + recent)

    def toggle_pin(self, path: str) -> None:
        for entry in self.entries:
            if entry["path"] == path:
                entry["pinned"] = not entry.get("pinned", False)

    def remove(self, path: str) -> None:
        self.entries = [entry for entry in self.entries if entry["path"] != path]

    def clear(self) -> None:
        self.entries = [entry for entry in self.entries if entry.get("pinned")]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_home_workspace_exposes_open_new_recent_and_drop_intents(qapp):
    path = "C:/review/contract.pdf"
    store = _RecentStore([
        {
            "path": path,
            "pinned": True,
            "ts": 0,
            "view": {"page": 4, "zoom_mode": "fit_width"},
        }
    ])
    home = HomeWorkspace(recent_files=store)
    opened: list[str] = []
    dropped: list[list[str]] = []
    open_count: list[bool] = []
    new_count: list[bool] = []
    home.file_open_requested.connect(opened.append)
    home.files_dropped.connect(dropped.append)
    home.open_requested.connect(lambda: open_count.append(True))
    home.new_pdf_requested.connect(lambda: new_count.append(True))

    home.open_button.click()
    home.new_pdf_button.click()
    home._rows[0].open_button.click()
    home.drop_target.files_dropped.emit([path])

    labels = [label.text() for label in home._rows[0].findChildren(QLabel)]
    assert open_count == [True]
    assert new_count == [True]
    assert opened == [path]
    assert dropped == [[path]]
    assert any("Resume at page 5" in text and "Fit width" in text for text in labels)


def test_recent_actions_are_local_and_refresh_the_list(qapp):
    pinned_path = "C:/review/keep.pdf"
    recent_path = "C:/review/remove.pdf"
    store = _RecentStore([
        {"path": pinned_path, "pinned": True},
        {"path": recent_path, "pinned": False},
    ])
    home = HomeWorkspace(recent_files=store)
    changes: list[bool] = []
    home.recent_files_changed.connect(lambda: changes.append(True))

    recent_row = next(row for row in home._rows if row.path == recent_path)
    recent_row.pin_button.click()
    assert next(entry for entry in store.entries if entry["path"] == recent_path)["pinned"] is True

    recent_row = next(row for row in home._rows if row.path == recent_path)
    recent_row.pin_button.click()
    home._clear_button.click()

    assert [entry["path"] for entry in store.entries] == [pinned_path]
    assert len(changes) == 3
    assert [row.path for row in home._rows] == [pinned_path]


def test_pdf_drop_filter_and_resume_hint(tmp_path):
    pdf = tmp_path / "review.PDF"
    text = tmp_path / "notes.txt"
    mime = QMimeData()
    mime.setUrls([
        QUrl.fromLocalFile(str(pdf)),
        QUrl.fromLocalFile(str(text)),
        QUrl.fromLocalFile(str(pdf)),
    ])

    assert pdf_paths_from_mime_data(mime) == [str(pdf)]
    assert resume_hint({"view": {"page": 0, "zoom_mode": "custom", "zoom": 1.25}}) == (
        "Resume at page 1 · 125%"
    )
