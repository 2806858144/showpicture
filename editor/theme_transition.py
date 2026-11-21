from math import cos, hypot, pi, sin

from PySide6.QtCore import QEasingCurve, QPointF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QWidget


class ThemeButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("themeToggle")
        self.setFixedSize(32, 32)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.light = False
        self.foreground = QColor()

    def sizeHint(self) -> QSize:
        return QSize(32, 32)

    def set_appearance(self, light: bool, foreground: str) -> None:
        self.light = light
        self.foreground = QColor(foreground)
        hint = "当前浅色，切换到深色" if light else "当前深色，切换到浅色"
        self.setAccessibleName(hint)
        self.setToolTip(hint)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        if self.light:
            painter.setPen(QPen(self.foreground, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 3.4, 3.4)
            for ray in range(8):
                angle = ray * pi / 4
                direction = QPointF(cos(angle), sin(angle))
                painter.drawLine(center + direction * 5.8, center + direction * 7.6)
        else:
            moon = QPainterPath()
            moon.addEllipse(center, 7.3, 7.3)
            cutout = QPainterPath()
            cutout.addEllipse(center + QPointF(5, -3), 6.5, 6.5)
            painter.fillPath(moon.subtracted(cutout), self.foreground)


class ThemeReveal(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.frame = QPixmap()
        self.origin = QPointF()
        self.radius = 0.0
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=280)
        easing = QEasingCurve(QEasingCurve.Type.BezierSpline)
        easing.addCubicBezierSegment(QPointF(0.25, 0.1), QPointF(0.25, 1), QPointF(1, 1))
        self.animation.setEasingCurve(easing)
        self.animation.valueChanged.connect(self.update)
        self.animation.finished.connect(self.clear)
        self.hide()

    def start(self, frame: QPixmap, origin: QPointF) -> None:
        self.animation.stop()
        self.frame = frame
        self.origin = origin
        self.setGeometry(self.parentWidget().rect())
        dx = max(origin.x(), self.width() - origin.x())
        dy = max(origin.y(), self.height() - origin.y())
        self.radius = hypot(dx, dy) + 1
        self.show()
        self.raise_()
        self.animation.start()

    def clear(self) -> None:
        self.animation.stop()
        self.hide()
        self.frame = QPixmap()

    def paintEvent(self, event) -> None:
        radius = self.radius * self.animation.currentValue()
        outside = QPainterPath()
        outside.addRect(0, 0, self.width(), self.height())
        outside.addEllipse(self.origin, radius, radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(outside)
        painter.drawPixmap(0, 0, self.frame)
