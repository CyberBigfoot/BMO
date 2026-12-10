"""On-demand literal search across user-selected folders, including local OCR."""
from pathlib import Path
import os
import re

import fitz

from app.tools.ocr import resolve_tessdata, unavailable_message
from app.tools.text_match import snippet


def search(_doc, report, cancelled, *, folders, query, recognize):
    phrase = " ".join(query.split())
    if not phrase:
        raise ValueError("Enter a word or phrase.")
    pattern = re.compile(re.escape(phrase), re.IGNORECASE)
    hits, errors, seen = [], [], set()
    files = skipped = total_hits = 0
    tessdata = resolve_tessdata() if recognize else None
    if recognize and not tessdata:
        raise ValueError(unavailable_message())

    def skip(message):
        nonlocal skipped
        skipped += 1
        if len(errors) < 50:
            errors.append(str(message))

    for folder in folders:
        for directory, dirs, names in os.walk(folder, onerror=skip):
            if cancelled():
                raise InterruptedError("Search cancelled.")
            dirs[:] = sorted(d for d in dirs if not (Path(directory)/d).is_symlink()
                             and not (Path(directory)/d).is_junction())
            for name in sorted(names):
                path = Path(directory) / name
                if path.suffix.lower() != ".pdf" or path.is_symlink() or path in seen:
                    continue
                seen.add(path)
                files += 1
                try:
                    with fitz.open(path) as doc:
                        if doc.needs_pass or not doc.permissions & fitz.PDF_PERM_COPY:
                            skip(f"{path} — password or copy restriction")
                            continue
                        for page in doc:
                            if cancelled():
                                raise InterruptedError("Search cancelled.")
                            if page.number % 10 == 0:
                                report(files, 0, f"{name} · page {page.number+1} of {len(doc)}")
                            text = page.get_text()
                            if recognize and not text.strip():
                                dpi = min(200, max(1, int(72 * (20_000_000 / max(1, page.rect.get_area())) ** .5)))
                                layer = page.get_textpage_ocr(full=True, language="eng", dpi=dpi, tessdata=tessdata)
                                text = page.get_text(textpage=layer)
                            text = " ".join(text.split())
                            match = pattern.search(text)
                            if match:
                                total_hits += 1
                                if len(hits) < 1000:
                                    hits.append((str(path), page.number, snippet(text, *match.span())))
                except InterruptedError:
                    raise
                except Exception as exc:
                    skip(f"{path} — {exc}")
    return hits, total_hits, files, skipped, errors
