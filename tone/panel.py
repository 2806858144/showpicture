from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from editor.theme import DARK
from editor.widgets import ResetButton, SliderRow
from .adjustments import CURVE_X, ToneSettings


class CurveEditor(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.values = list(CURVE_X)
        self.active_point = None
        self.colors = DARK
        self.setFixedHeight(165)
        self.setAccessibleName("RGB 曲线，拖动五个控制点")

    def plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(9, 9, -9, -9)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.plot_rect()
        painter.fillRect(area, QColor(self.colors["canvas"]))
        painter.setPen(QPen(QColor(self.colors["grid"]), 1))
        for step in range(5):
            x = area.left() + step * area.width() / 4
            y = area.top() + step * area.height() / 4
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        painter.setPen(QPen(QColor(self.colors["guide"]), 1, Qt.PenStyle.DashLine))
        painter.drawLine(area.bottomLeft(), area.topRight())
        points = [
            QPointF(area.left() + area.width() * x / 255, area.bottom() - area.height() * y / 255)
            for x, y in zip(CURVE_X, self.values)
        ]
        accent = QColor(self.colors["accent"])
        painter.setPen(QPen(accent, 2))
        painter.drawPolyline(QPolygonF(points))
        painter.setBrush(accent)
        for point in points:
            painter.drawEllipse(point, 4, 4)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            area = self.plot_rect()
            x = (event.position().x() - area.left()) * 255 / area.width()
            self.active_point = min(range(len(CURVE_X)), key=lambda index: abs(CURVE_X[index] - x))
            self.move_point(event.position().y())

    def mouseMoveEvent(self, event) -> None:
        if self.active_point is not None:
            self.move_point(event.position().y())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.active_point = None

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
        self.curve.changed.connect(self.changed)
        curve_reset = ResetButton("RGB 曲线")
        curve_reset.clicked.connect(self.curve.reset)
        self.curve.changed.connect(lambda: curve_reset.setEnabled(tuple(self.curve.values) != CURVE_X))
        curve_row = QHBoxLayout()
        curve_row.addWidget(QLabel("RGB 曲线"))
        curve_row.addStretch()
        curve_row.addWidget(curve_reset)
        layout.addLayout(curve_row)
        layout.addWidget(self.curve)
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

    def settings(self) -> ToneSettings:
        return ToneSettings(
            **{key: row.slider.value() for key, row in self.controls.items()},
            hsl=tuple(self.hsl), curve=tuple(self.curve.values), equalize=self.equalize.isChecked(),
        )

    def reset(self) -> None:
        for row in self.controls.values():
            row.reset()
        self.equalize.setChecked(False)
        self.curve.reset()
        self.hsl = [(0, 0, 0)] * self.colors.count()
        self.colors.setCurrentIndex(0)
        self.show_color(0)
