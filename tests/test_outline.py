"""Outline (TOC) editing (app.tools.outline)."""
from __future__ import annotations

from app.tools import outline as outline_tool

TOC = [[1, "Chapter 1", 1], [2, "Section 1.1", 2], [1, "Chapter 2", 3]]


def test_set_get_roundtrip(make_state):
    state = make_state()
    outline_tool.set_entries(state, TOC)
    assert outline_tool.get_entries(state) == TOC
    assert state.is_modified


def test_normalize_repairs_hierarchy_jump():
    fixed = outline_tool.normalize([[1, "A", 1], [3, "B", 2]], page_count=3)
    assert fixed == [[1, "A", 1], [2, "B", 2]]


def test_normalize_first_entry_level_and_pages():
    fixed = outline_tool.normalize([[2, "  ", 99], [1, "B", 0]], page_count=3)
    assert fixed[0] == [1, "(untitled)", 3]   # level forced to 1, page clamped
    assert fixed[1] == [1, "B", 1]


def test_undo_restores_previous_toc(make_state):
    state = make_state()
    outline_tool.set_entries(state, TOC)
    outline_tool.set_entries(state, [[1, "Only", 1]])
    assert state.undo()
    assert outline_tool.get_entries(state) == TOC


def test_clear_outline(make_state):
    state = make_state()
    outline_tool.set_entries(state, TOC)
    outline_tool.set_entries(state, [])
    assert outline_tool.get_entries(state) == []


def test_persists_through_save(make_state, tmp_path):
    state = make_state()
    outline_tool.set_entries(state, TOC)
    target = tmp_path / "with_toc.pdf"
    state.save(target)
    assert outline_tool.get_entries(state) == TOC
