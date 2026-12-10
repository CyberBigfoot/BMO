"""Find a usable font for every character someone types.

PDFs usually embed only the glyphs the original document needed, often without
the table that maps characters to glyphs. People editing text should never have
to know that, so each character is resolved independently:

1. the embedded font (using the glyph numbers the page already uses),
2. the same family installed on this computer,
3. the closest standard font (sans, serif or monospaced, with matching weight),
4. any font that has the character.
"""
from __future__ import annotations

import hashlib
import io
import itertools
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import fitz

BASE14 = {"Helvetica": "helv", "Helvetica-Bold": "hebo", "Helvetica-Oblique": "heit",
          "Helvetica-BoldOblique": "hebi", "Times-Roman": "tiro", "Times-Bold": "tibo",
          "Times-Italic": "tiit", "Times-BoldItalic": "tibi", "Courier": "cour",
          "Courier-Bold": "cobo", "Courier-Oblique": "coit", "Courier-BoldOblique": "cobi"}
_FAMILY_ALIASES = {
    "helv": ("helv", "hebo", "heit", "hebi"),
    "tiro": ("tiro", "tibo", "tiit", "tibi"),
    "cour": ("cour", "cobo", "coit", "cobi"),
}
_SYSTEM_EQUIVALENT = {"helv": "arial", "tiro": "timesnewroman", "cour": "couriernew"}
# Offered in the Font menu when installed.
POPULAR_FAMILIES = ("Arial", "Calibri", "Cambria", "Candara", "Century Gothic", "Comic Sans MS",
                    "Consolas", "Courier New", "Franklin Gothic Medium", "Garamond", "Georgia",
                    "Palatino Linotype", "Segoe UI", "Tahoma", "Times New Roman",
                    "Trebuchet MS", "Verdana", "DejaVu Sans", "DejaVu Serif",
                    "Liberation Sans", "Liberation Serif", "Noto Sans", "Noto Serif")
_COVERAGE = ("segoeui", "arial", "arialunicodems", "dejavusans", "notosans", "liberationsans",
             "segoeuisymbol", "microsoftyahei", "yugothic", "malgungothic", "notosanscjk")
_SERIF_HINTS = ("times", "serif", "georgia", "garamond", "cambria", "minion", "palatino",
                "century", "caslon", "baskerville", "didot", "bodoni", "merriweather",
                "bookman", "bookantiqua", "goudy", "charter", "cmr", "lmroman", "nimbusrom",
                "playfair", "sabon", "utopia", "stix")
_SANS_HINTS = ("sans", "arial", "helv", "calibri", "verdana", "tahoma", "gothic", "grotesk", "franklin",
               "futura", "univers", "frutiger", "myriad", "gillsans", "avenir", "roboto", "lato",
               "segoe", "trebuchet")
_MONO_HINTS = ("courier", "mono", "consol", "menlo", "typewriter", "cmtt", "code", "lettergothic")
_counter = itertools.count(1)
# Widths, in ems, of spaces that a font does not contain.
_SPACES = {"\u2002": .5, "\u2003": 1.0, "\u2004": .333, "\u2005": .25, "\u2006": .167,
           "\u2007": .556, "\u2008": .278, "\u2009": .2, "\u200a": .1, "\u202f": .2,
           "\u205f": .222, "\u3000": 1.0}


@dataclass(frozen=True)
class Style:
    """How one character should look. ``family`` is ``original`` or a user's choice."""

    font: str
    size: float
    color: int = 0
    family: str = "original"
    bold: bool = False
    italic: bool = False
    flags: int = 0
    rise: float = 0.0


def is_bold_name(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("bold", "black", "heavy", "-bd", "-blk", "demi", "-dem")) or low.endswith("bd")


def is_italic_name(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("italic", "oblique", "-it", "slanted"))


def split_name(name: str) -> tuple[str, bool, bool]:
    """``TimesNewRomanPS-BoldMT`` → (``timesnewroman``, True, False)."""
    name = name.split("+")[-1]
    bold, italic = is_bold_name(name), is_italic_name(name)
    low = re.sub(r"[^a-z0-9]", "", re.sub(r"(?i)(bold|italic|oblique|regular|truetype|opentype)", " ", name).lower())
    low = re.sub(r"(psmt|mt|ps|std|lt|pro)$", "", low)
    low = re.sub(r"(ps|std|lt)$", "", low)
    if low.endswith("bd") and bold:
        low = low[:-2]
    if len(low) > 8 and low.endswith("roman") and not low.startswith("timesnew"):
        low = low[:-5]
    return low, bold, italic


def generic_family(name: str, flags: int = 0) -> str:
    low = re.sub(r"[^a-z]", "", name.lower())
    if any(k in low for k in _MONO_HINTS) or flags & 8:
        return "cour"
    if any(k in low for k in _SANS_HINTS):
        return "helv"
    # The PDF "serif" flag is set on many sans-serif fonts, so trust names.
    return "tiro" if any(k in low for k in _SERIF_HINTS) else "helv"


# --------------------------------------------------------------- system fonts
def _key(family: str) -> str:
    return re.sub(r"[^a-z0-9]", "", family.lower())


@lru_cache(maxsize=1)
def _system_index() -> dict[tuple[str, bool, bool], tuple[str, int]]:
    """(family, bold, italic) → (file, collection index) for installed fonts."""
    index: dict[tuple[str, bool, bool], tuple[str, int]] = {}

    def add(family, bold, italic, path, number=0):
        index.setdefault((_key(family), bold, italic), (path, number))

    if sys.platform == "win32":
        import winreg
        folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
            except OSError:
                continue
            with key:
                for i in itertools.count():
                    try:
                        label, filename, _ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    path = Path(str(filename))
                    path = path if path.is_absolute() else folder / path
                    if path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                        continue
                    label = re.sub(r"\s*\(.*\)\s*$", "", label)
                    for number, part in enumerate(label.split(" & ")):
                        words = part.split()
                        bold = "Bold" in words
                        italic = "Italic" in words or "Oblique" in words
                        family = " ".join(w for w in words if w not in ("Bold", "Italic", "Oblique", "Regular"))
                        add(family, bold, italic, str(path), number if path.suffix.lower() == ".ttc" else 0)
    else:
        try:
            listing = subprocess.run(["fc-list", "--format", "%{file}|%{family}|%{style}|%{index}\n"],
                                     capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            listing = ""
        for line in listing.splitlines():
            path, family, style, number = (line.split("|") + ["", "", "", ""])[:4]
            if Path(path).suffix.lower() in (".ttf", ".otf", ".ttc") and number.isdecimal() and int(number) < 65536:
                low = style.lower()
                if any(k in low for k in ("condensed", "light", "thin", "medium", "semi")):
                    continue
                for name in family.split(","):
                    add(name, "bold" in low, "italic" in low or "oblique" in low, path, int(number))
    return index


@lru_cache(maxsize=32)
def _system_buffer(path: str, number: int) -> bytes | None:
    try:
        if path.lower().endswith(".ttc"):
            from fontTools.ttLib import TTCollection
            with TTCollection(path, lazy=True) as collection:
                out = io.BytesIO()
                collection.fonts[min(number, len(collection.fonts) - 1)].save(out)
                return out.getvalue()
        return Path(path).read_bytes()
    except Exception:
        return None


@lru_cache(maxsize=64)
def _embeddable(path: str, number: int) -> bool:
    """Respect fonts whose licence forbids embedding (OS/2 fsType)."""
    try:
        from fontTools.ttLib import TTFont
        buffer = _system_buffer(path, number)
        with TTFont(io.BytesIO(buffer), lazy=True) as font:
            return font["OS/2"].fsType & 0x000F != 2
    except Exception:
        return True


@lru_cache(maxsize=128)
def system_font(family: str, bold: bool = False, italic: bool = False) -> bytes | None:
    index = _system_index()
    record = index.get((family, bold, italic))
    if record is None:
        return None
    return _system_buffer(*record) if _embeddable(*record) else None


def has_family(family: str) -> bool:
    return (_key(family), False, False) in _system_index()


def available_families() -> list[str]:
    return [name for name in POPULAR_FAMILIES if has_family(name)]


# ---------------------------------------------------------------- font faces
@dataclass(eq=False)
class Face:
    """One font that can draw characters, and how its PDF string is encoded."""

    font: fitz.Font
    buffer: bytes | None = None         # None → a standard-14 font
    alias: str = ""
    gids: dict[str, int] | None = None  # known glyph numbers from the page
    trust_cmap: bool = True
    original: bool = False
    used: dict[str, int] = field(default_factory=dict)

    def gid(self, ch: str) -> int:
        if self.gids and ch in self.gids:
            return self.gids[ch]
        if not self.trust_cmap:
            return 0
        gid = self.font.has_glyph(ord(ch), fallback=False) or 0
        return gid if gid and (ch.isspace() or _has_outline(self.font, gid)) else 0

    def draws(self, ch: str) -> bool:
        """Whether *ch* can be written; a missing space is only a gap."""
        if self.buffer is None:
            try:
                return bool(ch.encode("cp1252"))
            except UnicodeEncodeError:
                return False
        return bool(self.gid(ch))

    def supports(self, ch: str) -> bool:
        if self.buffer is None:
            try:
                ch.encode("cp1252")
            except UnicodeEncodeError:
                return False
            return ch.isspace() or bool(self.font.has_glyph(ord(ch), fallback=False))
        return bool(self.gid(ch))

    def advance(self, ch: str) -> float:
        if ch.isspace() and not self.draws(ch):
            return _SPACES.get(ch, .25)
        if self.buffer is None:
            return self.font.glyph_advance(ord(ch))
        return fitz.mupdf.fz_advance_glyph(self.font.this, self.gid(ch), 0)

    def encode(self, text: str) -> str:
        if self.buffer is None:
            return text.encode("cp1252").hex()
        self.used.update((ch, self.gid(ch)) for ch in text)
        return "".join(f"{self.gid(ch):04x}" for ch in text)


def _has_outline(font: fitz.Font, gid: int) -> bool:
    try:
        box = fitz.mupdf.fz_bound_glyph(font.this, gid, fitz.mupdf.FzMatrix())
        return box.x1 > box.x0 and box.y1 > box.y0
    except Exception:
        return True


@lru_cache(maxsize=64)
def _base_font(alias: str) -> fitz.Font:
    return fitz.Font(fontname=alias)


class FontResolver:
    """Resolve characters to faces for one page. Faces are reused within an edit."""

    def __init__(self, page: fitz.Page):
        self.page = page
        self._seen: dict[str, dict[str, Counter]] | None = None
        self._buffers: dict[str, list[bytes]] = {}
        self._embedded: dict[str, list[Face]] = {}
        self._base: dict[str, Face] = {}
        self._system: dict[tuple, Face | None] = {}
        self._picked: dict[tuple, Face | None] = {}
        self._cjk: Face | None = None
        self.use_embedded = True
        self._load_records()

    def _load_records(self):
        doc = self.page.parent
        for record in self.page.get_fonts(full=True):
            try:
                buffer = doc.extract_font(record[0])[3]
            except Exception:
                buffer = None
            if buffer:
                self._buffers.setdefault(record[3].split("+")[-1], []).append(buffer)
        self._unnamed = False

    def _candidates(self, name: str) -> list[bytes]:
        if name in self._buffers:
            return self._buffers[name]
        # MuPDF shortens long names ("ABCDEF+" included) to 31 characters.
        if len(name) >= 24:
            found = [b for full, buffers in self._buffers.items() if full.startswith(name) for b in buffers]
            if found:
                return found
        # A PDF's font label can differ from the embedded PostScript name
        # (for example "Arial Regular" and "ArialMT"). Match its name table.
        if not self._unnamed:
            self._unnamed = True
            for buffers in list(self._buffers.values()):
                for buffer in buffers:
                    names = set()
                    try:
                        names.add(fitz.Font(fontbuffer=buffer).name)
                        from fontTools.ttLib import TTFont
                        with TTFont(io.BytesIO(buffer), lazy=True) as font:
                            names.update(entry.toUnicode().split("+")[-1]
                                         for entry in font["name"].names if entry.nameID in (4, 6))
                    except Exception:
                        pass
                    for alias in names:
                        listed = self._buffers.setdefault(alias, [])
                        if buffer not in listed:
                            listed.append(buffer)
        return self._buffers.get(name, [])

    def _page_glyphs(self, name: str) -> dict[str, Counter]:
        """Characters this font draws on the page → {(glyph number, advance): uses}."""
        if self._seen is None:
            self._seen = {}
            for span in self.page.get_texttrace():
                if not span["size"]:
                    continue
                horizontal = abs(span["dir"][1]) < .01
                chars = self._seen.setdefault(span["font"].split("+")[-1], {})
                items = span["chars"]
                for i, (code, gid, _, box) in enumerate(items):
                    # A ligature reports its first letter with the joined glyph
                    # and the rest without one. It is not that letter's glyph.
                    ligature = i + 1 < len(items) and items[i + 1][1] <= 0
                    if code > 32 and gid > 0 and not ligature:
                        width = (box[2] - box[0] if horizontal else box[3] - box[1]) / span["size"]
                        chars.setdefault(chr(code), Counter())[gid, round(width, 3)] += 1
        return self._seen.get(name, {})

    def embedded(self, name: str) -> list[Face]:
        if name in self._embedded:
            return self._embedded[name]
        faces = []
        if name == "GlyphLessFont":
            # OCR's placeholder: every character is the same empty glyph.
            self._embedded[name] = faces
            return faces
        seen = self._page_glyphs(name)
        for buffer in self._candidates(name):
            try:
                font = fitz.Font(fontbuffer=buffer)
            except Exception:
                continue
            known, matches, conflicts = {}, 0, 0
            for ch, glyphs in seen.items():
                cmap_gid = font.has_glyph(ord(ch), fallback=False) or 0
                fitting = [gid for (gid, width), _ in glyphs.most_common()
                           if gid < font.glyph_count
                           and abs(fitz.mupdf.fz_advance_glyph(font.this, gid, 0) - width) <= .03]
                if not fitting:
                    continue
                # Alternates and small capitals share a letter with the plain
                # glyph, so prefer the font's own choice when the page uses it.
                known[ch] = cmap_gid if cmap_gid in fitting else fitting[0]
                if cmap_gid:
                    matches += cmap_gid in fitting
                    conflicts += cmap_gid not in fitting
            # A glyph that stands for two characters could not be read back.
            owners = {}
            for ch in sorted(known, key=lambda c: -sum(seen[c].values())):
                if owners.setdefault(known[ch], ch) != ch:
                    del known[ch]
            # Never guess glyphs for a font whose table disagrees with the page.
            trust = matches > 0 and conflicts * 20 <= matches or not seen
            if known or trust:
                share = len(known) / len(seen) if seen else 0
                faces.append((share, Face(font, buffer, "BMOFont" + hashlib.sha256(buffer).hexdigest()[:12] + f"n{next(_counter)}",
                                  gids=known, trust_cmap=trust, original=True)))
        # Regular and bold can share a family name; the better match goes first.
        faces = [face for _, face in sorted(faces, key=lambda item: -item[0])]
        self._embedded[name] = faces
        return faces

    def base(self, alias: str) -> Face:
        if alias not in self._base:
            self._base[alias] = Face(_base_font(alias), None, alias)
        return self._base[alias]

    def system(self, family: str, bold: bool, italic: bool) -> Face | None:
        key = (family, bold, italic)
        if key not in self._system:
            buffer = system_font(family, bold, italic)
            face = None
            if buffer:
                try:
                    face = Face(fitz.Font(fontbuffer=buffer), buffer,
                                "BMOFont" + hashlib.sha256(buffer[:4096] + family.encode()).hexdigest()[:12] + f"n{next(_counter)}")
                except Exception:
                    face = None
            self._system[key] = face
        return self._system[key]

    def _faces(self, style: Style):
        family, bold, italic = split_name(style.font)
        name_bold, name_italic = bold, italic
        bold = bold or bool(style.flags & 16) or style.bold
        italic = italic or bool(style.flags & 2) or style.italic
        generic = generic_family(style.font, style.flags)
        if style.family == "original":
            name = style.font.split("+")[-1]
            if bold == (name_bold or bool(style.flags & 16)) and italic == (name_italic or bool(style.flags & 2)):
                if name in BASE14:
                    yield self.base(BASE14[name])
                if self.use_embedded:
                    yield from self.embedded(name)
            if family not in ("helvetica", "times", "courier", "glyphlessfont"):
                yield self.system(family, bold, italic)
        elif style.family in _FAMILY_ALIASES:
            generic, bold, italic = style.family, style.bold, style.italic
        else:
            family, bold, italic = _key(style.family), style.bold, style.italic
            yield self.system(family, bold, italic)
            generic = generic_family(style.family)
        yield self.base(_FAMILY_ALIASES[generic][bold + 2 * italic])
        yield self.system(_SYSTEM_EQUIVALENT[generic], bold, italic)
        for coverage in _COVERAGE:
            yield self.system(coverage, bold, italic)
            if bold or italic:
                yield self.system(coverage, False, False)
        if self._cjk is None:
            font = _base_font("cjk")
            self._cjk = Face(font, font.buffer, f"BMOFontcjkn{next(_counter)}")
        yield self._cjk

    def pick(self, style: Style, ch: str) -> Face | None:
        key = (style.font, style.family, style.bold, style.italic, style.flags, ch)
        if key not in self._picked:
            faces = (face for face in self._faces(style) if face)
            if ch.isspace():
                # Spaces may be missing from a subset; keep the paragraph's font.
                self._picked[key] = next(faces, None)
            else:
                self._picked[key] = next((face for face in faces if face.supports(ch)), None)
        return self._picked[key]


# ------------------------------------------------------------- installing
def _subset(face: Face) -> bytes:
    """Keep only the glyphs used, at the same glyph numbers."""
    if face.original or len(face.buffer) < 60_000:
        return face.buffer
    try:
        import logging
        from fontTools import subset
        logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
        options = subset.Options()
        options.retain_gids = True
        options.name_IDs = ["*"]
        options.layout_features = []
        options.hinting = False
        options.notdef_outline = True
        options.drop_tables += ["GSUB", "GPOS", "GDEF", "meta", "DSIG", "STAT", "MERG"]
        font = subset.load_font(io.BytesIO(face.buffer), options)
        subsetter = subset.Subsetter(options)
        subsetter.populate(gids=sorted(set(face.used.values())), unicodes=[ord(ch) for ch in face.used])
        subsetter.subset(font)
        out = io.BytesIO()
        subset.save_font(font, out, options)
        return out.getvalue()
    except Exception:
        return face.buffer


def _to_unicode(face: Face) -> bytes:
    pairs: dict[int, str] = {}
    for ch, gid in face.used.items():
        pairs.setdefault(gid, ch)
    rows = [f"<{gid:04x}> <{ch.encode('utf-16-be').hex()}>" for gid, ch in sorted(pairs.items()) if gid]
    out = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
           "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
           "1 begincodespacerange", "<0000> <ffff>", "endcodespacerange"]
    for start in range(0, len(rows), 100):
        chunk = rows[start:start + 100]
        out += [f"{len(chunk)} beginbfchar", *chunk, "endbfchar"]
    out += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(out).encode("ascii")


def install(page: fitz.Page, face: Face) -> None:
    """Add *face* to the page's fonts; call after every string is encoded."""
    if face.buffer is None:
        page.insert_font(fontname=face.alias)
        return
    doc = page.parent
    xref = page.insert_font(fontname=face.alias, fontbuffer=_subset(face))
    # The embedded program may have no character table of its own, so state the
    # text explicitly: copy, search and later edits all depend on it.
    stream = _to_unicode(face)
    kind, value = doc.xref_get_key(xref, "ToUnicode")
    if kind == "xref":
        doc.update_stream(int(value.split()[0]), stream)
    else:
        new = doc.get_new_xref()
        doc.update_object(new, "<<>>")
        doc.update_stream(new, stream)
        doc.xref_set_key(xref, "ToUnicode", f"{new} 0 R")
