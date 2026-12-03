from dataclasses import replace
from math import hypot

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from .local import MIN_MASK_EXTENT, mask_weights


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(value, high))


def _screen_point(point, area):
    return QPointF(area.x() + point[0] * area.width(), area.y() + point[1] * area.height())


def _image_point(point, area):
    return ((point.x() - area.x()) / area.width(), (point.y() - area.y()) / area.height())


def _handles(mask):
    x, y = mask.center
    dx, dy = mask.extent
    if mask.kind == "radial":
        return {"center": (x, y), "left": (x - dx, y), "right": (x + dx, y),
                "top": (x, y - dy), "bottom": (x, y + dy)}
    return {"center": (x, y), "start": (x - dx, y - dy), "end": (x + dx, y + dy)}


class LocalMaskOverlay:
    def __init__(self):
        self.mask = None
        self.coverage = False
        self.drag = None
        self.coverage_key = None
        self.subject_key = self.subject_projection = None
        self.coverage_image = QImage()

    def handle_at(self, position, area):
        if self.mask is None or self.mask.kind in ("subject", "sky") or area.isEmpty() or not area.contains(position):
            return None
        handles = _handles(self.mask)
        closest = min(handles, key=lambda handle: (_screen_point(handles[handle], area) - position).manhattanLength())
        distance = (_screen_point(handles[closest], area) - position).manhattanLength()
        return closest if distance <= 12 else None

    def start_drag(self, position, area):
        handle = self.handle_at(position, area)
        if handle is None:
            return False
        offset = position - _screen_point(_handles(self.mask)[handle], area)
        self.drag = (handle, self.mask, offset)
        return True

    def move_drag(self, position, area):
        handle, mask, offset = self.drag
        x, y = _image_point(position - offset, area)
        cx, cy = mask.center
        dx, dy = mask.extent
        if handle == "center":
            pad_x, pad_y = (abs(dx), abs(dy)) if mask.kind == "linear" else (0, 0)
            return replace(mask, center=(_clamp(x, pad_x, 1 - pad_x), _clamp(y, pad_y, 1 - pad_y)))
        x, y = _clamp(x), _clamp(y)
        if mask.kind == "radial":
            if handle in ("left", "right"):
                dx = _clamp(abs(x - cx), MIN_MASK_EXTENT)
            else:
                dy = _clamp(abs(y - cy), MIN_MASK_EXTENT)
            return replace(mask, extent=(dx, dy))
        sign = 1 if handle == "end" else -1
        fixed_x, fixed_y = cx - sign * dx, cy - sign * dy
        extent = (sign * (x - fixed_x) / 2, sign * (y - fixed_y) / 2)
        if max(abs(value) for value in extent) < MIN_MASK_EXTENT:
            return self.mask
        return replace(mask, center=((x + fixed_x) / 2, (y + fixed_y) / 2), extent=extent)

    def paint(self, painter, area, frame_size, colors):
        mask = self.mask
        if mask is None or area.isEmpty() or frame_size.isEmpty():
            return
        painter.save()
        painter.setClipRect(area)
        if self.coverage:
            image = self.coverage_for(frame_size)
            painter.drawImage(area, image, QRectF(image.rect()))
        if mask.kind in ("subject", "sky"):
            painter.restore()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = _screen_point(mask.center, area)
        dx, dy = mask.extent
        feather = mask.feather / 100
        accent = QColor(colors["accent"])
        outline = QColor("#172027")
        for color, width in ((outline, 3), (QColor("#ffffff"), 1)):
            painter.setPen(QPen(color, width))
            if mask.kind == "radial":
                rx, ry = dx * area.width(), dy * area.height()
                painter.drawEllipse(center, rx, ry)
                if 0 < feather < 1:
                    painter.setPen(QPen(color, width, Qt.PenStyle.DashLine))
                    painter.drawEllipse(center, rx * (1 - feather), ry * (1 - feather))
            else:
                vx, vy = dx * area.width(), dy * area.height()
                axis = QPointF(vx, vy)
                perpendicular = QPointF(-dy * frame_size.height() * area.width() / frame_size.width(),
                                        dx * frame_size.width() * area.height() / frame_size.height())
                line_scale = hypot(area.width(), area.height()) / hypot(perpendicular.x(), perpendicular.y())
                line = perpendicular * line_scale
                painter.drawLine(center - axis, center + axis)
                painter.setPen(QPen(color, width, Qt.PenStyle.DashLine))
                for fraction in (-feather, feather) if feather else (0,):
                    point = center + axis * fraction
                    painter.drawLine(point - line, point + line)
        for handle, point in _handles(mask).items():
            filled = handle in ("center", "end" if mask.inverted else "start")
            painter.setBrush(accent if filled else outline)
            painter.setPen(QPen(QColor("#ffffff"), 1.5))
            painter.drawEllipse(_screen_point(point, area), 5, 5)
        painter.restore()

    def coverage_for(self, frame_size):
        mask = self.mask
        frame_width, frame_height = frame_size.width(), frame_size.height()
        key = (mask.kind, mask.center, mask.extent, mask.feather, mask.inverted, frame_width, frame_height,
               mask.subject_png, self.subject_key)
        if key != self.coverage_key:
            scale = min(1, 512 / max(frame_width, frame_height))
            width = max(1, round(frame_width * scale))
            height = max(1, round(frame_height * scale))
            alpha = (self.subject_projection(width, height) / 255 if mask.kind in ("subject", "sky")
                     else mask_weights(mask, width, height, frame_width / frame_height))
            rgba = np.empty((height, width, 4), dtype=np.uint8)
            rgba[..., :3] = (255, 70, 90)
            rgba[..., 3] = np.rint(alpha * 115).astype(np.uint8)
            self.coverage_image = QImage(rgba.data, width, height, rgba.strides[0], QImage.Format.Format_RGBA8888).copy()
            self.coverage_key = key
        return self.coverage_image
