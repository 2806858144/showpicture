from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QToolTip, QVBoxLayout, QWidget

from editor.theme import DARK
from editor.widgets import ResetButton, SliderRow
from .adjustments import CURVE_X, ToneSettings


class CurveEditor(QWidget):
    changed = Signal()
    editing_started = Signal()
    editing_finished = Signal()

    def __init__(self):
        super().__init__()
        self.values = list(CURVE_X)
        self.active_point = None
        self.histogram = ()
        self.channel = 0
        self.colors = DARK
        self.setMouseTracking(True)
        self.setAccessibleName("色调曲线，拖动五个控制点")

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(200, self.fontMetrics().height() * 11))
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()

    def plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(10, 10, -10, -10)

    def points(self) -> list[QPointF]:
        area = self.plot_rect()
        return [
            QPointF(area.left() + area.width() * x / 255, area.bottom() - area.height() * y / 255)
            for x, y in zip(CURVE_X, self.values)
        ]

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.plot_rect()
        painter.fillRect(area, QColor(self.colors["canvas"]))
        if len(self.histogram) and (peak := max(self.histogram)):
            fill = QPainterPath(area.bottomLeft())
            for index, count in enumerate(self.histogram):
                fill.lineTo(area.left() + area.width() * index / 255,
                            area.bottom() - area.height() * count / peak)
            fill.lineTo(area.bottomRight())
            fill.closeSubpath()
            shade = QColor(self.colors["guide"])
            shade.setAlpha(130)
            painter.fillPath(fill, shade)
        painter.setPen(QPen(QColor(self.colors["grid"]), 1))
        for step in range(5):
            x = area.left() + step * area.width() / 4
            y = area.top() + step * area.height() / 4
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        painter.setPen(QPen(QColor(self.colors["guide"]), 1, Qt.PenStyle.DashLine))
        painter.drawLine(area.bottomLeft(), area.topRight())
        points = self.points()
        accent = QColor(self.colors[("accent", "curve_red", "curve_green", "curve_blue")[self.channel]])
        painter.setPen(QPen(accent, 2))
        painter.drawPolyline(QPolygonF(points))
        painter.setBrush(accent)
        for point in points:
            painter.drawEllipse(point, 6, 6)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            area = self.plot_rect()
            x = (event.position().x() - area.left()) * 255 / area.width()
            self.active_point = min(range(len(CURVE_X)), key=lambda index: abs(CURVE_X[index] - x))
            self.editing_started.emit()
            self.move_point(event.position().y())
            self.show_coordinates(self.active_point)

    def mouseMoveEvent(self, event) -> None:
        if self.active_point is not None:
            self.move_point(event.position().y())
            self.show_coordinates(self.active_point)
        else:
            for index, point in enumerate(self.points()):
                if (event.position() - point).manhattanLength() <= 13:
                    self.show_coordinates(index)
                    break
            else:
                QToolTip.hideText()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.active_point is not None:
            self.move_point(event.position().y())
            self.active_point = None
            self.editing_finished.emit()

    def show_coordinates(self, index: int) -> None:
        anchor = self.mapToGlobal(self.points()[index].toPoint())
        QToolTip.showText(anchor, f"输入 {CURVE_X[index]} · 输出 {self.values[index]}", self)

    def move_point(self, y: float) -> None:
        area = self.plot_rect()
        value = max(0, min(255, round((area.bottom() - y) * 255 / area.height())))
        if value != self.values[self.active_point]:
            self.values[self.active_point] = value
            self.update()
            self.changed.emit()

    def reset(self) -> None:
        self.values = list(CURVE_X)
        self.update()
        self.changed.emit()


class TonePanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.controls = {}
        for key, title in (
            ("brilliance", "光感"), ("brightness", "亮度"), ("exposure", "曝光"),
            ("highlights", "高光"), ("shadows", "阴影"),
            ("contrast", "对比度"), ("temperature", "色温"), ("tint", "色调"),
            ("saturation", "饱和度"),
        ):
            row = SliderRow(title, -100, 100)
            self.controls[key] = row
            row.slider.valueChanged.connect(self.changed)
            layout.addWidget(row)
        self.equalize = QCheckBox("亮度直方图均衡化")
        self.equalize.toggled.connect(self.changed)
        equalize_reset = ResetButton("亮度直方图均衡化")
        equalize_reset.clicked.connect(lambda: self.equalize.setChecked(False))
        self.equalize.toggled.connect(equalize_reset.setEnabled)
        equalize_row = QHBoxLayout()
        equalize_row.addWidget(self.equalize)
        equalize_row.addStretch()
        equalize_row.addWidget(equalize_reset)
        layout.addLayout(equalize_row)

        self.curve = CurveEditor()
        self.curves = [CURVE_X] * 4
        self.channel = QComboBox()
        self.channel.addItems(["全部（RGB）", "红色（R）", "绿色（G）", "蓝色（B）"])
        self.channel.setAccessibleName("曲线通道")
        self.curve_reset = ResetButton("当前通道曲线")
        self.curve_reset.clicked.connect(self.curve.reset)
        self.curve.changed.connect(self.update_curve)
        self.channel.currentIndexChanged.connect(self.show_curve)
        curve_row = QHBoxLayout()
        curve_row.addWidget(QLabel("曲线"))
        curve_row.addWidget(self.channel, 1)
        curve_row.addWidget(self.curve_reset)
        layout.addLayout(curve_row)
        layout.addWidget(self.curve)
        histogram_label = QLabel("当前预览的亮度直方图")
        histogram_label.setObjectName("fileInfo")
        layout.addWidget(histogram_label)
        layout.addWidget(QLabel("HSL 色彩范围"))
        self.colors = QComboBox()
        self.colors.addItems(["红色", "黄色", "绿色", "青色", "蓝色", "品红"])
        self.colors.currentIndexChanged.connect(self.show_color)
        layout.addWidget(self.colors)
        self.hsl = [(0, 0, 0)] * self.colors.count()
        self.hsl_controls = (SliderRow("色相", -60, 60), SliderRow("饱和度", -100, 100),
                             SliderRow("明度", -100, 100))
        for row in self.hsl_controls:
            row.slider.valueChanged.connect(self.update_color)
            layout.addWidget(row)
        layout.addStretch()

    def show_color(self, index: int) -> None:
        for row, value in zip(self.hsl_controls, self.hsl[index]):
            with QSignalBlocker(row.slider):
                row.slider.setValue(value)
            row.update_value_display(value)

    def update_color(self) -> None:
        self.hsl[self.colors.currentIndex()] = tuple(row.slider.value() for row in self.hsl_controls)
        self.changed.emit()

    def show_curve(self, index: int) -> None:
        self.curve.channel = index
        self.curve.values = list(self.curves[index])
        self.curve_reset.setEnabled(self.curves[index] != CURVE_X)
        self.curve.update()

    def update_curve(self) -> None:
        self.curves[self.channel.currentIndex()] = tuple(self.curve.values)
        self.curve_reset.setEnabled(tuple(self.curve.values) != CURVE_X)
        self.changed.emit()

    def set_histogram(self, histogram) -> None:
        self.curve.histogram = histogram
        self.curve.update()

    def settings(self) -> ToneSettings:
        return ToneSettings(
            **{key: row.slider.value() for key, row in self.controls.items()},
            hsl=tuple(self.hsl), curve=self.curves[0], equalize=self.equalize.isChecked(),
            channel_curves=tuple(self.curves[1:]),
        )

    def set_settings(self, settings: ToneSettings) -> None:
        for key, row in self.controls.items():
            row.slider.setValue(getattr(settings, key))
        self.equalize.setChecked(settings.equalize)
        self.curves = [settings.curve, *settings.channel_curves]
        self.show_curve(self.channel.currentIndex())
        self.hsl = list(settings.hsl)
        self.show_color(self.colors.currentIndex())
