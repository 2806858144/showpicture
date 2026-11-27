from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF, QTransform

from .repair import DEFAULT_REPAIR_ALGORITHM, RepairStroke


DEFAULT_BRUSH_DIAMETER = 24


class RepairBrush:
    def __init__(self):
        self.active = False
        self.diameter = DEFAULT_BRUSH_DIAMETER
        self.algorithm = DEFAULT_REPAIR_ALGORITHM
        self.source_size = QSize()
        self.projection = None
        self.inverse = None
        self.boundary = QPolygonF()
        self.hover = None
        self.points = []

    def set_frame(self, active, source_size, mapping):
        self.active = active
        self.source_size = source_size
        if mapping is None:
            self.projection = None
            self.inverse = None
            self.cancel()
        else:
            matrix, boundary = mapping
            self.projection = QTransform(*matrix.T.ravel())
            self.boundary = QPolygonF([QPointF(x, y) for x, y in boundary])
            inverse, invertible = self.projection.inverted()
            self.inverse = inverse if invertible else None

    def point_at(self, position, area, raster_size):
        if self.inverse is None or not area.contains(position):
            return None
        x = (position.x() - area.x()) * raster_size.width() / area.width() - 0.5
        y = (position.y() - area.y()) * raster_size.height() / area.height() - 0.5
        target = QPointF(x, y)
        if not self.boundary.containsPoint(target, Qt.FillRule.OddEvenFill):
            return None
        point = self.inverse.map(target)
        if (-0.5 <= point.x() <= self.source_size.width() - 0.5
                and -0.5 <= point.y() <= self.source_size.height() - 0.5):
            return point
        return None

    def trace(self, point, *, final=False):
        self.hover = point
        if point is not None and self.points and point != self.points[-1]:
            if final or (point - self.points[-1]).manhattanLength() >= 1:
                self.points.append(point)

    def finish(self):
        points = tuple(((point.x() + 0.5) / self.source_size.width(), (point.y() + 0.5) / self.source_size.height())
                       for point in self.points)
        self.points.clear()
        return RepairStroke(points, self.diameter, self.algorithm)

    def cancel(self):
        self.points.clear()
        self.hover = None

    def paint(self, painter, area, raster_size, colors):
        if self.projection is None or raster_size.isEmpty() or area.isEmpty():
            return
        view = QTransform()
        view.translate(area.left(), area.top())
        view.scale(area.width() / raster_size.width(), area.height() / raster_size.height())
        view.translate(0.5, 0.5)
        radius = self.diameter / 2
        painter.save()
        painter.setClipRect(area)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.points:
            if len(self.points) == 1:
                path = QPainterPath()
                path.addEllipse(self.points[0], radius, radius)
            else:
                path = QPainterPath(self.points[0])
                for point in self.points[1:]:
                    path.lineTo(point)
                stroker = QPainterPathStroker()
                stroker.setWidth(self.diameter)
                stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
                stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                path = stroker.createStroke(path)
            fill = QColor(colors["accent"])
            fill.setAlpha(125)
            painter.fillPath(view.map(self.projection.map(path)), fill)
        if self.hover is not None:
            path = QPainterPath()
            path.addEllipse(self.hover, radius, radius)
            visible = view.map(self.projection.map(path))
            for color, thickness in (("#15191e", 3), ("#ffffff", 1)):
                painter.strokePath(visible, QPen(QColor(color), thickness))
        painter.restore()
