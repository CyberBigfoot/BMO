"""Recent-files list: pinning survives re-adds, and per-file view state
(reading position) is stored and preserved."""
from __future__ import annotations

import pytest

from app.state import recent_files as rf_mod
from app.state.recent_files import RecentFiles


class _StubSettings:
    def get(self, key, default=None):
        return {"recent_files_count": 10}.get(key, default)


@pytest.fixture
def recents(tmp_path, monkeypatch):
    monkeypatch.setattr(rf_mod, "recent_file", lambda: tmp_path / "recent.json")
    monkeypatch.setattr(rf_mod, "get_settings", lambda: _StubSettings())
    return RecentFiles()


def test_add_and_reload(recents, tmp_path, monkeypatch):
    recents.add("C:/docs/a.pdf")
    recents.add("C:/docs/b.pdf", encrypted=True)
    fresh = RecentFiles()
    items = fresh.items()
    assert [i["path"] for i in items] == ["C:/docs/b.pdf", "C:/docs/a.pdf"]
    assert items[0]["encrypted"] is True


def test_view_state_round_trip(recents):
    recents.add("C:/docs/a.pdf")
    assert recents.view_state("C:/docs/a.pdf") is None
    view = {"page": 41, "zoom_mode": "custom", "zoom": 1.5, "view_mode": "single"}
    recents.set_view_state("C:/docs/a.pdf", view)
    assert recents.view_state("C:/docs/a.pdf") == view


def test_view_state_survives_readding(recents):
    recents.add("C:/docs/a.pdf")
    recents.set_view_state("C:/docs/a.pdf", {"page": 7})
    recents.add("C:/docs/a.pdf")          # reopened later
    assert recents.view_state("C:/docs/a.pdf") == {"page": 7}


def test_view_state_unknown_path_is_noop(recents):
    recents.set_view_state("C:/docs/nope.pdf", {"page": 3})
    assert recents.view_state("C:/docs/nope.pdf") is None


def test_pin_survives_readding(recents):
    recents.add("C:/docs/a.pdf")
    recents.toggle_pin("C:/docs/a.pdf")
    recents.add("C:/docs/a.pdf")
    assert recents.items()[0]["pinned"] is True
