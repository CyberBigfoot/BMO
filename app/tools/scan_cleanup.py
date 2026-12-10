"""Previewable cleanup of scanned pages without rebuilding the PDF catalog."""
import io
import fitz
import numpy as np
from PIL import Image, ImageOps, ImageFilter


def estimate_skew(image):
    sample = image.convert("L")
    sample.thumbnail((700, 700))
    def score(angle):
        rotated = sample.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        ink = np.asarray(rotated) < 150
        return float(np.var(ink.sum(axis=1)))
    candidates = [(score(float(angle)), float(angle)) for angle in np.arange(-5, 5.01, .25)]
    best, angle = max(candidates)
    return angle if best > score(0)*1.05 else 0.0


def clean_image(image, *, mode="grayscale", deskew=True, rotation=0):
    if rotation not in (0, 90, 180, 270):
        raise ValueError("Choose a 0, 90, 180 or 270 degree orientation correction.")
    if rotation:
        image = image.rotate(rotation, expand=True, fillcolor="white")
    gray = ImageOps.autocontrast(image.convert("L"), cutoff=.5)
    if deskew:
        angle = estimate_skew(gray)
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor="white")
        gray = ImageOps.autocontrast(image.convert("L"), cutoff=.5)
    if mode == "black_white":
        return gray.filter(ImageFilter.MedianFilter(3)).point(lambda p: 255 if p > 180 else 0).convert("RGB")
    if mode == "grayscale":
        return gray.convert("RGB")
    return image.convert("RGB")


def clean_document(doc, report, cancelled, *, mode="grayscale", deskew=True, rotation=0, dpi=200):
    if not 100 <= dpi <= 400:
        raise ValueError("Scan cleanup supports 100–400 DPI.")
    with fitz.open(stream=doc.tobytes(), filetype="pdf") as copy:
        count = 0
        for page in copy:
            if cancelled() or report(page.number, len(copy), "Preparing scan cleanup preview"):
                raise InterruptedError("Scan cleanup cancelled")
            if page.get_text().strip():
                continue
            # Include inline scan images, which have no image-resource xref.
            if not page.get_image_info():
                continue
            if list(page.annots()) or list(page.widgets() or []) or page.get_links():
                raise ValueError(f"Page {page.number+1} has annotations, links or fields. Clean the scan before adding interactive content.")
            if copy.xref_get_key(copy.pdf_catalog(), "StructTreeRoot")[0] != "null":
                raise ValueError("Cleanup of tagged scanned pages requires structure remediation and is not supported here.")
            scale = dpi/72
            if page.rect.width*page.rect.height*scale*scale > 40_000_000:
                raise ValueError("A scan exceeds the 40-megapixel cleanup limit. Choose a lower DPI.")
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False, annots=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            cleaned = clean_image(image, mode=mode, deskew=deskew, rotation=rotation)
            buffer = io.BytesIO()
            cleaned.save(buffer, "PNG")
            width, height = page.rect.width, page.rect.height
            if rotation in (90, 270):
                width, height = height, width
            page.set_rotation(0)
            page.set_mediabox(fitz.Rect(0, 0, width, height))
            page.set_cropbox(page.mediabox)
            contents = copy.get_new_xref()
            copy.update_object(contents, "<<>>")
            copy.update_stream(contents, b"")
            page.set_contents(contents)
            page.insert_image(page.rect, stream=buffer.getvalue())
            count += 1
        return copy.tobytes(garbage=4, deflate=True), count
