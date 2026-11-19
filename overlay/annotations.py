from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

from fileio.images import to_array, to_qimage


@dataclass(frozen=True)
class TextSettings:
    content: str = ""
    position: str = "右下"
    size: int = 4
    opacity: int = 100
    color: str = "#ffffff"


def add_overlays(image: np.ndarray, text: TextSettings, watermark: TextSettings) -> np.ndarray:
    if not (text.content.strip() or watermark.content.strip()):
        return image
    canvas = to_qimage(image)
    width, height = canvas.width(), canvas.height()
    margin = min(width, height) * 0.035
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    try:
        for settings in (text, watermark):
            content = settings.content.strip()
            if not content:
                continue
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(max(1, round(min(width, height) * settings.size / 100)))
            metrics = QFontMetricsF(font)
            available = max(1, width - 2 * margin)
            advance = metrics.horizontalAdvance(content)
            if advance > available:
                font.setPixelSize(max(1, int(font.pixelSize() * available / advance)))
                metrics = QFontMetricsF(font)
                advance = metrics.horizontalAdvance(content)
            painter.setFont(font)
            x = margin
            if settings.position == "居中":
                x = (width - advance) / 2
            elif settings.position.startswith("右"):
                x = width - margin - advance
            y = margin + metrics.ascent()
            if settings.position == "居中":
                y = (height + metrics.ascent() - metrics.descent()) / 2
            elif settings.position.endswith("下"):
                y = height - margin - metrics.descent()
            point = QPointF(max(0, x), y)
            painter.setOpacity(settings.opacity / 100)
            painter.setPen(QColor(15, 18, 22, 160))
            offset = max(1, font.pixelSize() * 0.04)
            painter.drawText(point + QPointF(offset, offset), content)
            painter.setPen(QColor(settings.color))
            painter.drawText(point, content)
    finally:
        painter.end()
    return to_array(canvas)
