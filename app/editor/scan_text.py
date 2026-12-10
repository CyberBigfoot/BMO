"""Edit words in a scan so the change is visible on the page.

Recognized (OCR) text is an invisible layer over a picture. When someone edits
it, they expect the page itself to change. This works out how the printed words
look (typeface, weight, size and ink color), paints the paper back over them and
sets the new words in the closest matching font.

The scan's own pixels stay underneath the patch. Removing confidential content
is what redaction is for, and the editor says so.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import io
import math
from functools import lru_cache
from statistics import median

import fitz
import numpy as np
from PIL import Image, ImageFilter

from app.editor import fonts, paragraphs
from app.editor.paragraphs import TextBlock, TextRun

_CANDIDATES = {"helv": "Helvetica", "hebo": "Helvetica-Bold", "tiro": "Times-Roman",
               "tibo": "Times-Bold", "cour": "Courier", "cobo": "Courier-Bold"}
_DPI = 200


@dataclass
class ScanLook:
    """A visible stand-in for a recognized paragraph, and the patch behind it."""

    block: TextBlock
    patch: bytes
    patch_rect: tuple


def _render(page, rect, dpi=_DPI):
    """Page pixels under *rect* without any hidden text or annotations."""
    scale = dpi / 72
    area = max(1.0, rect.get_area())
    scale = min(scale, math.sqrt(16_000_000 / area))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect, colorspace=fitz.csRGB,
                          alpha=False, annots=False)
    image = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    return image.reshape(pix.height, pix.width, 3).copy(), scale, fitz.Point(pix.x / scale, pix.y / scale)


def _otsu(values):
    histogram = np.bincount(values.ravel(), minlength=256).astype(float)
    total = histogram.sum()
    cumulative = np.cumsum(histogram)
    weighted = np.cumsum(histogram * np.arange(256))
    inside = cumulative * (total - cumulative)
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (weighted[-1] * cumulative / total - weighted) ** 2 / inside
    return int(np.nanargmax(np.where(inside > 0, between, -1)))


def _ink(gray):
    """Boolean ink mask and whether the ink is darker than the paper."""
    threshold = _otsu(gray)
    dark = gray <= threshold
    if dark.mean() <= .5:
        return dark, True
    return ~dark, False


def _tight(mask):
    """The inked part of *mask* and the row and column where it starts."""
    rows, columns = np.where(mask.any(1))[0], np.where(mask.any(0))[0]
    if not len(rows) or not len(columns):
        return None, 0, 0
    return mask[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1], int(rows[0]), int(columns[0])


def _without_specks(mask):
    """Drop stray rows and columns (dust, rules) at the edges of a line."""
    need = max(1, .004 * mask.shape[1])
    rows = np.where(mask.sum(1) > need)[0]
    if not len(rows):
        return mask
    out = np.zeros_like(mask)
    out[rows[0]:rows[-1] + 1] = mask[rows[0]:rows[-1] + 1]
    return out


def _signature(mask, size=(360, 36)):
    image = Image.fromarray((mask * 255).astype(np.uint8)).resize(size, Image.Resampling.BOX)
    values = np.asarray(image.filter(ImageFilter.GaussianBlur(1)), float)
    values -= values.mean()
    norm = np.linalg.norm(values)
    return values / norm if norm else values


@lru_cache(maxsize=256)
def _typeset(text, alias, size):
    """(ink mask, rows from its top to the baseline) of text in a standard font."""
    font = fitz.Font(fontname=alias)
    with fitz.open() as doc:
        page = doc.new_page(width=font.text_length(text, size) + 2 * size, height=size * 3)
        page.insert_text((size, size * 2), text, fontname=alias, fontsize=size)
        pix = page.get_pixmap(colorspace=fitz.csGRAY, alpha=False)
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    mask, top, _ = _tight(gray < 128)
    return mask, size * 2 - top


def _cp1252(text):
    return text.encode("cp1252", "ignore").decode("cp1252")


def _drawn_size(printed):
    return max(16, min(90, round(printed.shape[0] * 1.2)))


def _match_font(samples) -> str:
    """The standard font whose shapes are closest to the printed lines."""
    scores = dict.fromkeys(_CANDIDATES, 0.0)
    for text, mask in samples:
        printed, _, _ = _tight(mask)
        if printed is None or printed.shape[0] < 6:
            continue
        target = _signature(printed)
        ratio = printed.shape[1] / printed.shape[0]
        for alias in scores:
            drawn, _ = _typeset(text, alias, _drawn_size(printed))
            if drawn is None:
                continue
            shape = abs(math.log(max(.01, drawn.shape[1] / drawn.shape[0] / ratio)))
            # Weight shows in how much of the line is inked.
            weight = abs(math.log(max(.02, drawn.mean()) / max(.02, printed.mean())))
            scores[alias] += float((_signature(drawn) * target).sum()) - .5 * shape - .25 * weight
    return max(scores, key=scores.get)


def _measure(text, mask, alias):
    """(font size, baseline row, left column) of a printed line, in pixels."""
    printed, top, left = _tight(mask)
    if printed is None or printed.shape[0] < 4:
        return None
    size = _drawn_size(printed)
    drawn, above = _typeset(text, alias, size)
    if drawn is None:
        return None
    by_width = printed.shape[1] / drawn.shape[1]
    by_height = printed.shape[0] / drawn.shape[0]
    # Width averages many letters; a short word has too few to rely on.
    share = min(1.0, len(text) / 8)
    scale = by_width if share == 1.0 else by_width * share + by_height * (1 - share)
    return size * scale, top + above * by_height, left


def _local_paper(pixels, hidden, radius):
    """Average surroundings of every pixel, ignoring *hidden* ones."""
    keep = (~hidden).astype(np.float64)

    def box(values):
        total = np.pad(values.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        h, w = values.shape
        y0, y1 = np.clip(np.arange(h) - radius, 0, h), np.clip(np.arange(h) + radius + 1, 0, h)
        x0, x1 = np.clip(np.arange(w) - radius, 0, w), np.clip(np.arange(w) + radius + 1, 0, w)
        return total[np.ix_(y1, x1)] - total[np.ix_(y0, x1)] - total[np.ix_(y1, x0)] + total[np.ix_(y0, x0)]

    weight = box(keep)
    out = np.empty(pixels.shape, np.float64)
    for channel in range(3):
        values = pixels[:, :, channel].astype(np.float64)
        average = values[~hidden].mean() if (~hidden).any() else 255.0
        out[:, :, channel] = np.where(weight > 0, box(values * keep) / np.maximum(weight, 1), average)
    return out


def _oriented(array, rotation):
    """Turn page pixels so sideways text reads left to right."""
    return np.rot90(array, {0: 0, 90: -1, 180: 2, 270: 1}[rotation])


def appearance(page: fitz.Page, block: TextBlock) -> ScanLook:
    """How a recognized paragraph looks in the scan. *page* must be unrotated."""
    rect = fitz.Rect(block.rect)
    pad = max(1.5, .18 * block.size)
    area = (rect + (-pad, -pad, pad, pad)) & (page.rect * page.derotation_matrix)
    pixels, scale, origin = _render(page, area)
    gray = np.asarray(Image.fromarray(pixels).convert("L"))
    mask, dark_ink = _ink(gray)

    # Only ink inside recognized words is text; leave rules and pictures alone.
    words = np.zeros(mask.shape, bool)
    grow = max(1, round(.1 * block.size * scale))
    for bbox in block.spans:
        x0, y0, x1, y1 = [int(round(v)) for v in ((bbox[0] - origin.x) * scale, (bbox[1] - origin.y) * scale,
                                                  (bbox[2] - origin.x) * scale, (bbox[3] - origin.y) * scale)]
        words[max(0, y0 - grow):y1 + grow, max(0, x0 - grow):x1 + grow] = True
    ink = mask & words

    # ---- paper: fill the letters from their surroundings, keeping any shading
    halo = max(3, (round(.09 * block.size * scale) | 1) + 2)
    spread = np.asarray(Image.fromarray((ink * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(halo))) > 0
    paper = _local_paper(pixels, spread, max(4, round(.5 * block.size * scale)))
    grain = pixels[~spread].astype(float) - paper[~spread] if (~spread).any() else np.zeros((1, 3))
    noise = np.random.default_rng(0).normal(0, 1, pixels.shape[:2])[:, :, None] * min(6.0, float(np.median(np.abs(grain))) * 1.48)
    filled = np.where(spread[:, :, None], np.clip(paper + noise, 0, 255), pixels).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(filled).save(buffer, "JPEG", quality=92, subsampling=0)
    patch_rect = (origin.x, origin.y, origin.x + pixels.shape[1] / scale, origin.y + pixels.shape[0] / scale)

    # ---- ink color: the core of the strokes, not their blurred edges
    if ink.any():
        tones = gray[ink]
        cut = np.percentile(tones, 30 if dark_ink else 70)
        core = pixels[ink & ((gray <= cut) if dark_ink else (gray >= cut))]
        r, g, b = (int(v) for v in np.median(core, axis=0))
        if max(r, g, b) < 24:
            r = g = b = 0
        color = r << 16 | g << 8 | b
    else:
        color = 0

    # ---- typeface, size and baseline, measured from the ink itself
    def line_ink(box):
        x0, y0, x1, y1 = [int(round(v)) for v in ((box[0] - origin.x) * scale, (box[1] - origin.y) * scale,
                                                  (box[2] - origin.x) * scale, (box[3] - origin.y) * scale)]
        # OCR boxes stop at the baseline or clip tall letters, so look around them.
        slack = max(1, round(.12 * block.size * scale))
        if block.rotation in (0, 180):
            y0, y1 = y0 - slack, y1 + slack
        else:
            x0, x1 = x0 - slack, x1 + slack
        x0, y0 = max(0, x0 - 1), max(0, y0 - 1)
        part = _oriented(ink[y0:y1 + 1, x0:x1 + 1], block.rotation)
        return _without_specks(part), x0, y0

    readable = [(box, _cp1252(text).strip()) for box, text in block.lines]
    readable = [(box, text) for box, text in readable if text]
    samples = []
    for box, text in sorted(readable, key=lambda item: -len(item[1]))[:2]:
        part, _, _ = line_ink(box)
        samples.append((text[:90], part if len(text) <= 90 else part[:, :int(part.shape[1] * 90 / len(text))]))
    alias = _match_font(samples) if samples else "helv"
    sizes, first_baseline = [], None
    for number, (box, text) in enumerate(readable[:6]):
        part, x0, y0 = line_ink(box)
        found = _measure(text, part, alias)
        if found is None:
            continue
        sizes.append(found[0] / scale)
        if box == block.lines[0][0]:
            # Position of the baseline below the top of the box, as it is read.
            height = part.shape[0]
            edge = {0: (y0 / scale + origin.y) - rect.y0, 90: (x0 / scale + origin.x) - rect.x0,
                    180: rect.y1 - ((y0 + height) / scale + origin.y),
                    270: rect.x1 - ((x0 + height) / scale + origin.x)}[block.rotation]
            first_baseline = edge + found[1] / scale
    size = median(sizes) if sizes else block.size
    # A misread or stretched line must not produce absurd type.
    size = round(min(max(size, .6 * block.size), 1.7 * block.size) * 4) / 4
    if first_baseline is None or not .4 * size < first_baseline < 1.8 * size:
        first_baseline = block.baseline

    pitch = block.lineheight * block.size
    visible = replace(
        block, font=_CANDIDATES[alias], size=size, color=color, flags=0,
        runs=[TextRun(block.text, _CANDIDATES[alias], size, color)],
        baseline=first_baseline,
        lineheight=min(3.0, max(.8, pitch / size)) if len(block.lines) > 1 else 1.2)
    return ScanLook(visible, buffer.getvalue(), patch_rect)


def apply(editor, plan, look: ScanLook) -> None:
    """Remove the hidden words, cover the printed ones and draw the new text."""
    from app.editor.text_layout import paint
    page = editor.page
    editor.erase()
    page.insert_image(fitz.Rect(look.patch_rect), stream=look.patch, overlay=True, keep_proportion=False)
    if plan is not None:
        paint(page, plan.rect, editor.block.rotation, plan.layout, invisible=False)
