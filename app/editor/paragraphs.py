"""Recognize the paragraphs people see on a PDF page.

A PDF stores positioned fragments, not paragraphs. This groups them into the
pieces someone would expect to click and edit: wrapped lines flow together,
while table cells, list markers, headings and columns stay separate.

Rectangles are unrotated page coordinates. Grouping works in a *reading frame*
(u along the text, v down the lines) so sideways text behaves the same way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from statistics import median

import fitz

# The letters as printed, not a substitute recorded for screen readers.
_DICT_FLAGS = (fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES) | fitz.TEXT_IGNORE_ACTUALTEXT
_MARKER = re.compile(r"^\s*([•◦▪■●○‣⁃·–—*\-o]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|[ivxIVX]{1,5}[.)])\s*$")
_NUMBER = re.compile(r"^[\s$€£¥(+\-−]*[\d.,\s]+[%)]*$")
_LIST_START = re.compile(r"^\s*([•◦▪■●○‣⁃]|\(?\d{1,3}[.)]\s|\(?[a-zA-Z][.)]\s)")


@dataclass
class TextRun:
    text: str
    font: str
    size: float
    color: int
    family: str = "original"
    bold: bool = False
    italic: bool = False
    flags: int = 0
    rise: float = 0.0


@dataclass
class TextBlock:
    rect: tuple
    text: str
    font: str
    size: float
    color: int
    spans: list[tuple]
    supported: bool
    invisible: bool = False
    runs: list[TextRun] = field(default_factory=list)
    rotation: int = 0
    align: str = "left"
    indent: float = 0.0          # first line, relative to the others
    lineheight: float = 1.2      # line pitch ÷ font size
    baseline: float | None = None  # first baseline below the top of the box
    soft_wrapped: bool = False   # more than one line of flowing text
    lines: list[tuple] = field(default_factory=list)  # (rect, text) as printed
    breaks: list[tuple] = field(default_factory=list)  # (start, end, width, baseline)
    flags: int = 0


@dataclass
class _Line:
    u0: float
    v0: float
    u1: float
    v1: float
    base: float
    size: float
    spans: list
    text: str
    hidden: bool
    rotation: int
    order: int

    @property
    def width(self):
        return self.u1 - self.u0


def frame_rect(rect, rotation) -> tuple:
    """Page rectangle → (u0, v0, u1, v1) in the reading frame."""
    x0, y0, x1, y1 = rect
    if rotation == 90:
        return -y1, x0, -y0, x1
    if rotation == 180:
        return -x1, -y1, -x0, -y0
    if rotation == 270:
        return y0, -x1, y1, -x0
    return x0, y0, x1, y1


def page_rect(frame, rotation) -> tuple:
    """Inverse of :func:`frame_rect`."""
    u0, v0, u1, v1 = frame
    if rotation == 90:
        return v0, -u1, v1, -u0
    if rotation == 180:
        return -u1, -v1, -u0, -v0
    if rotation == 270:
        return -v1, u0, -v0, u1
    return u0, v0, u1, v1


def _frame_point(point, rotation):
    u0, v0, _, _ = frame_rect((point[0], point[1], point[0], point[1]), rotation)
    return u0, v0


def covered_by_image(page) -> list[fitz.Rect]:
    """Text that a later, opaque picture hides (text-under-image scans)."""
    images = [fitz.Rect(info["bbox"]) for info in page.get_image_info()
              if not info.get("has-mask")]
    area = max(1.0, abs(page.rect.get_area()))
    if not any(r.get_area() > area * .25 for r in images):
        return []
    log = page.get_bboxlog()
    painted = [(i, fitz.Rect(box)) for i, (kind, box) in enumerate(log)
               if kind == "fill-image" and fitz.Rect(box).get_area() > area * .25]
    if not painted:
        return []
    out = []
    for i, (kind, box) in enumerate(log):
        if kind == "fill-text":
            r = fitz.Rect(box)
            center = (r.tl + r.br) / 2
            if any(j > i and p.contains(center) for j, p in painted):
                out.append(r)
    return out


def _pieces(spans, frame):
    """Split one extracted line at wide gaps, without the blanks at either end.

    Tabs, table columns and the space after a bullet are positions, not words.
    """
    pieces, current = [], []
    last = None
    marker = ""
    for span in spans:
        for c in span["chars"]:
            if c["c"] < " " or c["c"] in "  ":
                continue
            if not c["c"].isspace():
                u0, _, u1, _ = frame_rect(c["bbox"], frame)
                if last is not None:
                    gap = (u0 - last) / max(1.0, span["size"])
                    if gap > 1.1 or (gap > .42 and _MARKER.match(marker)):
                        pieces.append(current)
                        current, marker = [], ""
                last = u1
            marker += c["c"]
            current.append((span, c))
    pieces.append(current)
    for piece in pieces:
        while piece and piece[0][1]["c"].isspace():
            piece.pop(0)
        while piece and piece[-1][1]["c"].isspace():
            piece.pop()
        result = []
        for span, c in piece:
            if not result or result[-1]["_span"] is not span:
                result.append({k: span[k] for k in ("font", "size", "color", "flags")})
                result[-1].update(_span=span, text="", bbox=c["bbox"], origin=c["origin"],
                                  char_flags=span.get("char_flags", 16))
            item, box = result[-1], c["bbox"]
            item["text"] += c["c"]
            item["bbox"] = (min(item["bbox"][0], box[0]), min(item["bbox"][1], box[1]),
                            max(item["bbox"][2], box[2]), max(item["bbox"][3], box[3]))
        if result:
            yield result


def _read_lines(page):
    covered = covered_by_image(page)
    order = 0
    for block in page.get_text("rawdict", flags=_DICT_FLAGS)["blocks"]:
        if block["type"] != 0:
            continue
        group = []
        for line in block["lines"]:
            direction = tuple(round(v, 3) for v in line["dir"])
            cardinal = direction in {(1, 0), (0, -1), (-1, 0), (0, 1)}
            rotation = int(round(math.degrees(math.atan2(-direction[1], direction[0])))) % 360
            frame = rotation if cardinal else 0
            for spans in _pieces(line["spans"], frame):
                group.append(_line(spans, frame, rotation if cardinal else -1, covered, order))
                order += 1
        if group:
            yield group


def _line(spans, frame, rotation, covered, order):
    boxes = [frame_rect(s["bbox"], frame) for s in spans]
    # The dominant size and its baseline; superscripts keep their rise.
    weight = {}
    for s in spans:
        weight[round(s["size"], 2)] = weight.get(round(s["size"], 2), 0) + len(s["text"].strip())
    size = max(weight, key=weight.get)
    main = next((s for s in spans if round(s["size"], 2) == size), spans[0])
    hidden = sum(len(s["text"]) for s in spans if not s.get("char_flags", 16) & 48)
    hidden = hidden * 2 > sum(len(s["text"]) for s in spans)
    if not hidden and covered:
        r = fitz.Rect(spans[0]["bbox"])
        center = (r.tl + r.br) / 2
        hidden = any(c.contains(center) for c in covered)
    return _Line(min(b[0] for b in boxes), min(b[1] for b in boxes),
                 max(b[2] for b in boxes), max(b[3] for b in boxes),
                 _frame_point(main["origin"], frame)[1], size, spans,
                 "".join(s["text"] for s in spans), hidden, rotation, order)


def _merge(parts):
    """Join fragments of one printed line."""
    out = parts[0]
    for part in parts[1:]:
        gap = part.u0 - out.u1
        spans = out.spans
        if gap > .12 * out.size and not out.text.endswith(" ") and not part.text.startswith(" "):
            spans = spans + [dict(spans[-1], text=" ", bbox=spans[-1]["bbox"])]
        out = _Line(min(out.u0, part.u0), min(out.v0, part.v0), max(out.u1, part.u1),
                    max(out.v1, part.v1), out.base, out.size, spans + part.spans, "", out.hidden,
                    out.rotation, out.order)
        out.text = "".join(s["text"] for s in out.spans)
    return out


def _rows(lines):
    """Fragments that share a baseline, joined when they are really one line."""
    rows = []
    for line in lines:
        if rows and rows[-1][0].rotation == line.rotation and rows[-1][0].hidden == line.hidden \
                and abs(rows[-1][0].base - line.base) < .35 * min(rows[-1][0].size, line.size):
            rows[-1].append(line)
        else:
            rows.append([line])
    for row in rows:
        row.sort(key=lambda item: item.u0)
        joined = [row[0]]
        for line in row[1:]:
            left = joined[-1]
            gap = line.u0 - left.u1
            size = max(left.size, line.size)
            stretched = gap < 1.5 * size and any(
                other.u0 <= left.u0 + size and other.u0 < left.u1 and other.u1 > line.u0 + .5 * size
                for other in lines if other is not left and abs(other.base - left.base) > .35 * size)
            marker = len(joined) == 1 and _MARKER.match(left.text)
            if gap < .4 * size or (stretched and not marker):
                joined[-1] = _merge([left, line])
            else:
                joined.append(line)
        yield joined


def _bold(line):
    return all(s["flags"] & 16 or "bold" in s["font"].lower() for s in line.spans if s["text"].strip())


def _starts_new(para, line):
    """Whether *line* begins another paragraph instead of continuing *para*."""
    prev = para[-1]
    size = max(prev.size, line.size)
    gap = line.base - prev.base
    if line.rotation != prev.rotation or line.hidden != prev.hidden:
        return True
    if not .45 * size < gap < 2.1 * size:
        return True
    if min(prev.size, line.size) / size < .84 and not line.hidden:
        return True
    if line.hidden and min(prev.size, line.size) / size < .6:
        return True
    if len(para) > 1:
        pitch = median(b.base - a.base for a, b in zip(para, para[1:]))
        if gap > 1.3 * pitch:
            return True
    if min(prev.u1, line.u1) - max(prev.u0, line.u0) <= 0:
        return True
    if _LIST_START.match(line.text):
        return True
    if _bold(prev) != _bold(line) and (_bold(prev) or _bold(line)) and prev.width < .8 * max(line.width, 1) and len(para) <= 2:
        return True
    left = min(item.u0 for item in para[1:] or para)
    centered = abs((prev.u0 + prev.u1) - (line.u0 + line.u1)) < .5 * size
    indented = .8 * size < line.u0 - left < 5 * size
    if indented and not centered and abs(prev.u0 - left) < .5 * size and len(para) > 1:
        return True
    return False


def _first_word_width(line):
    words = line.text.split()
    if not words:
        return 0.0
    return line.width * len(words[0]) / max(1, len(line.text))


def _is_soft(prev, line, right):
    """Whether the break between two lines is only where the text wrapped."""
    if prev.text.rstrip().endswith(("-", "‐")) and line.text[:1].islower():
        return True
    if line.text.lstrip()[:1].islower() or line.text.lstrip()[:1] in ",;)":
        return True
    return right - prev.u1 < _first_word_width(line) + .2 * line.size


_CONNECTING = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"}


def _separate_lines(lines):
    """Addresses, name lists and stacked headings: each line is its own entry.

    Flowing text rarely starts every line with a capital or a number.
    """
    if any(len(line.text) > (45 if len(lines) == 2 else 90) for line in lines):
        return False
    for prev, line in zip(lines, lines[1:]):
        start = line.text.lstrip("(“\"'")[:1]
        last = prev.text.split()[-1:] or [""]
        if not (start.isupper() or start.isdigit()) or prev.text.rstrip()[-1:] in ",;&-‐–—"                 or last[0].lower() in _CONNECTING:
            return False
    return True


def _cjk(ch):
    return "⺀" <= ch <= "鿿" or "豈" <= ch <= "﫿" or "぀" <= ch <= "ヿ"


def _alignment(lines, hard_before):
    """(alignment, first-line indent) for the printed lines of a paragraph."""
    size = max(line.size for line in lines)
    tol = max(1.2, .18 * size)
    if len(lines) < 2:
        return "left", 0.0
    lefts = [line.u0 for line in lines]
    rights = [line.u1 for line in lines]
    centers = [(line.u0 + line.u1) / 2 for line in lines]
    body = lefts[1:]
    spread = lambda values: max(values) - min(values)
    # A justified line ends at the margin unless a paragraph ends there.
    full = [r for i, r in enumerate(rights[:-1]) if not hard_before[i + 1]]
    if spread(lefts) <= tol:
        justified = len(full) >= 2 and spread(full) <= max(.6, .06 * size) and max(rights) - max(full) <= tol
        return ("justify" if justified else "left"), 0.0
    if spread(centers) <= tol and spread(rights) > tol:
        return "center", 0.0
    if spread(rights) <= tol and (len(lines) > 2 and spread(body) > tol):
        return "right", 0.0
    if len(lines) == 2 and spread(rights) <= tol and lefts[1] > lefts[0] + tol and not _LIST_START.match(lines[0].text):
        return "right", 0.0
    if spread(body) <= tol:
        justified = len(full) >= 2 and spread(full) <= max(.6, .06 * size)
        return ("justify" if justified else "left"), lefts[0] - min(body)
    return "left", 0.0


def _build(lines, right) -> TextBlock:
    rotation = lines[0].rotation
    cardinal = rotation >= 0
    frame = rotation if cardinal else 0
    own_right = max(line.u1 for line in lines)
    inner = list(zip(lines, lines[1:]))
    soft_own = [_is_soft(a, b, own_right) for a, b in inner]
    flowing = len(lines) >= 3 and sum(soft_own) >= .6 * len(soft_own)
    soft = [False] * len(inner) if _separate_lines(lines) else soft_own if flowing else [_is_soft(a, b, max(own_right, right)) for a, b in inner]
    runs: list[TextRun] = []
    breaks, length = [], 0
    for i, line in enumerate(lines):
        if i:
            last = runs[-1]
            if not soft[i - 1]:
                runs.append(TextRun("\n", last.font, last.size, last.color, flags=last.flags))
                length += 1
            elif not (last.text.endswith((" ", "-", "‐")) or (_cjk(last.text[-1]) and _cjk(line.text[0]))):
                runs.append(TextRun(" ", last.font, last.size, last.color, flags=last.flags))
                length += 1
        start = length
        for s in line.spans:
            rise = line.base - _frame_point(s["origin"], frame)[1]
            if abs(rise) < .08 * line.size or line.hidden:
                rise = 0.0
            # OCR reports a slightly different size for every word.
            runs.append(TextRun(s["text"], s["font"], lines[0].size if line.hidden else s["size"],
                                s["color"], flags=s["flags"] & ~1, rise=rise))
            length += len(s["text"])
        breaks.append((start, length, line.width, line.base - lines[0].base))
    u0, v0 = min(line.u0 for line in lines), min(line.v0 for line in lines)
    u1, v1 = own_right, max(line.v1 for line in lines)
    weight: dict = {}
    for run in runs:
        key = (run.font, run.size, run.color, run.flags)
        weight[key] = weight.get(key, 0) + len(run.text.strip())
    font, size, color, flags = max(weight, key=weight.get)
    hard_before = [False] + [not s for s in soft]
    align, indent = _alignment(lines, hard_before)
    pitches = [b.base - a.base for a, b in inner]
    lineheight = min(3.0, max(.8, median(pitches) / size)) if pitches else 1.2
    return TextBlock(page_rect((u0, v0, u1, v1), frame), "".join(r.text for r in runs), font, size, color,
                     [tuple(s["bbox"]) for line in lines for s in line.spans if s["text"].strip()],
                     cardinal, lines[0].hidden, runs, rotation if cardinal else 0, align, indent,
                     lineheight, lines[0].base - v0, any(soft),
                     [(page_rect((l.u0, l.v0, l.u1, l.v1), frame), l.text) for l in lines], breaks, flags)


def _align_single_lines(blocks, page):
    """Give one-line text its apparent alignment from what surrounds it."""
    bounds = page.rect * page.derotation_matrix
    frames = [frame_rect(b.rect, b.rotation) for b in blocks]
    for i, (block, frame) in enumerate(zip(blocks, frames)):
        if len(block.lines) != 1:
            continue
        same = [f for j, f in enumerate(frames) if j != i and blocks[j].rotation == block.rotation
                and blocks[j].invisible == block.invisible]
        left = sum(abs(f[0] - frame[0]) < .8 for f in same)
        right = sum(abs(f[2] - frame[2]) < .8 for f in same)
        center = (frame[0] + frame[2]) / 2
        middles = sum(abs((f[0] + f[2]) / 2 - center) < .8 for f in same)
        if (right >= 2 and right > left) or (right and right >= left and _NUMBER.match(block.text)):
            block.align = "right"
            continue
        if middles >= 2 and middles > left:
            block.align = "center"
            continue
        page_frame = frame_rect(bounds, block.rotation)
        margins = [f[0] for f in same]
        content = (min(margins), max(f[2] for f in same)) if same else None
        middle = abs(center - (page_frame[0] + page_frame[2]) / 2) < 2
        if content and not middle:
            middle = abs(center - sum(content) / 2) < 1 and content[1] - content[0] > 2 * (frame[2] - frame[0])
        if middle and not left and frame[2] - frame[0] < .8 * (page_frame[2] - page_frame[0]):
            block.align = "center"


def _join_recognized(paragraphs):
    """Reunite recognized lines that OCR reported as separate pieces."""
    out = []
    for lines in paragraphs:
        last = out[-1] if out else None
        if last is not None and lines[0].hidden and last[-1].hidden and lines[0].rotation == last[-1].rotation >= 0:
            a, b = last[-1], lines[0]
            size = max(a.size, b.size)
            mine = {id(line) for line in (*last, *lines)}
            beside = any(id(o) not in mine and abs(o.base - line.base) < .4 * size
                         for other in paragraphs for o in other for line in (a, b))
            if (abs(a.u0 - b.u0) < .5 * size and not beside and not _starts_new(last, b)
                    and b.base - a.base < 1.8 * size and min(a.size, b.size) > .85 * size
                    and _is_soft(a, b, a.u1)):
                last.extend(lines)
                continue
        out.append(list(lines))
    return out


def text_blocks(page: fitz.Page) -> list[TextBlock]:
    """Every editable paragraph on the page, in reading order."""
    paragraphs: list[list[_Line]] = []
    everything: list[_Line] = []
    for group in _read_lines(page):
        everything.extend(group)
        for (rotation, hidden) in dict.fromkeys((line.rotation, line.hidden) for line in group):
            lines = [line for line in group if (line.rotation, line.hidden) == (rotation, hidden)]
            current: list[_Line] | None = None
            for row in _rows(lines):
                if len(row) > 1:
                    paragraphs.extend([part] for part in row)
                    # Text beside a bullet or number continues on the next line.
                    current = paragraphs[-1] if len(row) == 2 and _MARKER.match(row[0].text) else None
                elif rotation < 0 or current is None or _starts_new(current, row[0]):
                    current = [row[0]]
                    paragraphs.append(current)
                else:
                    current.append(row[0])
    paragraphs = _join_recognized(paragraphs)
    blocks = []
    for lines in paragraphs:
        left, size = min(line.u0 for line in lines), lines[0].size
        column = [line.u1 for line in everything if line.rotation == lines[0].rotation
                  and line.hidden == lines[0].hidden and abs(line.u0 - left) < max(2, .3 * size)]
        blocks.append(_build(lines, max(column, default=left)))
    _align_single_lines(blocks, page)
    return blocks


class NoTextHere(ValueError):
    """The clicked point has no editable text."""


def text_at(page: fitz.Page, point) -> TextBlock:
    point = fitz.Point(point)
    best = None
    for block in text_blocks(page):
        rect = fitz.Rect(block.rect)
        if rect.contains(point):
            # Prefer visible text, then the smallest box, where boxes overlap.
            key = (block.invisible, rect.get_area())
            if best is None or key < best[0]:
                best = (key, block)
    if best is not None:
        return best[1]
    # Forgive a click that lands just outside the letters.
    for block in text_blocks(page):
        slack = min(4.0, .35 * block.size)
        if (fitz.Rect(block.rect) + (-slack, -slack, slack, slack)).contains(point):
            return block
    raise NoTextHere("No existing text at this location. Use OCR first for a scanned page.")
