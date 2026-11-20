from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen

from overlay.annotations import annotation_layout, paint_annotation

from .widgets import ImageCanvas


class PreviewCanvas(ImageCanvas):
    resolution_changed = Signal()
    sampled = Signal(float, float)
    annotation_drag_started = Signal()
    annotation_moved = Signal(int, float, float)
    annotation_drag_finished = Signal()

    def __init__(self, placeholder):
        super().__init__(placeholder)
        self.source_size = QSize()
        self.zoom = None
        self.offset = QPointF()
        self.drag = None
        self.picking = False
        self.grid = False
        self.annotations = ()
        self.show_annotations = True
        self.annotation_drag = None
        self.setMouseTracking(True)
        self.setToolTip("拖动文字或水印调整位置。滚轮缩放，双击切换适应窗口和 100%。")

    def set_annotations(self, *annotations):
        self.annotations = annotations
        self.update()

    def annotation_layouts(self):
        if self.show_annotations and not self.source_size.isEmpty():
            for index, settings in enumerate(self.annotations):
                if settings.content.strip():
                    yield index, settings, annotation_layout(
                        settings, self.source_size.width(), self.source_size.height()
                    )

    def image_point(self, position, area):
        point = position - area.topLeft()
        return QPointF(point.x() * self.source_size.width() / area.width(),
                       point.y() * self.source_size.height() / area.height())

    def annotation_at(self, position, area):
        if not area.contains(position) or area.isEmpty():
            return None
        point = self.image_point(position, area)
        pad_x = 4 * self.source_size.width() / area.width()
        pad_y = 4 * self.source_size.height() / area.height()
        for index, _, layout in reversed(list(self.annotation_layouts())):
            box = layout[2]
            if box.adjusted(-pad_x, -pad_y, pad_x, pad_y).contains(point):
                return index, point - box.topLeft()
        return None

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
            return
        self.annotation_drag = self.annotation_at(event.position(), area)
        if self.annotation_drag is not None:
            self.annotation_drag_started.emit()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.zoom is not None:
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.picking and self.annotation_drag is None:
            if self.image_rect().contains(event.position()):
                self.set_zoom(1.0 if self.zoom is None else None, event.position())

    def mouseMoveEvent(self, event):
        if self.annotation_drag is not None:
            index, grab_offset = self.annotation_drag
            area = self.image_rect()
            if area.isEmpty():
                return
            point = self.image_point(event.position(), area) - grab_offset
            settings = self.annotations[index]
            space = annotation_layout(settings, self.source_size.width(), self.source_size.height())[3]
            u = max(0, min(1, point.x() / space.x())) if space.x() else 0
            v = max(0, min(1, point.y() / space.y())) if space.y() else 0
            self.annotation_moved.emit(index, u, v)
        elif self.drag is not None:
            self.offset = self.image_rect().center() - QRectF(self.rect()).center() + event.position() - self.drag
            self.drag = event.position()
            self.update()
        elif not self.picking:
            if self.annotation_at(event.position(), self.image_rect()) is not None:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.end_annotation_drag()
        if self.drag is not None:
            self.drag = None
            self.unsetCursor()

    def event(self, event):
        if event.type() == QEvent.Type.UngrabMouse:
            self.end_annotation_drag()
        return super().event(event)

    def end_annotation_drag(self):
        if self.annotation_drag is not None:
            self.annotation_drag = None
            self.unsetCursor()
            self.annotation_drag_finished.emit()

    def paint_overlay(self, painter):
        area = self.image_rect()
        if self.grid:
            for color, width in ((QColor(0, 0, 0, 100), 2), (QColor(255, 255, 255, 180), 1)):
                painter.setPen(QPen(color, width))
                for fraction in (1/3, 2/3):
                    x = area.left() + area.width() * fraction
                    y = area.top() + area.height() * fraction
                    painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                    painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        if not self.source_size.isEmpty() and self.show_annotations:
            painter.save()
            painter.setClipRect(area)
            painter.translate(area.topLeft())
            painter.scale(area.width() / self.source_size.width(), area.height() / self.source_size.height())
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            for _, settings, layout in self.annotation_layouts():
                paint_annotation(painter, settings, layout)
            painter.restore()
