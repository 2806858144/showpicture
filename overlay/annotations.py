from dataclasses import dataclass, replace

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from fileio.images import to_array, to_qimage

TEXT_MAX_SIZE = 50


def annotation_coordinates(space: QPointF, point: QPointF) -> tuple[float, float]:
    u = max(0, min(1, point.x() / space.x())) if space.x() else 0
    v = max(0, min(1, point.y() / space.y())) if space.y() else 0
    return u, v


@dataclass(frozen=True)
class TextStyle:
    family: str = ""
    bold: bool = False
    italic: bool = False
    underline: bool = False
    outline: str = ""
    shadow: bool = True
    background: str = ""
    alignment: str = "center"
    letter_spacing: int = 0
    line_spacing: int = 0


@dataclass(frozen=True)
class TextSettings:
    content: str = ""
    position: str = "右下"
    size: int = 4
    opacity: int = 100
    color: str = "#ffffff"
    custom_position: tuple[float, float] | None = None
    style: TextStyle = TextStyle()
    visible: bool = True


def annotation_layout(settings: TextSettings, width: int, height: int):
    content = settings.content.strip().split("\n")
    margin = min(width, height) * 0.035
    style = settings.style
    font = QFont(style.family or "Microsoft YaHei UI")
    font.setBold(style.bold)
    font.setItalic(style.italic)
    font.setUnderline(style.underline)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + style.letter_spacing)
    font.setPixelSize(max(1, round(min(width, height) * settings.size / 100)))
    metrics = QFontMetricsF(font)
    available = max(1, width - 2 * margin)
    advance = max(metrics.horizontalAdvance(line) for line in content)
    # Leave room for bearings and optional decoration when fitting long strings.
    padding = font.pixelSize() * (0.5 if style.background else 0.25)
    line_step = metrics.lineSpacing() + font.pixelSize() * style.line_spacing / 100
    block_height = metrics.height() + (len(content) - 1) * line_step
    ratio = min(1, available / max(1, advance + padding), (height - 2 * margin) / max(1, block_height + padding))
    if ratio < 1:
        font.setPixelSize(max(1, int(font.pixelSize() * ratio)))
        metrics = QFontMetricsF(font)
        advance = max(metrics.horizontalAdvance(line) for line in content)

    offset = max(1, font.pixelSize() * 0.04)
    line_step = metrics.lineSpacing() + font.pixelSize() * style.line_spacing / 100
    # Reserve room for horizontal alignment even when every line is the same width.
    alignment_width = advance + min(font.pixelSize() * 2, max(0, available - advance - padding))
    block = QRectF(0, -metrics.ascent(), alignment_width, metrics.height() + (len(content) - 1) * line_step)
    ink = QRectF(block)
    occupied = QRectF()
    lines = []
    alignment = {"left": 0, "center": 0.5, "right": 1}[style.alignment]
    for index, text in enumerate(content):
        line_width = metrics.horizontalAdvance(text)
        x = (alignment_width - line_width) * alignment
        point = QPointF(x, index * line_step)
        lines.append((point, text))
        occupied = occupied.united(QRectF(x, point.y() - metrics.ascent(), line_width, metrics.height()))
        ink = ink.united(metrics.tightBoundingRect(text).translated(point))
    if style.outline:
        stroke = max(1, font.pixelSize() * 0.055)
        ink.adjust(-stroke, -stroke, stroke, stroke)
    if style.shadow:
        ink = ink.united(ink.translated(offset, offset))
    backdrop = occupied.adjusted(-font.pixelSize() * 0.24, -font.pixelSize() * 0.10,
                                 font.pixelSize() * 0.24, font.pixelSize() * 0.10)
    if style.background:
        ink = ink.united(backdrop)
    space = QPointF(max(0, width - ink.width()), max(0, height - ink.height()))
    x, y = min(margin, space.x()), min(margin, space.y())
    if settings.position == "居中":
        x, y = space.x() / 2, space.y() / 2
    elif settings.position.startswith("右"):
        x = max(0, space.x() - margin)
    if settings.position.endswith("下"):
        y = max(0, space.y() - margin)
    if settings.custom_position is not None:
        u, v = settings.custom_position
        x, y = u * space.x(), v * space.y()
    baseline = QPointF(x, y) - ink.topLeft()
    return font, [(baseline + point, line) for point, line in lines], ink.translated(baseline), space, offset, backdrop.translated(baseline)


def place_new_annotation(settings, layers, width, height):
    if settings.position != "居中" or settings.custom_position is not None:
        return settings
    _, _, box, space, *_ = annotation_layout(settings, width, height)
    if space.y() <= 0:
        return settings
    gap = min(width, height) * 0.015
    occupied = []
    for layer in layers:
        if layer.visible and layer.content.strip():
            other = annotation_layout(layer, width, height)[2]
            if other.left() < box.right() and other.right() > box.left():
                occupied.append(other.adjusted(0, -gap, 0, gap))
    if not any(box.intersects(other) for other in occupied):
        return settings
    candidates = [top for other in occupied for top in (other.bottom(), other.top() - box.height())]
    for top in sorted(candidates, key=lambda top: (abs(top - box.top()), top < box.top())):
        if 0 <= top <= space.y():
            candidate = box.translated(0, top - box.top())
            if not any(candidate.intersects(other) for other in occupied):
                return replace(settings, position="自定义", custom_position=(0.5, top / space.y()))
    return settings


def paint_annotation(painter, settings, layout, *, show_text=True):
    font, lines, _, _, offset, backdrop = layout
    style = settings.style
    painter.setFont(font)
    painter.setOpacity(settings.opacity / 100)
    if style.background:
        painter.fillRect(backdrop, QColor(style.background))
    if not show_text:
        return
    if style.shadow:
        painter.setPen(QColor(15, 18, 22, 160))
        for point, line in lines:
            painter.drawText(point + QPointF(offset, offset), line)
    if style.outline:
        path = QPainterPath()
        for point, line in lines:
            path.addText(point, font, line)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.strokePath(path, QPen(QColor(style.outline), max(1, font.pixelSize() * 0.11)))
    painter.setPen(QColor(settings.color))
    for point, line in lines:
        painter.drawText(point, line)


def add_overlays(image: np.ndarray, *annotations: TextSettings) -> np.ndarray:
    visible = tuple(settings for settings in annotations if settings.visible and settings.content.strip())
    if not visible:
        return image
    canvas = to_qimage(image)
    width, height = canvas.width(), canvas.height()
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    try:
        for settings in visible:
            paint_annotation(painter, settings, annotation_layout(settings, width, height))
    finally:
        painter.end()
    return to_array(canvas)
