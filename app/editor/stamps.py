"""Stamps, as Acrobat and Foxit offer them.

* **Standard** business stamps (Approved, Draft, Confidential…).
* **Dynamic** stamps that carry the stamper's name and the date and time.
* **Sign here** banners that show a signer where to sign or initial.
* **Custom** stamps from the user's own pictures (a seal, a logo, a signature),
  kept in a small library under ``%AppData%\\BMO\\stamps``.

Every stamp is a real PDF Stamp annotation (a comment): it can be moved,
deleted, listed with the other comments and seen in other PDF readers.
"""
from __future__ import annotations

import datetime
import shutil
from pathlib import Path

import fitz
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as annot
from app.utils.paths import appdata_dir

STANDARD = ("APPROVED", "NOT APPROVED", "DRAFT", "FINAL", "COMPLETED", "CONFIDENTIAL",
            "FOR PUBLIC RELEASE", "EXPERIMENTAL", "VOID")
DYNAMIC = ("APPROVED", "REVIEWED", "RECEIVED", "REVISED", "CONFIDENTIAL")
SIGN_HERE = ("SIGN HERE", "INITIAL HERE", "WITNESS", "ACCEPTED", "REJECTED")

#: Picker categories and the kind of stamp each holds.
CATEGORIES = {"Standard": "standard", "Dynamic": "dynamic", "Sign here": "sign_here",
              "Custom": "image"}
IMAGE_TYPES = (".png", ".jpg", ".jpeg")
DEFAULT = {"kind": "standard", "label": "APPROVED"}


def catalog(kind: str) -> list[dict]:
    """The stamps of one kind, as choices for :func:`place`."""
    if kind == "image":
        return [{"kind": "image", "label": path.stem, "path": str(path)}
                for path in image_stamps()]
    labels = {"standard": STANDARD, "dynamic": DYNAMIC, "sign_here": SIGN_HERE}.get(kind, ())
    return [{"kind": kind, "label": label} for label in labels]


def title(choice: dict) -> str:
    """How the picker names a stamp."""
    label = str(choice.get("label", ""))
    if choice.get("kind") == "image":
        return label
    named = label.title().replace("For Public", "For public").replace("Not Approved", "Not approved")
    named = named.replace("Sign Here", "Sign here").replace("Initial Here", "Initial here")
    return named + (" (with name and time)" if choice.get("kind") == "dynamic" else "")


# ------------------------------------------------------------------ choice
def valid(choice) -> bool:
    if not isinstance(choice, dict):
        return False
    kind, label = choice.get("kind"), choice.get("label")
    if kind == "image":
        path = choice.get("path")
        return isinstance(path, str) and Path(path).is_file()
    return any(c["label"] == label for c in catalog(kind)) if isinstance(kind, str) else False


def current_choice() -> dict:
    """The stamp the Stamp tool places next (the last one picked)."""
    from app.state.settings import get_settings
    choice = get_settings().get("last_stamp", {})
    return dict(choice) if valid(choice) else dict(DEFAULT)


def set_choice(choice: dict) -> None:
    from app.state.settings import get_settings
    if valid(choice):
        get_settings().set("last_stamp", dict(choice))


def stamper_name() -> str:
    """The name dynamic stamps show: the one set in the Stamp panel, else the
    Windows user name."""
    from app.state.settings import get_settings
    return str(get_settings().get("stamp_name", "") or "").strip() or annot._author()


def initials_of(name: str) -> str:
    """"Pat Q. Example" → "PQE"; a single word gives its first letter."""
    letters = [part[0] for part in str(name).replace(".", " ").split() if part[:1].isalpha()]
    return "".join(letters).upper()[:4]


def dynamic_detail(name: str, when: datetime.datetime | None = None) -> str:
    when = when or datetime.datetime.now()
    clock = when.strftime("%I:%M %p").lstrip("0")
    return f"By {name} at {clock}, {when:%b} {when.day}, {when.year}"


# ----------------------------------------------------------------- library
def library_dir() -> Path:
    path = appdata_dir() / "stamps"
    path.mkdir(parents=True, exist_ok=True)
    return path


def image_stamps() -> list[Path]:
    try:
        return sorted((p for p in library_dir().iterdir()
                       if p.is_file() and p.suffix.lower() in IMAGE_TYPES),
                      key=lambda p: p.name.casefold())
    except OSError:
        return []


def add_image(source) -> Path:
    """Copy a picture into the stamp library; raises ValueError if it is not
    a PNG or JPEG BMO can read."""
    source = Path(source)
    if source.suffix.lower() not in IMAGE_TYPES:
        raise ValueError("Choose a PNG or JPEG picture.")
    try:
        picture = fitz.Pixmap(source.read_bytes())
    except Exception as exc:
        raise ValueError("BMO couldn't read this picture. It may be damaged, or not really a "
                         "PNG or JPEG.") from exc
    if picture.width < 1 or picture.height < 1:
        raise ValueError("This picture is empty.")
    folder = library_dir()
    target = folder / source.name
    number = 2
    while target.exists():
        target = folder / f"{source.stem} ({number}){source.suffix}"
        number += 1
    shutil.copyfile(source, target)
    return target


def remove_image(path) -> bool:
    """Delete a picture from the library (never a file outside it)."""
    path = Path(path)
    try:
        if path.resolve().parent != library_dir().resolve():
            return False
        path.unlink()
        return True
    except OSError:
        return False


# --------------------------------------------------------------- placing
def place(page: fitz.Page, point: fitz.Point, choice: dict, *, color: QColor | None = None,
          opacity: float = 1.0, name: str | None = None,
          when: datetime.datetime | None = None) -> fitz.Annot:
    """Place *choice* with its top-left at *point* (unrotated page space).

    *color* overrides the stamp's own color (pictures keep theirs).
    """
    kind, label = choice.get("kind"), str(choice.get("label", ""))
    if kind == "image":
        path = Path(choice["path"])
        return annot.add_image_stamp_annot(page, point, path.read_bytes(), name=path.stem,
                                           opacity=opacity)
    if kind == "dynamic":
        detail = dynamic_detail(name or stamper_name(), when)
        return annot.add_vector_stamp(page, point, label, detail, color=color, opacity=opacity)
    if kind == "sign_here":
        return annot.add_vector_stamp(page, point, label, shape="arrow", color=color,
                                      opacity=opacity)
    return annot.add_stamp(page, point, label, color or annot.stamp_color(label), opacity)


def preview_png(choice: dict, *, zoom: float = 1.5, name: str | None = None) -> bytes:
    """A picture of the stamp for the picker (transparent background)."""
    with fitz.open() as doc:
        page = doc.new_page(width=420, height=200)
        stamp = place(page, fitz.Point(4, 4), choice, name=name)
        clip = fitz.Rect(stamp.rect) + (-2, -2, 2, 2)
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=True).tobytes("png")
