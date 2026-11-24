from math import cos, exp, pi, sin, sqrt

from PySide6.QtCore import QEasingCurve, QPointF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QWidget

from .i18n import tr
from .theme import THEME_MODES


def motion_enabled(widget):
    return (
        QApplication.isEffectEnabled(Qt.UIEffect.UI_General)
        and widget.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0
        and system_allows_motion()
    )


def system_allows_motion():
    if QApplication.platformName() != "windows":
        return True
    from ctypes import byref, windll
    from ctypes.wintypes import BOOL

    enabled = BOOL()
    get_client_area_animation = 0x1042
    known = windll.user32.SystemParametersInfoW(get_client_area_animation, 0, byref(enabled), 0)
    return not known or bool(enabled.value)


def ease_out_curve():
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.23, 1), QPointF(0.32, 1), QPointF(1, 1))
    return curve


def spring_position(elapsed_ms, duration_ms, *, stiffness, damping):
    if elapsed_ms <= 0:
        return 0.0
    if elapsed_ms >= duration_ms:
        return 1.0
    angular_frequency = sqrt(stiffness)
    phase = angular_frequency * elapsed_ms / 1000
    if damping == 1:
        displacement = exp(-phase) * (1 + phase)
    else:
        frequency = sqrt(1 - damping * damping)
        displacement = exp(-damping * phase) * (
            cos(frequency * phase) + damping / frequency * sin(frequency * phase)
        )
    return 1 - displacement


def softened_pixmap(frame, radius):
    if radius <= 0.25 or frame.isNull():
        return frame
    # Smooth resampling approximates a small blur without processing the whole window.
    factor = 1 + radius * frame.devicePixelRatio()
    return frame.scaled(frame.size() / factor, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def paint_sun(painter, center, foreground):
    painter.setPen(QPen(foreground, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(center, 3.4, 3.4)
    for ray in range(8):
        angle = ray * pi / 4
        direction = QPointF(cos(angle), sin(angle))
        painter.drawLine(center + direction * 5.8, center + direction * 7.6)


def paint_moon(painter, center, foreground):
    moon = QPainterPath()
    moon.addEllipse(center, 7.3, 7.3)
    cutout = QPainterPath()
    cutout.addEllipse(center + QPointF(5, -3), 6.5, 6.5)
    painter.fillPath(moon.subtracted(cutout), foreground)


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

    def set_appearance(self, effective_mode: str, foreground: str, *, automatic: bool) -> None:
        self.light = effective_mode == "light"
        self.foreground = QColor(foreground)
        target = "dark" if self.light else "light"
        if automatic:
            hint = tr("自动跟随系统（{mode}），切换到{target}",
                      mode=tr(THEME_MODES[effective_mode]), target=tr(THEME_MODES[target]))
        else:
            hint = tr("当前浅色，切换到深色" if self.light else "当前深色，切换到浅色")
        self.setAccessibleName(hint)
        self.setToolTip(hint)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        if self.light:
            paint_sun(painter, center, self.foreground)
        else:
            paint_moon(painter, center, self.foreground)


class ThemeFade(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.frame = QPixmap()
        self.animation = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=200)
        self.animation.valueChanged.connect(self.update)
        self.animation.finished.connect(self.clear)
        self.hide()

    def start(self, frame: QPixmap) -> None:
        self.animation.stop()
        self.frame = frame
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.animation.start()

    def clear(self) -> None:
        self.animation.stop()
        self.hide()
        self.frame = QPixmap()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setOpacity(self.animation.currentValue())
        painter.drawPixmap(0, 0, self.frame)
