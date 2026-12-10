"""Render BMO's original vector document monogram into platform icons."""
import io
from pathlib import Path
from PIL import Image
from PyQt6.QtCore import Qt, QByteArray, QBuffer, QIODevice
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

root = Path(__file__).resolve().parents[1]
renderer = QSvgRenderer(str(root/"assets/bmo-logo.svg"))
image = QImage(512, 512, QImage.Format.Format_ARGB32)
image.fill(Qt.GlobalColor.transparent)
painter = QPainter(image)
renderer.render(painter)
painter.end()
png = root/"assets/bmo-pdf-logo.png"
image.save(str(png), "PNG")
with Image.open(png) as source:
    source.save(root/"assets/bmo_icon.ico", sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
