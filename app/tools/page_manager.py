"""Page-level operations rebuilt from bentopdf, acting on the open document.

Every mutating function snapshots undo state (``begin_edit``) before changing
``state.doc`` and marks the document modified afterwards, so the whole set is
Ctrl+Z-able. Operations that yield *new* documents (extract / split) return
``fitz.Document`` objects and never touch the current document.
"""
from __future__ import annotations

from pathlib import Path

import fitz

from app.state.document_state import DocumentState
from app.utils.file_utils import unique_path


# --------------------------------------------------------------- mutating ops
def merge(state: DocumentState, other_path: str | Path, insert_at: int = -1) -> int:
    """Append/insert another PDF. ``insert_at`` is the destination page index
    to insert *before* (-1 = end). Returns the number of pages added."""
    other = fitz.open(str(other_path))
    if other.needs_pass:
        other.close()
        raise ValueError("The selected PDF is password protected.")
    added = other.page_count
    state.begin_edit()
    state.doc.insert_pdf(other, start_at=insert_at)
    other.close()
    state.mark_modified()
    return added


def delete_pages(state: DocumentState, indices: list[int]) -> None:
    keep = [i for i in range(state.page_count) if i not in set(indices)]
    if not keep:
        raise ValueError("A document must keep at least one page.")
    state.begin_edit()
    state.doc.select(keep)
    state.current_page = min(state.current_page, len(keep) - 1)
    state.mark_modified()


def replace_pages(state: DocumentState, targets: list[int], source: fitz.Document,
                  source_start: int = 0) -> int:
    """Replace the pages at *targets* (0-based, ascending, contiguous or not)
    with consecutive pages of *source* starting at *source_start*.

    Each target keeps its position. Returns the number of pages replaced.
    """
    targets = sorted(set(targets))
    if not targets:
        raise ValueError("Choose at least one page to replace.")
    if targets[0] < 0 or targets[-1] >= state.page_count:
        raise ValueError("Those pages are outside this document.")
    if source_start < 0 or source_start + len(targets) > source.page_count:
        raise ValueError(f"The other PDF has {source.page_count} page(s), which is not enough "
                         f"to replace {len(targets)} page(s) from page {source_start + 1}.")
    state.begin_edit()
    # From the last target down, so earlier positions do not shift.
    for offset, target in reversed(list(enumerate(targets))):
        state.doc.insert_pdf(source, from_page=source_start + offset,
                             to_page=source_start + offset, start_at=target + 1)
        state.doc.delete_page(target)
    state.mark_modified()
    return len(targets)


def format_page_range(pages) -> str:
    """[0, 1, 2, 4] -> "1-3, 5" (1-based, as people type ranges)."""
    numbers = sorted({int(p) + 1 for p in pages})
    parts, start = [], None
    for i, n in enumerate(numbers):
        if start is None:
            start = n
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            parts.append(str(start) if start == n else f"{start}-{n}")
            start = None
    return ", ".join(parts)


def reorder(state: DocumentState, order: list[int]) -> None:
    if sorted(order) != list(range(state.page_count)):
        raise ValueError("Invalid page order.")
    state.begin_edit()
    state.doc.select(order)
    state.mark_modified()


def move_page(state: DocumentState, index: int, new_pos: int) -> None:
    order = list(range(state.page_count))
    order.insert(max(0, min(new_pos, len(order) - 1)), order.pop(index))
    reorder(state, order)


def order_after_move(count: int, pages, gap: int) -> tuple[list[int], list[int]]:
    """Move *pages* (0-based) together into the gap before page index *gap*.

    ``gap`` counts gaps in the current order: 0 is before the first page and
    ``count`` after the last. The moved pages keep their relative order, as
    when thumbnails are dragged in Acrobat. Returns the new order (old indices
    in their new positions) and the new indices of the moved pages.
    """
    moving = sorted({p for p in pages if 0 <= p < count})
    gap = max(0, min(int(gap), count))
    rest = [p for p in range(count) if p not in set(moving)]
    insert_at = gap - sum(1 for p in moving if p < gap)
    order = rest[:insert_at] + moving + rest[insert_at:]
    return order, list(range(insert_at, insert_at + len(moving)))


def move_pages(state: DocumentState, pages, gap: int) -> list[int]:
    """Move *pages* into the gap before *gap*; one Undo step. Returns their new indices."""
    order, placed = order_after_move(state.page_count, pages, gap)
    if order != list(range(state.page_count)):
        reorder(state, order)
    return placed


def move_pages_to(state: DocumentState, pages, start: int) -> list[int]:
    """Move *pages* together so the first of them becomes page index *start*."""
    moving = set(pages)
    rest = [p for p in range(state.page_count) if p not in moving]
    start = max(0, min(int(start), len(rest)))
    gap = rest[start - 1] + 1 if start else 0
    return move_pages(state, pages, gap)


def rotate(state: DocumentState, indices: list[int], degrees: int,
           all_pages: bool = False) -> None:
    targets = range(state.page_count) if all_pages else indices
    state.begin_edit()
    for i in targets:
        page = state.doc[i]
        page.set_rotation((page.rotation + degrees) % 360)
    state.mark_modified()


def reverse(state: DocumentState) -> None:
    reorder(state, list(reversed(range(state.page_count))))


def insert_blank(state: DocumentState, after_index: int) -> None:
    ref = state.doc[after_index].rect
    state.begin_edit()
    state.doc.new_page(pno=after_index + 1, width=ref.width, height=ref.height)
    state.mark_modified()


def duplicate(state: DocumentState, indices: list[int]) -> None:
    state.begin_edit()
    # Insert from highest index down so earlier insertions don't shift targets.
    for idx in sorted(indices, reverse=True):
        tmp = fitz.open()
        tmp.insert_pdf(state.doc, from_page=idx, to_page=idx)
        state.doc.insert_pdf(tmp, start_at=idx + 1)
        tmp.close()
    state.mark_modified()


# ------------------------------------------------------------- producing ops
def extract(state: DocumentState, indices: list[int]) -> fitz.Document:
    """Return a new document containing only *indices* (in given order)."""
    out = fitz.open()
    for i in indices:
        out.insert_pdf(state.doc, from_page=i, to_page=i)
    return out


def split_ranges(state: DocumentState, ranges: list[tuple[int, int]]) -> list[fitz.Document]:
    """Return one new document per (start, end) inclusive 0-based range."""
    docs: list[fitz.Document] = []
    for start, end in ranges:
        out = fitz.open()
        out.insert_pdf(state.doc, from_page=start, to_page=end)
        docs.append(out)
    return docs


def split_at(state: DocumentState, page: int) -> list[fitz.Document]:
    """Split into two documents before *page* (1..n-1)."""
    if not 1 <= page < state.page_count:
        raise ValueError("Choose a page after the first page to split here.")
    return split_ranges(state, [(0, page - 1), (page, state.page_count - 1)])


def split_every(state: DocumentState) -> list[fitz.Document]:
    return split_ranges(state, [(i, i) for i in range(state.page_count)])


def save_split_documents(docs: list[fitz.Document], directory: str | Path,
                         base_name: str) -> list[Path]:
    """Save split documents with numbered suffixes; returns written paths."""
    directory = Path(directory)
    written: list[Path] = []
    width = max(2, len(str(len(docs))))
    for i, d in enumerate(docs, start=1):
        target = unique_path(directory / f"{base_name}_part{i:0{width}d}.pdf")
        d.save(str(target), garbage=3, deflate=True)
        d.close()
        written.append(target)
    return written
