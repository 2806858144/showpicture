from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPen

from .widgets import ImageCanvas


class PreviewCanvas(ImageCanvas):
    resolution_changed = Signal()
    sampled = Signal(float, float)

    def __init__(self, placeholder):
        super().__init__(placeholder)
        self.source_size = QSize()
        self.zoom = None
        self.offset = QPointF()
        self.drag = None
        self.picking = False
        self.grid = False
        self.setToolTip("滚轮缩放，双击切换适应窗口和 100%，放大后可拖动")

    def image_rect(self):
        if self.zoom is None or self.source_size.isEmpty():
            return super().image_rect()
        scale = self.zoom / self.devicePixelRatioF()
        width, height = self.source_size.width() * scale, self.source_size.height() * scale
        bounds = QRectF(self.rect())
        limit_x = max(0, (width - bounds.width()) / 2)
        limit_y = max(0, (height - bounds.height()) / 2)
        offset = QPointF(max(-limit_x, min(limit_x, self.offset.x())),
                         max(-limit_y, min(limit_y, self.offset.y())))
        area = QRectF(0, 0, width, height)
        area.moveCenter(bounds.center() + offset)
        return area

    def set_zoom(self, value, anchor=None):
        if self.image.isNull():
            return
        old = self.image_rect()
        full = self.zoom is not None
        center = QRectF(self.rect()).center()
        if anchor is None:
            anchor = center
        self.zoom = value
        self.offset = QPointF()
        if value is not None and old.width() > 0:
            ratio = self.image_rect().width() / old.width()
            self.offset = anchor - center - (anchor - old.center()) * ratio
        self.update()
        if full != (value is not None):
            self.resolution_changed.emit()

    def wheelEvent(self, event):
        if self.image.isNull() or self.source_size.isEmpty():
            return
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        step = max(-4, min(4, delta / 120))
        current = self.image_rect().width() * self.devicePixelRatioF() / self.source_size.width()
        self.set_zoom(max(0.02, min(16, current * 1.25 ** step)), event.position())
        event.accept()

    def mousePressEvent(self, event):
        area = self.image_rect()
        if event.button() != Qt.MouseButton.LeftButton or not area.contains(event.position()):
            return
        if self.picking:
            p = event.position() - area.topLeft()
            self.sampled.emit(p.x() / area.width(), p.y() / area.height())
        elif self.zoom is not None:
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.picking:
            if self.image_rect().contains(event.position()):
                self.set_zoom(1.0 if self.zoom is None else None, event.position())

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.offset = self.image_rect().center() - QRectF(self.rect()).center() + event.position() - self.drag
            self.drag = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            self.drag = None
            self.unsetCursor()

    def paint_overlay(self, painter):
        if self.grid:
            area = self.image_rect()
            for color, width in ((QColor(0, 0, 0, 100), 2), (QColor(255, 255, 255, 180), 1)):
                painter.setPen(QPen(color, width))
                for fraction in (1/3, 2/3):
                    x = area.left() + area.width() * fraction
                    y = area.top() + area.height() * fraction
                    painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                    painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
