from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

from fileio.images import to_array, to_qimage


@dataclass(frozen=True)
class TextSettings:
    content: str = ""
    position: str = "右下"
    size: int = 4
    opacity: int = 100
    color: str = "#ffffff"
    custom_position: tuple[float, float] | None = None


def annotation_layout(settings: TextSettings, width: int, height: int):
    content = settings.content.strip()
    margin = min(width, height) * 0.035
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(max(1, round(min(width, height) * settings.size / 100)))
    metrics = QFontMetricsF(font)
    available = max(1, width - 2 * margin)
    advance = metrics.horizontalAdvance(content)
    if advance > available:
        font.setPixelSize(max(1, int(font.pixelSize() * available / advance)))
        metrics = QFontMetricsF(font)
        advance = metrics.horizontalAdvance(content)

    offset = max(1, font.pixelSize() * 0.04)
    ink = metrics.tightBoundingRect(content).united(QRectF(0, -metrics.ascent(), advance, metrics.height()))
    x, y = margin, margin
    if settings.position == "居中":
        x = (width - advance) / 2
        y = (height - metrics.height()) / 2
    elif settings.position.startswith("右"):
        x = width - margin - advance
    if settings.position.endswith("下"):
        y = height - margin - metrics.height()
    space = QPointF(max(0, width - ink.width() - offset), max(0, height - ink.height() - offset))
    if settings.custom_position is None:
        baseline = QPointF(max(0, x), y + metrics.ascent())
    else:
        u, v = settings.custom_position
        baseline = QPointF(u * space.x(), v * space.y()) - ink.topLeft()
    return font, baseline, ink.translated(baseline), space, offset


def paint_annotation(painter, settings, layout):
    font, baseline, _, _, offset = layout
    painter.setFont(font)
    painter.setOpacity(settings.opacity / 100)
    painter.setPen(QColor(15, 18, 22, 160))
    painter.drawText(baseline + QPointF(offset, offset), settings.content.strip())
    painter.setPen(QColor(settings.color))
    painter.drawText(baseline, settings.content.strip())


def add_overlays(image: np.ndarray, text: TextSettings, watermark: TextSettings) -> np.ndarray:
    if not (text.content.strip() or watermark.content.strip()):
        return image
    canvas = to_qimage(image)
    width, height = canvas.width(), canvas.height()
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    try:
        for settings in (text, watermark):
            if settings.content.strip():
                paint_annotation(painter, settings, annotation_layout(settings, width, height))
    finally:
        painter.end()
    return to_array(canvas)
