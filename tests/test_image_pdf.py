"""Image-to-PDF creation workflow (app.tools.image_pdf)."""
from __future__ import annotations

import fitz
import pytest
from PIL import Image

from app.tools import image_pdf


def _image(path, size, color):
    Image.new("RGB", size, color).save(path)
    return path


def test_build_image_pdf_preserves_order_and_auto_orientation(tmp_path):
    portrait = _image(tmp_path / "portrait.png", (300, 600), "red")
    landscape = _image(tmp_path / "landscape.png", (600, 300), "blue")

    result = image_pdf.build_image_pdf([portrait, landscape])
    assert result.image_count == 2
    assert len(result.page_sizes) == 2

    document = fitz.open("pdf", result.data)
    try:
        assert document.page_count == 2
        assert document[0].rect.height > document[0].rect.width
        assert document[1].rect.width > document[1].rect.height
        assert len(document[0].get_images(full=True)) == 1
        assert len(document[1].get_images(full=True)) == 1
    finally:
        document.close()


def test_fixed_paper_size_obeys_orientation_and_margin(tmp_path):
    source = _image(tmp_path / "wide.png", (600, 300), "green")
    data = image_pdf.image_pdf_bytes(
        [source], page_size="letter", orientation="portrait", margin=36
    )
    document = fitz.open("pdf", data)
    try:
        page = document[0]
        assert (page.rect.width, page.rect.height) == (612.0, 792.0)
        image_rect = page.get_image_rects(page.get_images(full=True)[0][0])[0]
        assert image_rect.x0 >= 36 and image_rect.y0 >= 36
        assert image_rect.x1 <= 576 and image_rect.y1 <= 756
    finally:
        document.close()


def test_save_image_pdf_writes_parent_directory(tmp_path):
    source = _image(tmp_path / "one.png", (100, 100), "black")
    output = image_pdf.save_image_pdf([source], tmp_path / "created" / "scan.pdf")
    assert output.exists()
    document = fitz.open(str(output))
    try:
        assert document.page_count == 1
    finally:
        document.close()


def test_build_image_pdf_rejects_empty_or_invalid_options(tmp_path):
    source = _image(tmp_path / "one.png", (100, 100), "black")
    with pytest.raises(ValueError, match="at least one"):
        image_pdf.build_image_pdf([])
    with pytest.raises(ValueError, match="Unknown paper"):
        image_pdf.build_image_pdf([source], page_size="made-up")
    with pytest.raises(ValueError, match="orientation"):
        image_pdf.build_image_pdf([source], orientation="sideways")
    with pytest.raises(ValueError, match="no room"):
        image_pdf.build_image_pdf([source], page_size=(100, 100), margin=50)
