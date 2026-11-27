from dataclasses import dataclass
from math import ceil

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QObject, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QAbstractItemView, QApplication, QWidget
from shiboken6 import isValid

from .theme import DARK, luminance


GLASS_MODES = {"off": "无", "standard": "标准", "extreme": "极致"}


@dataclass(frozen=True)
class GlassMaterial:
    radius: float
    frost: float
    tint: float
    bevel: float
    refraction: float
    tone: str = "toolbar"
    sharp_share: float = 0.25
    dispersion: float = 0.0

    @property
    def padding(self):
        return ceil(3 * self.frost + self.refraction + self.dispersion + 2)


RAIL_GLASS = GlassMaterial(14, 3.8, 0.73, 10, 4.5, tone="navigation", sharp_share=0.35)
LENS_GLASS = GlassMaterial(11, 1.8, 0.77, 9, 5.2, tone="text_selected", sharp_share=0.44, dispersion=1.15)
MENU_GLASS = GlassMaterial(10, 5.3, 0.82, 11, 5.0)
ALERT_GLASS = GlassMaterial(12, 7.0, 0.86, 13, 5.5)


def glass_controller(widget):
    while widget is not None:
        controller = getattr(widget, "liquid_glass", None)
        if controller is not None:
            return controller
        widget = widget.parentWidget()
    return None


def glass_enabled(widget):
    controller = glass_controller(widget)
    return controller is not None and controller.mode != "off"


def frost_image(image, sigma):
    size = (image.height(), image.width(), 4)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(size)
    blurred = cv2.GaussianBlur(pixels, (0, 0), max(0.45, sigma), borderType=cv2.BORDER_REPLICATE)
    return QImage(blurred.data, image.width(), image.height(), blurred.strides[0], image.format()).copy()


class GlassPane(QObject):
    """A material layer painted independently from its widget's normal foreground."""

    def __init__(self, widget, source, material, *, bounds=None, foreground=None, radius=None):
        super().__init__(widget)
        self.widget = widget
        self.source = source
        self.material = material
        self.bounds = bounds or widget.rect
        self.foreground = foreground
        self.radius = radius
        self.controller = None
        self.image = QImage()
        self.backend = "none"
        self.has_foreground = False
        widget.installEventFilter(self)
        widget.destroyed.connect(self.detach)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Show and self.controller is None:
            self.controller = glass_controller(self.widget)
            if self.controller is not None:
                self.controller.add(self)
        elif kind == QEvent.Type.Hide and self.controller is not None:
            self.detach()
        elif kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.DevicePixelRatioChange):
            self.invalidate()
        return False

    def detach(self):
        controller, self.controller = self.controller, None
        if controller is not None and isValid(controller):
            controller.remove(self)
        if not QApplication.closingDown():
            self.clear()

    def invalidate(self):
        if self.controller is not None:
            self.controller.invalidate(self)

    def clear(self):
        self.image = QImage()
        self.backend = "none"
        self.has_foreground = False

    def corner_radius(self, rect):
        radius = self.material.radius if self.radius is None else self.radius()
        return min(radius, rect.width() / 2, rect.height() / 2)

    def paint(self, painter, rect=None):
        if self.controller is None or self.controller.mode == "off":
            return False
        rect = QRectF(self.bounds() if rect is None else rect)
        if rect.isEmpty():
            return False
        radius = self.corner_radius(rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
        if not self.image.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(rect, self.image)
        if self.backend != "shader":
            self.paint_finish(painter, rect, path)
        painter.restore()
        return True

    def paint_finish(self, painter, rect, path):
        tint = QColor(self.controller.colors[self.material.tone])
        dark = luminance(tint.name()) < 0.3
        if self.image.isNull():
            finish = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            finish.setColorAt(0, tint.lighter(111) if dark else tint.lighter(104))
            finish.setColorAt(1, tint.darker(110) if dark else tint.darker(104))
            painter.fillPath(path, finish)
        else:
            tint.setAlphaF(self.material.tint)
            painter.fillPath(path, tint)
        rim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        rim.setColorAt(0, QColor(255, 255, 255, 88 if dark else 220))
        rim.setColorAt(0.48, QColor(255, 255, 255, 20 if dark else 132))
        rim.setColorAt(1, QColor(0, 0, 0, 115 if dark else 57))
        painter.setPen(QPen(rim, 2.0))
        painter.drawPath(path)


class LiquidGlass(QObject):
    """Coalesce dirty regions per source and cache each visible material frame."""

    def __init__(self, owner, mode):
        super().__init__(owner)
        self.owner = owner
        self.mode = mode if mode in GLASS_MODES else "off"
        self.colors = DARK
        self.panes = {}
        self.dirty = set()
        self.shader = None
        self.capturing = False
        self.listening = False
        self.timer = QTimer(self, singleShot=True, interval=16)
        self.timer.timeout.connect(self.refresh)
        QApplication.instance().aboutToQuit.connect(self.close)

    def add(self, pane):
        self.panes[pane] = None
        self.sync_listener()
        self.invalidate(pane)

    def remove(self, pane):
        self.panes.pop(pane, None)
        self.dirty.discard(pane)
        self.sync_listener()

    def sync_listener(self):
        listen = self.mode != "off" and bool(self.panes)
        if listen == self.listening:
            return
        self.listening = listen
        if QApplication.closingDown():
            return
        app = QApplication.instance()
        if listen:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
            self.timer.stop()

    def set_mode(self, mode):
        self.mode = mode
        self.sync_listener()
        self.dirty.clear()
        for pane in self.panes:
            pane.clear()
            pane.widget.update()
            self.invalidate(pane)

    def set_colors(self, colors):
        self.colors = colors
        for pane in self.panes:
            self.invalidate(pane)

    def invalidate(self, pane):
        if self.mode == "off" or pane not in self.panes:
            return
        self.dirty.add(pane)
        if not self.timer.isActive():
            self.timer.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if self.capturing or not isValid(self.owner) or kind not in (
            QEvent.Type.Paint, QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide,
            QEvent.Type.ZOrderChange, QEvent.Type.Wheel, QEvent.Type.Scroll, QEvent.Type.DevicePixelRatioChange,
        ) or not isinstance(watched, QWidget):
            return False
        for pane in self.panes:
            source = pane.source()
            if source is None or not isValid(source) or watched.window() is not source.window():
                continue
            if watched is not source and not source.isAncestorOf(watched):
                continue
            if kind == QEvent.Type.Paint:
                view = watched.parentWidget()
                # Item views can blit existing pixels and repaint just the exposed strip during a scroll.
                painted = watched.rect() if isinstance(view, QAbstractItemView) and view.viewport() is watched else (
                    event.region().boundingRect()
                )
                painted.translate(watched.mapToGlobal(watched.rect().topLeft()))
                if not painted.intersects(self.global_bounds(pane, padded=True)):
                    continue
            self.invalidate(pane)
        return False

    @staticmethod
    def global_bounds(pane, *, padded=False):
        bounds = QRectF(pane.bounds()).toAlignedRect()
        if bounds.isEmpty():
            return QRect()
        bounds.translate(pane.widget.mapToGlobal(pane.widget.rect().topLeft()))
        margin = pane.material.padding if padded else 0
        return bounds.adjusted(-margin, -margin, margin, margin)

    def refresh(self):
        pending = [pane for pane in self.panes if pane in self.dirty]
        self.dirty.clear()
        groups = []
        repaint = set()
        for pane in pending:
            repaint.add(pane.widget)
            source = pane.source()
            region = self.global_bounds(pane, padded=True)
            if source is None or not source.isVisible() or region.isEmpty():
                pane.clear()
                continue
            members = [pane]
            for group in groups[:]:
                other, bounds, panes = group
                if other is source and bounds.intersects(region):
                    region = region.united(bounds)
                    members.extend(panes)
                    groups.remove(group)
            groups.append((source, region, members))
        # Finishing a child source first lets a popup see the freshly painted rail.
        sources = {source for source, _, _ in groups}
        groups.sort(key=lambda group: sum(source.isAncestorOf(group[0]) for source in sources), reverse=True)
        self.capturing = True
        try:
            for source, region, panes in groups:
                frame = self.capture(source, region)
                for pane in panes:
                    self.refresh_pane(pane, frame, region)
            # A transparent child repaint also repaints its underlay. Flush that
            # damage in this pass so it cannot invalidate the textures we just made.
            for widget in repaint:
                widget.repaint()
        finally:
            self.capturing = False

    def capture(self, source, region):
        origin = source.mapToGlobal(source.rect().topLeft())
        visible = region.translated(-origin).intersected(source.rect())
        if visible.isEmpty():
            return QImage()
        ratio = min(1.0 if self.mode == "extreme" else 0.5, 2048 / max(region.width(), region.height()))
        size = region.size() * ratio
        image = QImage(max(1, size.width()), max(1, size.height()), QImage.Format.Format_RGBX8888)
        image.fill(QColor(self.colors["surface"]))
        painter = QPainter(image)
        painter.scale(image.width() / region.width(), image.height() / region.height())
        offset = visible.topLeft() + origin - region.topLeft()
        source.render(painter, offset, QRegion(visible))
        painter.end()
        return image

    def refresh_pane(self, pane, frame, region):
        pane.clear()
        if frame.isNull():
            return
        rect = self.global_bounds(pane)
        material = pane.material
        footprint = self.global_bounds(pane, padded=True)
        local = footprint.translated(-region.topLeft())
        ratio = frame.width() / region.width()
        scale_y = frame.height() / region.height()
        pixels = QRectF(local.x() * ratio, local.y() * scale_y, local.width() * ratio,
                        local.height() * scale_y).toAlignedRect().intersected(frame.rect())
        sharp = frame.copy(pixels)
        frost = frost_image(sharp, material.frost * ratio)
        sample_x = (rect.x() - region.x()) - pixels.x() / ratio
        sample_y = (rect.y() - region.y()) - pixels.y() / scale_y
        sample_box = (sample_x, sample_y, pixels.width() / ratio, pixels.height() / scale_y)
        extreme = self.mode == "extreme"
        tint = QColor(self.colors[material.tone])
        if self.shader is None:
            try:
                from .glass_shader import GlassShader

                self.shader = GlassShader()
            except (ImportError, OSError):
                self.shader = False
        if self.shader and self.shader.available:
            output_ratio = min(pane.widget.devicePixelRatioF(), 2.0, 2048 / max(rect.width(), rect.height()))
            foreground = pane.foreground(output_ratio) if extreme and pane.foreground is not None else None
            rgb = tint.getRgbF()[:3]
            layers = (material.sharp_share if extreme else 0.0, float(foreground is not None),
                      float(luminance(tint.name()) < 0.3))
            optics = (pane.corner_radius(rect), material.bevel,
                      material.refraction * (1.12 if extreme else 1.0), material.dispersion if extreme else 0.0)
            output = self.shader.render(
                rect.size(), output_ratio, sample_box, optics, (*rgb, material.tint), layers,
                frost, sharp if extreme and material.sharp_share else None, foreground,
            )
            if not output.isNull():
                pane.image = output
                pane.backend = "shader"
                pane.has_foreground = foreground is not None
                return
        clip = QRectF(sample_x * ratio, sample_y * scale_y, rect.width() * ratio, rect.height() * scale_y)
        pane.image = frost.copy(clip.toAlignedRect())
        pane.backend = "frost"

    def close(self):
        self.mode = "off"
        self.sync_listener()
        self.dirty.clear()
        if self.shader:
            self.shader.close()
