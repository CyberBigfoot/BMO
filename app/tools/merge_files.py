"""Combine PDFs, Word documents and pictures into a single PDF.

:mod:`app.tools.page_manager` already merges one PDF into the *open* document.
This module answers a different question: given a pile of loose files — some
PDFs, some ``.docx``, some photos — produce one PDF, in the order given, with
no document open at all. That makes it the engine behind the Windows Explorer
"Merge into PDF with BMO" verb as well as the in-app Merge Files dialog.

Only the conversion is new; the two hard parts already exist and are reused:
:mod:`app.tools.docx_import` for Word (Word → LibreOffice → built-in, best
first) and :mod:`app.tools.image_pdf` for pictures.

Two deliberate behaviours:

* **A bad file never sinks the batch.** A password-protected PDF or a photo the
  decoder chokes on is recorded in :attr:`MergeResult.skipped` with a reason and
  the rest still merges — but the caller is expected to *show* that list, since
  silently dropping a page the user selected would be worse than failing.
* **Bookmarks are built as you go.** Each source becomes a top-level outline
  entry with its own bookmarks nested underneath, so a 200-page merge is still
  navigable.

There is no Qt import here, so batch jobs and the command line can use it too.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import fitz

from app.tools import docx_import, image_pdf

# progress(done, total, label) -> True when the user asked to cancel. Same
# contract as app/tools/batch.py and app/tools/ocr.py.
ProgressFn = Callable[[int, int, str], bool]

PDF_SUFFIXES = frozenset({".pdf"})
WORD_SUFFIXES = frozenset({".docx", ".doc"})
IMAGE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".tif", ".tiff", ".webp",
})

KIND_LABELS = {"pdf": "PDF", "word": "Word document", "image": "Picture"}

# Explorer's file-type filter for the Add Files… button, kept next to the
# suffix sets so the two can't drift apart.
FILE_FILTER = (
    "All supported files (*.pdf *.docx *.doc *.png *.jpg *.jpeg *.jfif *.bmp "
    "*.gif *.tif *.tiff *.webp);;"
    "PDF documents (*.pdf);;"
    "Word documents (*.docx *.doc);;"
    "Pictures (*.png *.jpg *.jpeg *.jfif *.bmp *.gif *.tif *.tiff *.webp);;"
    "All files (*.*)"
)


class MergeCancelled(Exception):
    """Raised out of :func:`merge_to_pdf` when the progress callback said stop."""


@dataclass(frozen=True)
class SkippedFile:
    """One file that couldn't be merged, and why."""

    path: Path
    reason: str


@dataclass
class MergeResult:
    """Outcome of one merge."""

    output: Path | None = None
    data: bytes | None = None
    page_count: int = 0
    merged: tuple[Path, ...] = ()
    skipped: tuple[SkippedFile, ...] = ()
    # Which docx engine each converted Word file actually used, so the UI can
    # warn when it landed on the approximate built-in renderer.
    word_engines: tuple[str, ...] = ()

    @property
    def used_builtin_word(self) -> bool:
        return "builtin" in self.word_engines


def kind_of(path: str | Path) -> str | None:
    """``"pdf"`` / ``"word"`` / ``"image"``, or ``None`` if unsupported."""
    suffix = Path(path).suffix.lower()
    if suffix in PDF_SUFFIXES:
        return "pdf"
    if suffix in WORD_SUFFIXES:
        return "word"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    return None


def is_supported(path: str | Path) -> bool:
    return kind_of(path) is not None


def supported_suffixes() -> frozenset[str]:
    return PDF_SUFFIXES | WORD_SUFFIXES | IMAGE_SUFFIXES


def describe(path: str | Path) -> str:
    """Human label for a file's type, e.g. ``"Word document"``."""
    return KIND_LABELS.get(kind_of(path) or "", "Unsupported file")


def filter_supported(paths: Iterable[str | Path]) -> list[Path]:
    """Supported files only, de-duplicated, order preserved."""
    seen: set[Path] = set()
    out: list[Path] = []
    for value in paths:
        path = Path(value)
        if not is_supported(path):
            continue
        try:
            key = path.resolve()
        except OSError:
            key = path
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


# --------------------------------------------------------------- conversion
def open_merge_source(path: Path, kind: str, tmp_dir: Path, index: int,
                      image_page_size: str) -> tuple[fitz.Document, str | None]:
    """Open *path* as a PDF, converting first when it isn't one already.

    Returns the document and, for Word files, the engine key that produced it.
    """
    if kind == "pdf":
        doc = fitz.open(str(path))
        if doc.needs_pass:
            doc.close()
            raise ValueError("password protected")
        return doc, None

    if kind == "image":
        data = image_pdf.image_pdf_bytes([path], page_size=image_page_size)
        return fitz.open(stream=data, filetype="pdf"), None

    # Word. .doc is only readable by Word or LibreOffice — python-docx can't
    # open the legacy binary format, so say so rather than fail obscurely.
    if path.suffix.lower() == ".doc" and docx_import.best_engine() == "builtin":
        raise ValueError(
            "legacy .doc needs Microsoft Word or LibreOffice installed")
    target = tmp_dir / f"{index:04d}-{path.stem}.pdf"
    engine = docx_import.convert_to_pdf(path, target)
    return fitz.open(str(target)), engine


def _append_bookmarks(toc: list[list], source: fitz.Document, title: str,
                      start_page: int) -> None:
    """Add *source*'s outline under a level-1 entry named *title*.

    ``set_toc`` rejects a level that jumps by more than one, so nested levels
    are clamped as they're copied — a malformed outline in one input must not
    cost the whole merge its bookmarks.
    """
    toc.append([1, title, start_page + 1])
    previous = 1
    try:
        source_toc = source.get_toc(simple=True)
    except Exception:
        return
    for entry in source_toc:
        try:
            level, label, page = int(entry[0]), str(entry[1]), int(entry[2])
        except (IndexError, TypeError, ValueError):
            continue
        if page < 1:
            continue
        level = max(2, min(level + 1, previous + 1))
        toc.append([level, label, start_page + page])
        previous = level


# -------------------------------------------------------------------- driver
def merge_to_pdf(
    paths: Sequence[str | Path],
    out_path: str | Path | None = None,
    *,
    image_page_size: str = "auto",
    bookmarks: bool = True,
    progress: ProgressFn | None = None,
) -> MergeResult:
    """Merge *paths* into one PDF, in the order given.

    Writes to *out_path* when supplied, otherwise returns the PDF in
    :attr:`MergeResult.data`. ``image_page_size`` is passed through to
    :func:`app.tools.image_pdf.image_pdf_bytes` — ``"auto"`` sizes each page to
    its picture, ``"letter"`` / ``"a4"`` fit pictures onto fixed paper.

    Raises ``ValueError`` when nothing usable was supplied, ``RuntimeError``
    when every file failed (with the per-file reasons in the message), and
    :class:`MergeCancelled` when *progress* asked to stop. A partial success
    returns normally; check :attr:`MergeResult.skipped`.
    """
    sources = filter_supported(paths)
    if not sources:
        raise ValueError(
            "Choose at least one PDF, Word document or picture to merge.")

    resolved_out: Path | None = None
    if out_path is not None:
        resolved_out = Path(out_path)
        # Reading a file while writing over it truncates the input mid-merge.
        for source in sources:
            if _same_file(source, resolved_out):
                raise ValueError(
                    "The merged PDF would overwrite one of the files being "
                    "merged. Choose a different name.")

    merged: list[Path] = []
    skipped: list[SkippedFile] = []
    engines: list[str] = []
    toc: list[list] = []
    total = len(sources)

    out_doc = fitz.open()
    tmp_root = tempfile.TemporaryDirectory(prefix="bmo-merge-")
    tmp_dir = Path(tmp_root.name)
    try:
        for index, source in enumerate(sources):
            if progress is not None and progress(index, total, f"Adding {source.name}…"):
                raise MergeCancelled()
            kind = kind_of(source) or "pdf"
            piece: fitz.Document | None = None
            try:
                if not source.exists():
                    raise ValueError("file not found")
                piece, engine = open_merge_source(source, kind, tmp_dir, index,
                                                  image_page_size)
                if piece.page_count == 0:
                    raise ValueError("no pages")
                start = out_doc.page_count
                out_doc.insert_pdf(piece)
                if bookmarks:
                    _append_bookmarks(toc, piece, source.stem, start)
                merged.append(source)
                if engine:
                    engines.append(engine)
            except MergeCancelled:
                raise
            except Exception as exc:
                skipped.append(SkippedFile(source, _reason(exc)))
            finally:
                if piece is not None:
                    try:
                        piece.close()
                    except Exception:
                        pass

        if not merged:
            detail = "\n".join(f"• {s.path.name} — {s.reason}" for s in skipped)
            raise RuntimeError("None of the files could be merged.\n\n" + detail)

        if bookmarks and toc:
            try:
                out_doc.set_toc(toc)
            except Exception:
                pass  # bookmarks are a nicety; never lose the merge over them

        if progress is not None and progress(total, total, "Saving…"):
            raise MergeCancelled()

        page_count = out_doc.page_count
        if resolved_out is not None:
            resolved_out.parent.mkdir(parents=True, exist_ok=True)
            out_doc.save(str(resolved_out), garbage=3, deflate=True)
            data = None
        else:
            data = out_doc.tobytes(garbage=3, deflate=True)

        return MergeResult(
            output=resolved_out,
            data=data,
            page_count=page_count,
            merged=tuple(merged),
            skipped=tuple(skipped),
            word_engines=tuple(engines),
        )
    finally:
        try:
            out_doc.close()
        except Exception:
            pass
        tmp_root.cleanup()


def merged_pdf_bytes(paths: Sequence[str | Path], **kwargs) -> bytes:
    """Convenience wrapper for callers that want to open the result unsaved."""
    result = merge_to_pdf(paths, None, **kwargs)
    return result.data or b""


def suggest_output(paths: Sequence[str | Path]) -> Path:
    """A sensible, non-colliding default output path next to the first file."""
    from app.utils.file_utils import unique_path

    first = Path(paths[0]) if paths else Path.home() / "Merged.pdf"
    folder = first.parent if first.parent.exists() else Path.home()
    return unique_path(folder / "Merged.pdf")


def _reason(exc: Exception) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    # Conversion failures arrive as a multi-line "tried every engine" report;
    # a list row only has space for the headline.
    return text.splitlines()[0][:200]


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a).lower() == str(b).lower()
