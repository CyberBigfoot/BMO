"""Batch processing — apply one operation across many PDF files.

Each file is opened into a throwaway :class:`DocumentState`, the chosen operation
is applied by reusing the very same tool modules the interactive UI uses, and the
result is written to the output folder. Outputs never overwrite existing files
(``unique_path``), so a batch run can't destroy the user's originals. Failures
(e.g. password-protected files) are collected per-file rather than aborting the
whole run.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.security import encryption
from app.state.document_state import DocumentState, PasswordRequired
from app.tools import (
    bates as bates_tool,
    compress as compress_tool,
    convert as convert_tool,
    ocr as ocr_tool,
    watermark as wm_tool,
)
from app.utils.file_utils import unique_path

# operation key -> human label (also defines the menu/dialog order).
OPERATIONS: dict[str, str] = {
    "compress": "Compress / Optimize",
    "watermark": "Add Text Watermark",
    "encrypt": "Encrypt (AES-256)",
    "bates": "Bates Numbering",
    "ocr": "OCR (Make Searchable)",
    "extract_text": "Extract Text (.txt)",
}


@dataclass
class BatchItemResult:
    source: Path
    ok: bool
    message: str = ""
    output: Path | None = None


def _apply(state: DocumentState, operation: str, options: dict) -> None:
    """Mutate *state* in place according to *operation* (PDF-producing ops)."""
    if operation == "compress":
        _, _, data = compress_tool.optimize_preview(state)
        compress_tool.apply_optimized(state, data)
    elif operation == "watermark":
        wm_tool.add_text_watermark(
            state, options.get("text", ""),
            opacity=options.get("opacity", 0.25),
            position=options.get("position", "tile"))
    elif operation == "encrypt":
        encryption.encrypt(
            state, user_pw=options.get("user_pw", ""),
            owner_pw=options.get("owner_pw", ""))
    elif operation == "bates":
        bates_tool.add_bates(
            state, prefix=options.get("prefix", ""),
            start=int(options.get("start", 1)))
    elif operation == "ocr":
        ocr_tool.ocr_document(
            state, language=options.get("language", "eng"),
            dpi=int(options.get("dpi", ocr_tool.DEFAULT_DPI)),
            skip_text_pages=options.get("skip_text_pages", True))
    else:
        raise ValueError(f"Unknown operation: {operation}")


def _process_one(src: Path, operation: str, options: dict, out_dir: Path) -> BatchItemResult:
    state = DocumentState()
    try:
        state.open_path(src)
    except PasswordRequired:
        return BatchItemResult(src, False, "Password-protected (skipped)")
    except Exception as exc:
        return BatchItemResult(src, False, f"Couldn't open: {exc}")

    try:
        if operation == "extract_text":
            target = unique_path(out_dir / f"{src.stem}.txt")
            convert_tool.export_text(state, target)
            return BatchItemResult(src, True, "Text extracted", target)

        _apply(state, operation, options)
        target = unique_path(out_dir / src.name)
        state.save(target)
        return BatchItemResult(src, True, "Done", target)
    except Exception as exc:
        return BatchItemResult(src, False, str(exc))
    finally:
        state.close()


def run_batch(
    files: list[str | Path],
    operation: str,
    options: dict,
    output_dir: str | Path,
    progress: Callable[[int, int, str], bool] | None = None,
) -> list[BatchItemResult]:
    """Run *operation* over *files*. ``progress(done, total, name)`` may return
    ``True`` to cancel after the current file."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[BatchItemResult] = []
    total = len(files)
    for idx, f in enumerate(files):
        src = Path(f)
        results.append(_process_one(src, operation, options, out_dir))
        if progress is not None and progress(idx + 1, total, src.name):
            break
    return results
