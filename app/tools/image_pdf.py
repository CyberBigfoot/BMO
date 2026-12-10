"""Create a local PDF from one or more raster images.

The module deliberately returns PDF bytes first, which lets the UI either open
the new document in an unsaved tab via :meth:`DocumentState.load_bytes` or
write it straight to disk.  It has no Qt dependency, so it is also useful for
batch and command-line entry points.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Iterable, Literal

import fitz
from PIL import Image, ImageOps, UnidentifiedImageError


Orientation = Literal["auto", "portrait", "landscape"]
PageSize = str | tuple[float, float] | None

DEFAULT_IMAGE_DPI = 150.0
DEFAULT_MARGIN = 18.0  # quarter inch, in PDF points
MAX_PAGE_POINTS = 14_400.0  # PDF's practical 200-inch page limit


@dataclass(frozen=True)
class ImagePdfResult:
    """The in-memory PDF and the page sizes selected for its images."""

    data: bytes
    image_count: int
    page_sizes: tuple[tuple[float, float], ...]


def _valid_orientation(orientation: str) -> Orientation:
    value = orientation.lower()
    if value not in {"auto", "portrait", "landscape"}:
        raise ValueError("orientation must be 'auto', 'portrait', or 'landscape'")
    return value  # type: ignore[return-value]


def _paper_size(page_size: PageSize) -> tuple[float, float] | None:
    """Resolve a named/custom paper size, or ``None`` for image-sized pages."""
    if page_size is None or (isinstance(page_size, str) and page_size.lower() == "auto"):
        return None

    if isinstance(page_size, str):
        sizes = fitz.paper_sizes()
        size = sizes.get(page_size.lower())
        if size is None:
            raise ValueError(f"Unknown paper size: {page_size!r}")
        width, height = float(size[0]), float(size[1])
    else:
        if len(page_size) != 2:
            raise ValueError("Custom page_size must be a (width, height) pair in points")
        width, height = float(page_size[0]), float(page_size[1])

    if width <= 0 or height <= 0:
        raise ValueError("Page dimensions must be positive")
    if width > MAX_PAGE_POINTS or height > MAX_PAGE_POINTS:
        raise ValueError(f"Page dimensions may not exceed {MAX_PAGE_POINTS:g} points")
    return width, height


def _image_dpi(image: Image.Image, fallback_dpi: float) -> tuple[float, float]:
    raw_dpi = image.info.get("dpi")
    if isinstance(raw_dpi, (tuple, list)) and len(raw_dpi) >= 2:
        try:
            x_dpi, y_dpi = float(raw_dpi[0]), float(raw_dpi[1])
            if x_dpi > 0 and y_dpi > 0:
                return x_dpi, y_dpi
        except (TypeError, ValueError):
            pass
    return fallback_dpi, fallback_dpi


def _png_bytes(path: Path) -> tuple[bytes, int, int, float, float]:
    """Load an image, honor EXIF orientation, and return a PDF-safe PNG."""
    try:
        with Image.open(path) as source:
            source.load()
            image = ImageOps.exif_transpose(source)
            image.load()
            dpi_x, dpi_y = _image_dpi(image, DEFAULT_IMAGE_DPI)

            # PNG cannot encode CMYK and palette transparency is easiest to
            # preserve when expanded to RGBA.  Keeping RGB/gray images as-is
            # avoids an unnecessary alpha channel in the generated PDF.
            if image.mode == "P" and "transparency" in image.info:
                image = image.convert("RGBA")
            elif image.mode == "LA":
                image = image.convert("RGBA")
            elif image.mode not in {"RGB", "RGBA", "L"}:
                image = image.convert("RGB")

            stream = BytesIO()
            image.save(stream, format="PNG")
            return stream.getvalue(), image.width, image.height, dpi_x, dpi_y
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError(f"Cannot read image: {path}") from exc


def _orient(width: float, height: float, orientation: Orientation) -> tuple[float, float]:
    if orientation == "portrait" and width > height:
        return height, width
    if orientation == "landscape" and height > width:
        return height, width
    return width, height


def _image_page_size(
    width_px: int,
    height_px: int,
    dpi_x: float,
    dpi_y: float,
    margin: float,
    orientation: Orientation,
) -> tuple[float, float]:
    """Choose a page that preserves the image's physical size plus margins."""
    width = width_px * 72.0 / dpi_x + 2 * margin
    height = height_px * 72.0 / dpi_y + 2 * margin
    width, height = _orient(width, height, orientation)

    largest = max(width, height)
    if largest > MAX_PAGE_POINTS:
        scale = MAX_PAGE_POINTS / largest
        width *= scale
        height *= scale
    return width, height


def build_image_pdf(
    image_paths: Iterable[str | Path],
    *,
    page_size: PageSize = "auto",
    orientation: Orientation = "auto",
    margin: float = DEFAULT_MARGIN,
) -> ImagePdfResult:
    """Build an in-memory PDF from images in their supplied order.

    ``page_size`` accepts ``"auto"`` (the default), any PyMuPDF paper name
    such as ``"letter"`` or ``"a4"``, or a ``(width, height)`` pair in PDF
    points.  With ``"auto"``, each page matches the image's embedded physical
    size (falling back to 150 DPI) plus a quarter-inch margin.  A fixed paper
    size contains each image without cropping; ``orientation="auto"`` matches
    the paper orientation to each image.
    """
    paths = [Path(value) for value in image_paths]
    if not paths:
        raise ValueError("Choose at least one image")
    if margin < 0:
        raise ValueError("margin must not be negative")

    orientation = _valid_orientation(orientation)
    fixed_size = _paper_size(page_size)
    document = fitz.open()
    page_sizes: list[tuple[float, float]] = []
    try:
        for path in paths:
            stream, pixels_w, pixels_h, dpi_x, dpi_y = _png_bytes(path)
            if fixed_size is None:
                page_w, page_h = _image_page_size(
                    pixels_w, pixels_h, dpi_x, dpi_y, margin, orientation)
            else:
                page_w, page_h = _orient(*fixed_size, orientation)
                if orientation == "auto" and (pixels_w > pixels_h) != (page_w > page_h):
                    page_w, page_h = page_h, page_w

            if page_w <= 2 * margin or page_h <= 2 * margin:
                raise ValueError("margin leaves no room for an image on the page")

            page = document.new_page(width=page_w, height=page_h)
            target = fitz.Rect(margin, margin, page_w - margin, page_h - margin)
            page.insert_image(target, stream=stream, keep_proportion=True)
            page_sizes.append((page_w, page_h))

        return ImagePdfResult(
            data=document.tobytes(garbage=3, deflate=True),
            image_count=len(paths),
            page_sizes=tuple(page_sizes),
        )
    finally:
        document.close()


def image_pdf_bytes(
    image_paths: Iterable[str | Path],
    *,
    page_size: PageSize = "auto",
    orientation: Orientation = "auto",
    margin: float = DEFAULT_MARGIN,
) -> bytes:
    """Convenience wrapper for callers that only need bytes for a new tab."""
    return build_image_pdf(
        image_paths, page_size=page_size, orientation=orientation, margin=margin
    ).data


def save_image_pdf(
    image_paths: Iterable[str | Path],
    out_path: str | Path,
    *,
    page_size: PageSize = "auto",
    orientation: Orientation = "auto",
    margin: float = DEFAULT_MARGIN,
) -> Path:
    """Build the PDF and save it locally, creating its parent folder if needed."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(
        image_pdf_bytes(
            image_paths,
            page_size=page_size,
            orientation=orientation,
            margin=margin,
        )
    )
    return out_path
