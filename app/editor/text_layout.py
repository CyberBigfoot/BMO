"""Paragraph layout that reproduces how the original text was set.

Alignment, line pitch, first-line indent and the first baseline come from the
page, so an untouched word stays where it was. Unchanged characters keep their
style; typed characters inherit the style beside them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import unicodedata

import fitz

from app.editor import fonts
from app.editor.fonts import Style

# Originals are usually kerned or slightly stretched. Squeezing the word spaces
# this much keeps their line breaks instead of wrapping one word early.
SQUEEZE = .025
_NORMAL = {"\t": "    ", "\u00a0": " ", "\u2028": "\n", "\u2029": "\n", "\r": "\n"}


def run_style(run) -> Style:
    return Style(run.font, run.size, run.color, run.family, run.bold, run.italic, run.flags, run.rise)


def base_style(block) -> Style:
    return Style(block.font, block.size, block.color, flags=block.flags)


def common_ends(old: str, new: str) -> tuple[int, int]:
    """Lengths of the unchanged beginning and end of an edited string."""
    limit = min(len(old), len(new))
    head = 0
    while head < limit and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < limit - head and old[len(old) - 1 - tail] == new[len(new) - 1 - tail]:
        tail += 1
    return head, tail


def _styles(block, text) -> list[Style]:
    """A style for every character of *text*, inherited from the original."""
    original: list[Style] = []
    for run in block.runs:
        original.extend([run_style(run)] * len(run.text))
    fallback = base_style(block)
    if len(original) != len(block.text):
        original = [fallback] * len(block.text)
    assigned = [fallback] * len(text)
    head, tail = common_ends(block.text, text)
    middle = SequenceMatcher(None, block.text[head:len(block.text) - tail], text[head:len(text) - tail],
                             autojunk=False).get_opcodes()
    changes = [("equal", 0, head, 0, head)]
    changes += [(tag, a + head, b + head, c + head, d + head) for tag, a, b, c, d in middle]
    changes += [("equal", len(block.text) - tail, len(block.text), len(text) - tail, len(text))]
    for tag, a, b, c, d in changes:
        if tag == "equal":
            assigned[c:d] = original[a:b]
        elif tag in ("replace", "insert"):
            boundary = a
            if tag == "insert" and a and (a == len(original) or not block.text[a-1].isspace()):
                boundary -= 1
            style = original[min(boundary, len(original)-1)] if original else fallback
            assigned[c:d] = [style] * (d-c)
    return assigned


def restyle(style: Style, family: str = "original", scale: float = 1.0) -> Style:
    """Apply a paragraph-wide font family and size change."""
    from dataclasses import replace
    if family != "original":
        _, bold, italic = fonts.split_name(style.font)
        keep = style.family == "original"
        style = replace(style, family=family,
                        bold=style.bold or (keep and (bold or bool(style.flags & 16))),
                        italic=style.italic or (keep and (italic or bool(style.flags & 2))))
    return replace(style, size=style.size * scale, rise=style.rise * scale)


@dataclass
class Glyph:
    ch: str
    face: fonts.Face
    style: Style
    advance: float
    pos: int = 0            # index in the edited text


@dataclass
class Line:
    x: float
    baseline: float
    glyphs: list[Glyph]
    stretch: float = 0.0    # added to every space
    tracking: float = 0.0   # added after every character
    ends_paragraph: bool = False
    start: int = 0          # first character, and where the next line begins
    stop: int = 0

    @property
    def width(self):
        return (natural(self.glyphs) + self.stretch * sum(g.ch == " " for g in self.glyphs)
                + self.tracking * len(self.glyphs))


@dataclass
class Guide:
    """How one original line was printed, located in the edited text."""

    start: int
    end: int
    natural: float      # width of its original text without adjustments
    printed: float      # width it actually has on the page
    baseline: float = 0.0   # below the paragraph's first baseline
    number: int = 0
    count: int = 0          # characters it had

    @property
    def spacing(self) -> float:
        """Deliberate letter-spacing, as in spaced-out titles."""
        extra = (self.printed - self.natural) / max(1, self.count - 1)
        return extra if 1.06 < self.printed / max(.1, self.natural) < 3 and self.count > 1 else 0.0


def natural(glyphs) -> float:
    return sum(g.advance for g in glyphs)


def guides_for(block, text: str, measure) -> list[Guide]:
    """Original line breaks that still make sense after an edit.

    Re-breaking a whole paragraph because one letter changed is jarring, and
    typesetting programs break lines in ways no simple rule can reproduce.
    """
    old = block.text
    head, tail = common_ends(old, text)
    shift = len(text) - len(old)
    def opening(offset):
        return offset if offset <= head else offset + shift if offset >= len(old) - tail else None

    def closing(offset):
        return offset + shift if offset >= len(old) - tail else offset if offset <= head else None

    out = []
    for number, (start, end, printed, baseline) in enumerate(block.breaks):
        first, last = opening(start), closing(end)
        if first is None or last is None or last < first:
            continue
        if number + 1 < len(block.breaks):
            # The break itself must be untouched, or words typed there would
            # be pushed to the next line even when they fit on this one.
            following = block.breaks[number + 1][0]
            if opening(following) is None or opening(following) - last != following - end:
                continue
        out.append(Guide(first, last, measure(start, end), printed, baseline, number, end - start))
    return out


@dataclass
class Layout:
    lines: list[Line] = field(default_factory=list)
    height: float = 0.0
    natural_width: float = 0.0   # widest line before wrapping
    size: float = 12.0

    @property
    def used_width(self):
        return max((line.x + line.width for line in self.lines), default=0.0)

    # ------------------------------------------------------- caret geometry
    def line_of(self, pos: int) -> int:
        found = 0
        for number, line in enumerate(self.lines):
            if line.start <= pos:
                found = number
        return found

    def x_of(self, number: int, pos: int) -> float:
        line = self.lines[number]
        return line.x + sum(g.advance + line.tracking + (line.stretch if g.ch == " " else 0)
                            for g in line.glyphs if g.pos < pos)

    def position_at(self, x: float, y: float) -> int:
        """The character boundary nearest to a point in the box."""
        if not self.lines:
            return 0
        number = len(self.lines) - 1
        for i, line in enumerate(self.lines):
            if y < line.baseline + .28 * self.line_size(i):
                number = i
                break
        return self.position_on(number, x)

    def position_on(self, number: int, x: float) -> int:
        line = self.lines[number]
        edge = line.x
        for glyph in line.glyphs:
            wide = glyph.advance + line.tracking + (line.stretch if glyph.ch == " " else 0)
            if x < edge + wide / 2:
                return glyph.pos
            edge += wide
        end = line.glyphs[-1].pos + 1 if line.glyphs else line.start
        return min(end, self.end_of(number))

    def end_of(self, number: int) -> int:
        """The last caret position that still shows on this line."""
        line = self.lines[number]
        return line.stop if line.ends_paragraph else max(line.start, line.stop - 1)

    def line_size(self, number: int) -> float:
        line = self.lines[number]
        return max((g.style.size for g in line.glyphs), default=self.size)

    def line_box(self, number: int) -> tuple[float, float]:
        line, size = self.lines[number], self.line_size(number)
        return line.baseline - .82 * size, line.baseline + .24 * size


def check_text(text: str) -> None:
    if len(text) > 100_000:
        raise ValueError("This paragraph is too long to edit in one box.")
    if any(unicodedata.bidirectional(c) in ("R", "AL", "AN") or 'ऀ' <= c <= '෿' for c in text):
        raise ValueError("BMO can't rearrange right-to-left or Indic text yet. "
                         "Use Add text box for this text.")


def to_glyphs(resolver: fonts.FontResolver, chars: list[tuple[str, Style]]) -> list[Glyph]:
    out = []
    for pos, (ch, style) in enumerate(chars):
        for c in _NORMAL.get(ch, ch):
            face = resolver.pick(style, "x" if c == "\n" else c)
            if face is None:
                raise ValueError(f"No installed font has a glyph for {c!r}.")
            out.append(Glyph(c, face, style, 0.0 if c == "\n" else face.advance(c) * style.size, pos))
    return out


def _break_greedily(glyphs, start, limit, squeeze):
    """End of the line that begins at *start*, and where the next one begins."""
    total = spaces = 0.0
    i = start
    while i < len(glyphs) and glyphs[i].ch != "\n":
        glyph = glyphs[i]
        total += glyph.advance
        if glyph.ch == " ":
            spaces += glyph.advance
        elif total > limit + max(min(limit * squeeze, spaces * .35), limit * (squeeze - SQUEEZE)) + .05 and i > start:
            for cut in range(i, start, -1):
                before, after = glyphs[cut - 1].ch, glyphs[cut].ch
                if before == " " or (before in "-\u2010\u2013\u2014" and after.isalnum()):
                    return cut, cut, False
            return i, i, False
        i += 1
    return i, i + 1, True


def _wrap(glyphs, width, indent, guides):
    """Yield (glyphs, ends paragraph, guide or None, start, stop) for each line."""
    by_start = {g.start: g for g in guides}
    # If the original was set tighter than its fonts suggest, keep allowing that.
    ratios = sorted(g.printed / g.natural for g in guides if g.natural > 0 and g.end - g.start > 8)
    squeeze = SQUEEZE
    if ratios:
        squeeze = min(.08, max(SQUEEZE, 1 / max(.5, ratios[len(ratios) // 2]) - 1 + .005))
    at = {glyph.pos: i for i, glyph in reversed(list(enumerate(glyphs)))}
    start, lines = 0, 0
    total = glyphs[-1].pos + 1 if glyphs else 0
    place = lambda i: glyphs[i].pos if i < len(glyphs) else total
    while start < len(glyphs):
        limit = width - (indent if not lines else 0)
        cut, after, ends = _break_greedily(glyphs, start, limit, squeeze)
        used = None
        guide = by_start.get(glyphs[start].pos)
        if guide is not None:
            stop = at.get(guide.end, len(glyphs)) if guide.end <= glyphs[-1].pos else len(glyphs)
            piece = glyphs[start:stop]
            if piece and not any(g.ch == "\n" for g in piece):
                wide = natural(piece)
                fits = wide <= max(limit * (1 + squeeze) + .05, guide.natural * 1.004 + .05)
                unchanged = abs(wide - guide.natural) <= .004 * max(guide.natural, 1) + .05
                if fits and (unchanged or cut <= stop or wide > guide.natural):
                    cut, used = stop, guide
                    ends = stop >= len(glyphs) or glyphs[stop].ch == "\n"
                    after = stop + 1 if ends else stop
        items = glyphs[start:cut]
        while items and items[-1].ch == " " and not ends:
            items = items[:-1]
        first, start = start, after
        while not ends and start < len(glyphs) and glyphs[start].ch == " ":
            start += 1
        if not ends and start >= len(glyphs):
            ends = True             # only blanks followed
        yield items, ends, used, place(first), place(cut) if ends else place(start)
        lines += 1
        if ends and start == len(glyphs) and glyphs and glyphs[-1].ch == "\n":
            yield [], True, None, total, total    # text that ends with a new line
    if not glyphs:
        yield [], True, None, 0, 0


def _spread(items, difference, justify):
    """Distribute extra (or missing) width over word spaces, then letters."""
    if not items or abs(difference) < .01:
        return 0.0, 0.0
    spaces = [g.advance for g in items if g.ch == " "]
    stretch = 0.0
    if spaces:
        each = difference / len(spaces)
        mean = sum(spaces) / len(spaces)
        stretch = max(-.35 * mean, each if justify else min(each, .5 * mean))
    rest = difference - stretch * len(spaces)
    gaps = len(items)
    size = max(g.style.size for g in items)
    tracking = max(-.08 * size, min(.06 * size, rest / gaps)) if abs(rest) > .01 else 0.0
    return stretch, tracking


def lay_out(glyphs, width, *, align="left", indent=0.0, spacing=1.2, baseline=None, size=12.0,
            guides=(), keep_pitch=False) -> Layout:
    layout = Layout(size=size)
    run = widest = 0.0
    for glyph in glyphs:
        run = 0.0 if glyph.ch == "\n" else run + glyph.advance
        widest = max(widest, run)
    layout.natural_width = widest + max(0.0, indent)
    y = previous = None
    for index, (items, ends, guide, start, stop) in enumerate(_wrap(glyphs, width, indent, guides)):
        biggest = max((g.style.size for g in items), default=size)
        if y is None:
            y = baseline if baseline is not None else biggest
        elif keep_pitch and guide is not None and previous is not None and guide.number == previous.number + 1:
            y += guide.baseline - previous.baseline
        else:
            y += biggest * spacing
        previous = guide
        first = indent if index == 0 else 0.0
        limit = width - first
        wide = natural(items)
        target = wide
        if align == "justify" and not ends and any(g.ch == " " for g in items):
            target = limit
        elif guide is not None and guide.natural > 0:
            # Follow the original's kerning and letter fit.
            target = wide * min(1.06, max(.92, guide.printed / guide.natural))
        target = min(target, max(limit, guide.printed if guide is not None else limit))
        stretch, tracking = _spread(items, target - wide, align == "justify" and not ends)
        if guide is not None and guide.spacing and not (align == "justify" and not ends):
            stretch, tracking = 0.0, guide.spacing
        line = Line(first, y, list(items), stretch, tracking, ends, start, stop)
        free = limit - line.width
        if align == "center":
            line.x += free / 2
        elif align == "right":
            line.x += free
        layout.lines.append(line)
        layout.height = y + biggest * .25
    return layout


def _matrix(rotation):
    """Text matrix (a, b, c, d) in PDF space for text turned counterclockwise."""
    return {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}[rotation]


def content(to_pdf, rect, rotation, layout: Layout, *, invisible=False, mark: int | None = None):
    """(content stream, fonts it uses) that draw *layout* into *rect*."""
    rect = fitz.Rect(rect)
    a, b, c, d = _matrix(rotation)
    faces: dict[int, fonts.Face] = {}
    out = []
    num = lambda value: f"{value:.4f}".rstrip("0").rstrip(".") or "0"

    def position(x, y):
        point = {0: (rect.x0 + x, rect.y0 + y), 90: (rect.x0 + y, rect.y1 - x),
                 180: (rect.x1 - x, rect.y1 - y), 270: (rect.x1 - y, rect.y0 + x)}[rotation]
        return fitz.Point(point) * to_pdf

    color = size = face = tracking = None
    for line in layout.lines:
        x, i = line.x, 0
        while i < len(line.glyphs):
            first = line.glyphs[i]
            if first.ch.isspace() and not first.face.draws(first.ch):
                x += first.advance + line.tracking + (line.stretch if first.ch == " " else 0)
                i += 1
                continue
            j, advance = i, 0.0
            while j < len(line.glyphs):
                glyph = line.glyphs[j]
                if glyph.face is not first.face or glyph.style.size != first.style.size \
                        or glyph.style.color != first.style.color or glyph.style.rise != first.style.rise \
                        or (glyph.ch.isspace() and not glyph.face.draws(glyph.ch)):
                    break
                advance += glyph.advance + line.tracking + (line.stretch if glyph.ch == " " else 0)
                j += 1
                if glyph.ch == " " and line.stretch:
                    break  # every stretched space is followed by a new position
            if (first.face, first.style.size) != (face, size):
                face, size = first.face, first.style.size
                faces[id(face)] = face
                out.append(f"/{face.alias} {num(size)} Tf")
            if first.style.color != color:
                color = first.style.color
                out.append(" ".join(num(v) for v in fitz.sRGB_to_pdf(color)) + " rg")
            if line.tracking != tracking:
                tracking = line.tracking
                out.append(f"{num(tracking)} Tc")
            point = position(x, line.baseline - first.style.rise)
            text = "".join(g.ch for g in line.glyphs[i:j])
            out.append(f"{a} {b} {c} {d} {num(point.x)} {num(point.y)} Tm <{face.encode(text)}> Tj")
            x += advance
            i = j
    if not out:
        return b"", []
    body = "BT\n" + ("3 Tr\n" if invisible else "0 Tr\n") + "\n".join(out) + "\nET"
    if mark is not None:
        body = f"/Span <</MCID {mark}>> BDC\n{body}\nEMC"
    return f"\nq\n{body}\nQ\n".encode("ascii"), list(faces.values())


def paint(page, rect, rotation, layout: Layout, *, invisible=False, mark: int | None = None) -> None:
    """Draw *layout* into *rect* of an unrotated page."""
    stream, faces = content(~page.transformation_matrix, rect, rotation, layout, invisible=invisible, mark=mark)
    if not stream:
        return
    for face in faces:
        fonts.install(page, face)
    if not page.is_wrapped:
        page.wrap_contents()
    fitz.TOOLS._insert_contents(page, stream, True)


class TextPreview:
    """Draws text by itself, with the fonts the PDF will use, as it is typed."""

    def __init__(self, page: fitz.Page):
        self.doc = fitz.open()
        self.doc.new_page(width=page.rect.width, height=page.rect.height)
        page = self.doc[0]
        self.stream = self.doc.get_new_xref()
        self.doc.update_object(self.stream, "<<>>")
        self.doc.update_stream(self.stream, b" ")
        page.set_contents(self.stream)
        self.installed = set()

    def pixmap(self, plan, text_rotation, page_rotation, zoom, clip) -> fitz.Pixmap:
        page = self.doc[0]
        page.set_rotation(0)
        stream, faces = content(~page.transformation_matrix, plan.rect, text_rotation, plan.layout)
        for face in faces:
            if face.alias not in self.installed:
                page.insert_font(fontname=face.alias, fontbuffer=face.buffer)
                self.installed.add(face.alias)
        self.doc.update_stream(self.stream, stream or b" ")
        page.set_rotation(page_rotation)
        return self.doc[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, colorspace=fitz.csRGB, alpha=True)

    def close(self):
        if not self.doc.is_closed:
            self.doc.close()
