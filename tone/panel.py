from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QHBoxLayout, QPushButton, QSizePolicy, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

from editor.theme import DARK
from editor.widgets import DropdownBox, ResetButton, SliderRow, draw_chevron, panel_heading
from .adjustments import CURVE_X, NEUTRAL_HSL, ToneSettings


HSL_SWATCHES = (
    (0, "红色", "#ea595b"), (6, "橙色", "#eb923e"), (1, "黄色", "#e2c447"), (2, "绿色", "#66b961"),
    (3, "青色", "#4ebdc2"), (4, "蓝色", "#638ce6"), (7, "紫色", "#966edb"), (5, "品红", "#ce65a8"),
)
LIGHT_CONTROLS = (
    ("brilliance", "光感"), ("brightness", "亮度"), ("exposure", "曝光"),
    ("highlights", "高光"), ("shadows", "阴影"), ("contrast", "对比度"),
)
TONE_SECTIONS_PREF = "tone/expandedSections"


class ToneSectionToggle(QPushButton):
    def __init__(self, title: str):
        super().__init__(title)
        self.setObjectName("toneSectionToggle")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adjusted_count = 0

    def set_adjusted_count(self, count: int) -> None:
        if count != self.adjusted_count:
            self.adjusted_count = count
            self.setAccessibleDescription(f"已调整 {count} 项" if count else "")
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        color = self.palette().buttonText().color()
        painter.save()
        painter.translate(8, self.height() / 2)
        if not self.isChecked():
            painter.rotate(-90)
        painter.scale(1.5, 1.5)
        draw_chevron(painter, QPointF(), color)
        painter.restore()
        if self.adjusted_count and not self.isChecked():
            font = self.font()
            font.setPointSizeF(9)
            font.setBold(False)
            painter.setFont(font)
            color.setAlphaF(0.68)
            painter.setPen(color)
            left = 36 + self.fontMetrics().horizontalAdvance(self.text())
            painter.drawText(QRectF(left, 0, self.width() - left, self.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             f"已调整 {self.adjusted_count} 项")


class ToneSectionHeader(QWidget):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("toneSectionHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(34)
        self.toggle = ToneSectionToggle(title)
        self.reset_button = QPushButton("重置本组")
        self.reset_button.setObjectName("toneGroupReset")
        self.reset_button.setAccessibleName(f"重置{title}组")
        self.reset_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.reset_button.hide()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 1)
        layout.setSpacing(6)
        layout.addWidget(self.toggle, 1)
        layout.addWidget(self.reset_button)
        self.toggle.installEventFilter(self)
        self.reset_button.installEventFilter(self)

    def set_adjusted_count(self, count: int) -> None:
        self.toggle.set_adjusted_count(count)
        if not count and self.reset_button.hasFocus():
            self.toggle.setFocus(Qt.FocusReason.OtherFocusReason)
        self.update_reset_visibility()

    def update_reset_visibility(self) -> None:
        interaction = self.underMouse() or self.toggle.hasFocus() or self.reset_button.hasFocus()
        self.reset_button.setVisible(self.toggle.adjusted_count > 0 and interaction)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update_reset_visibility()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update_reset_visibility()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self.update_reset_visibility()
        elif event.type() == QEvent.Type.FocusOut:
            QTimer.singleShot(0, self, self.update_reset_visibility)
        return super().eventFilter(watched, event)


class ToneHistogram(QWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("亮度直方图")
        self.setFixedHeight(90)
        self.colors = DARK
        self.bins = ()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(self.colors["border"]), 1))
        painter.setBrush(QColor(self.colors["canvas"]))
        painter.drawRoundedRect(frame, 5, 5)
        plot = frame.adjusted(8, 8, -8, -8)
        painter.setPen(QPen(QColor(self.colors["grid"]), 1))
        for fraction in (0.25, 0.5, 0.75):
            x = plot.left() + plot.width() * fraction
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        painter.drawLine(plot.bottomLeft(), plot.bottomRight())
        if len(self.bins) > 1 and (peak := max(self.bins)):
            fill = QPainterPath(plot.bottomLeft())
            spacing = plot.width() / (len(self.bins) - 1)
            for index, count in enumerate(self.bins):
                fill.lineTo(plot.left() + spacing * index, plot.bottom() - plot.height() * count / peak)
            fill.lineTo(plot.bottomRight())
            fill.closeSubpath()
            painter.fillPath(fill, QColor(self.colors["scroll_thumb"]))


class WhiteBalancePicker(QToolButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("whiteBalancePicker")
        self.setAccessibleName("白平衡吸管")
        self.setToolTip("白平衡吸管：点击图片中的中性灰区域取样")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(26, 24)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(45)
        painter.setPen(QPen(self.palette().buttonText().color(), 1.4, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawRoundedRect(QRectF(-2.5, -8, 5, 6.5), 1.5, 1.5)
        painter.drawLine(QPointF(-3.5, -1.5), QPointF(3.5, -1.5))
        tip = QPolygonF([QPointF(-2, -1.5), QPointF(-2, 4), QPointF(0, 7), QPointF(2, 4), QPointF(2, -1.5)])
        painter.drawPolyline(tip)


class HueSwatch(QToolButton):
    def __init__(self, name: str, color: str):
        super().__init__()
        self.setObjectName("hslSwatch")
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(28)
        self.color = QColor(color)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        if self.isChecked():
            painter.setPen(QPen(self.palette().buttonText().color(), 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawEllipse(center, 7, 7)


class CurveEditor(QWidget):
    changed = Signal()
    editing_started = Signal()
    editing_finished = Signal()

    def __init__(self):
        super().__init__()
        self.values = list(CURVE_X)
        self.active_point = None
        self.channel = 0
        self.colors = DARK
        self.setMouseTracking(True)
        self.setAccessibleName("色调曲线，拖动五个控制点")

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(236, self.fontMetrics().height() * 13))
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()

    def plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(12, 12, -12, -12)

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
        frame = area.adjusted(-9, -9, 9, 9)
        painter.fillRect(frame, QColor(self.colors["canvas"]))
        painter.setPen(QPen(QColor(self.colors["grid"]), 1))
        painter.drawRect(frame)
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
    LIGHT, COLOR, ADVANCED = range(3)
    SECTION_IDS = ("light", "color", "advanced")
    LIGHT_FIELDS = tuple(key for key, _ in LIGHT_CONTROLS)
    COLOR_FIELDS = ("temperature", "tint", "saturation")
    SECTION_FIELDS = (LIGHT_FIELDS, (*COLOR_FIELDS, "hsl"), ("equalize", "curve", "channel_curves"))

    def __init__(self, preferences: QSettings):
        super().__init__()
        self.preferences = preferences
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        self.histogram = ToneHistogram()
        layout.addWidget(self.histogram)
        self.section_layout = QVBoxLayout()
        self.section_layout.setSpacing(0)
        layout.addLayout(self.section_layout)
        self.sections = []
        light = self.add_section("光线")
        color = self.add_section("颜色")
        advanced = self.add_section("高级")
        self.controls = {}
        for key, title in LIGHT_CONTROLS:
            self.add_control(light, key, title)
        self.picker = WhiteBalancePicker()
        self.add_control(color, "temperature", "色温", gradient=("#6197e8", "#e5b34b"), action=self.picker)
        self.add_control(color, "tint", "色调", gradient=("#55ad77", "#d675b1"))
        self.add_control(color, "saturation", "全局饱和度")
        self.equalize = QCheckBox("亮度直方图均衡化")
        self.equalize.toggled.connect(self.changed)
        equalize_reset = ResetButton("亮度直方图均衡化")
        equalize_reset.clicked.connect(lambda: self.equalize.setChecked(False))
        self.equalize.toggled.connect(equalize_reset.setVisible)
        equalize_row = QHBoxLayout()
        equalize_row.addWidget(self.equalize)
        equalize_row.addStretch()
        equalize_row.addWidget(equalize_reset)
        advanced.addLayout(equalize_row)

        self.curve = CurveEditor()
        self.curves = [CURVE_X] * 4
        self.channel = DropdownBox()
        self.channel.addItems(["全部（RGB）", "红色（R）", "绿色（G）", "蓝色（B）"])
        self.channel.setAccessibleName("曲线通道")
        self.curve_reset = QPushButton("重置曲线")
        self.curve_reset.setToolTip("重置当前通道曲线")
        self.curve_reset.setEnabled(False)
        self.curve_reset.clicked.connect(self.curve.reset)
        self.curve.changed.connect(self.update_curve)
        self.channel.currentIndexChanged.connect(self.show_curve)
        advanced.addWidget(panel_heading("曲线"))
        advanced.addWidget(self.channel)
        advanced.addWidget(self.curve)
        advanced.addWidget(self.curve_reset, alignment=Qt.AlignmentFlag.AlignRight)

        color.addSpacing(8)
        hsl_heading = QHBoxLayout()
        hsl_heading.addWidget(panel_heading("HSL 色彩范围"), 1)
        self.hue_name = panel_heading("红色")
        hsl_heading.addWidget(self.hue_name)
        color.addLayout(hsl_heading)
        swatches = QHBoxLayout()
        swatches.setSpacing(3)
        self.hue_group = QButtonGroup(self)
        for index, name, swatch_color in HSL_SWATCHES:
            swatch = HueSwatch(name, swatch_color)
            self.hue_group.addButton(swatch, index)
            swatches.addWidget(swatch, 1)
        self.hue_group.button(0).setChecked(True)
        self.hue_group.idToggled.connect(self.select_hue)
        color.addLayout(swatches)
        self.hsl = list(NEUTRAL_HSL)
        self.hsl_controls = (SliderRow("色相", -60, 60), SliderRow("色域饱和度", -100, 100),
                             SliderRow("明度", -100, 100))
        for row in self.hsl_controls:
            row.slider.valueChanged.connect(self.update_color)
            color.addWidget(row)
        layout.addStretch()
        expanded = self.preferences.value(TONE_SECTIONS_PREF, ["light"], type=list)
        for index, section_id in enumerate(self.SECTION_IDS):
            self.open_section(index, section_id in expanded)
        self.changed.connect(self.update_section_counts)

    def add_section(self, title: str) -> QVBoxLayout:
        header = ToneSectionHeader(title)
        index = len(self.sections)
        header.toggle.clicked.connect(lambda checked: self.open_section(index, checked, save=True))
        header.reset_button.clicked.connect(lambda: self.reset_section(index))
        content = QWidget()
        content.hide()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 8, 0, 12)
        self.section_layout.addWidget(header)
        self.section_layout.addWidget(content)
        self.sections.append((header, content))
        return layout

    def open_section(self, index: int, expanded: bool = True, *, save: bool = False) -> None:
        if index == self.COLOR and not expanded:
            self.picker.setChecked(False)
        header, content = self.sections[index]
        header.toggle.setChecked(expanded)
        content.setVisible(expanded)
        if save:
            selected = [section_id for section_id, (header, _) in zip(self.SECTION_IDS, self.sections)
                        if header.toggle.isChecked()]
            self.preferences.setValue(TONE_SECTIONS_PREF, selected)

    def update_section_counts(self) -> None:
        light = sum(bool(self.controls[key].slider.value()) for key in self.LIGHT_FIELDS)
        color = sum(bool(self.controls[key].slider.value()) for key in self.COLOR_FIELDS)
        color += sum(bool(value) for band in self.hsl for value in band)
        advanced = int(self.equalize.isChecked()) + sum(curve != CURVE_X for curve in self.curves)
        for (header, _), count in zip(self.sections, (light, color, advanced)):
            header.set_adjusted_count(count)

    def reset_section(self, index: int) -> None:
        if index == self.COLOR:
            self.picker.setChecked(False)
        defaults = ToneSettings()
        values = {key: getattr(defaults, key) for key in self.SECTION_FIELDS[index]}
        self.set_settings(replace(self.settings(), **values))

    def add_control(self, layout, key, title, *, gradient=None, action=None) -> None:
        row = SliderRow(title, -100, 100, gradient=gradient, action=action)
        self.controls[key] = row
        row.slider.valueChanged.connect(self.changed)
        layout.addWidget(row)

    def select_hue(self, index: int, checked: bool) -> None:
        if checked:
            self.show_color(index)

    def show_color(self, index: int) -> None:
        self.hue_name.setText(self.hue_group.button(index).accessibleName())
        for row, value in zip(self.hsl_controls, self.hsl[index]):
            with QSignalBlocker(row.slider):
                row.slider.setValue(value)
            row.update_value_display(value)

    def update_color(self) -> None:
        self.hsl[self.hue_group.checkedId()] = tuple(row.slider.value() for row in self.hsl_controls)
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
        self.histogram.bins = histogram
        self.histogram.update()

    def settings(self) -> ToneSettings:
        return ToneSettings(
            **{key: row.slider.value() for key, row in self.controls.items()},
            hsl=tuple(self.hsl), curve=self.curves[0], equalize=self.equalize.isChecked(),
            channel_curves=tuple(self.curves[1:]),
        )

    def set_settings(self, settings: ToneSettings) -> None:
        previous = self.settings()
        with QSignalBlocker(self):
            for key, row in self.controls.items():
                row.slider.setValue(getattr(settings, key))
            self.equalize.setChecked(settings.equalize)
            self.curves = [settings.curve, *settings.channel_curves]
            self.show_curve(self.channel.currentIndex())
            self.hsl = list(settings.hsl)
            self.show_color(self.hue_group.checkedId())
        if self.settings() != previous:
            self.changed.emit()
