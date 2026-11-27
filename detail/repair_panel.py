from math import sqrt

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from editor.i18n import tr
from editor.widgets import SliderRow, panel_heading
from .repair import DEFAULT_REPAIR_ALGORITHM, MAX_BRUSH_DIAMETER
from .repair_brush import DEFAULT_BRUSH_DIAMETER


BRUSH_PRESETS = (12, 24, 48, 96)
ALGORITHM_LABELS = {"ns": "平滑渐变", "telea": "边缘纹理"}


class BrushPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.diameter = DEFAULT_BRUSH_DIAMETER
        self.setFixedHeight(100)

    def set_diameter(self, diameter):
        self.diameter = diameter
        self.setAccessibleName(tr("笔刷预览 · {diameter} px", diameter=diameter))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#394149"), 1))
        painter.setBrush(QColor("#171b20"))
        painter.drawRoundedRect(bounds, 7, 7)

        center = QPointF(bounds.center().x(), 39)
        painter.setPen(QPen(QColor("#404952"), 1))
        painter.drawLine(center - QPointF(4, 0), center + QPointF(4, 0))
        painter.drawLine(center - QPointF(0, 4), center + QPointF(0, 4))
        # Compress the largest sizes so the entire circle fits in the preview.
        radius = 33 * sqrt(self.diameter / MAX_BRUSH_DIAMETER)
        painter.setPen(QPen(QColor("#f0f3f5"), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QColor("#e2e8ed"))
        painter.drawText(QRectF(0, 76, self.width(), 18), Qt.AlignmentFlag.AlignCenter, f"{self.diameter} px")


class RepairPanel(QWidget):
    undo_requested = Signal()
    clear_requested = Signal()
    visibility_requested = Signal()
    algorithm_changed = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        card, brush = self.make_card("笔刷预览")
        self.preview = BrushPreview()
        brush.addWidget(self.preview)
        self.diameter = SliderRow("笔刷直径", 1, MAX_BRUSH_DIAMETER, DEFAULT_BRUSH_DIAMETER, suffix=" px")
        self.diameter.slider.setToolTip("按原图像素计量，随画布缩放显示。")
        self.diameter.slider.valueChanged.connect(self.update_diameter)
        brush.addWidget(self.diameter)
        presets = QHBoxLayout()
        presets.setSpacing(5)
        self.presets = {}
        for diameter in BRUSH_PRESETS:
            button = QPushButton(f"{diameter} px")
            button.setObjectName("repairPreset")
            button.setCheckable(True)
            button.clicked.connect(lambda _, diameter=diameter: self.choose_diameter(diameter))
            presets.addWidget(button, 1)
            self.presets[diameter] = button
        brush.addLayout(presets)
        self.block_hint = QLabel()
        self.block_hint.setObjectName("repairHelp")
        self.block_hint.setWordWrap(True)
        brush.addWidget(self.block_hint)
        layout.addWidget(card)

        card, records = self.make_card("修复记录")
        self.count = QLabel()
        self.count.setObjectName("repairCount")
        records.addWidget(self.count)
        actions = QHBoxLayout()
        actions.setSpacing(5)
        self.undo_stroke = QPushButton("撤销上一笔")
        self.undo_stroke.setToolTip("移除最后一条修复笔迹。")
        self.undo_stroke.clicked.connect(self.undo_requested)
        self.clear_strokes = QPushButton("清空全部修复")
        self.clear_strokes.clicked.connect(self.clear_requested)
        actions.addWidget(self.undo_stroke, 1)
        actions.addWidget(self.clear_strokes, 1)
        records.addLayout(actions)
        self.visibility = QPushButton("隐藏修复效果")
        self.visibility.setToolTip("切换画布对比，导出时会保留修复。")
        self.visibility.clicked.connect(self.visibility_requested)
        records.addWidget(self.visibility)
        for button in (self.undo_stroke, self.clear_strokes, self.visibility):
            button.setObjectName("repairAction")
        layout.addWidget(card)

        self.algorithm_card, algorithms = self.make_card("修复算法")
        switch = QHBoxLayout()
        switch.setSpacing(3)
        self.algorithm_group = QButtonGroup(self)
        self.algorithms = {}
        for method, title in ALGORITHM_LABELS.items():
            button = QPushButton(title)
            button.setObjectName("repairAlgorithm")
            button.setCheckable(True)
            button.setToolTip("用于接下来的笔刷修复。")
            button.clicked.connect(lambda _, method=method: self.algorithm_changed.emit(method))
            self.algorithm_group.addButton(button)
            self.algorithms[method] = button
            switch.addWidget(button, 1)
        self.algorithms[DEFAULT_REPAIR_ALGORITHM].setChecked(True)
        algorithms.addLayout(switch)
        layout.addWidget(self.algorithm_card)

        card, tips = self.make_card("操作提示")
        instruction = QLabel("点击或拖过污点，松开后应用修复。")
        instruction.setObjectName("repairHelp")
        instruction.setWordWrap(True)
        tips.addWidget(instruction)
        shortcuts = QGridLayout()
        shortcuts.setHorizontalSpacing(8)
        shortcuts.setVerticalSpacing(4)
        for row, (keys, caption) in enumerate((
            ("Shift + 拖动", "放大后平移画布"),
            ("Ctrl+Z", "撤销上一步编辑"),
            ("Esc", "取消当前笔迹"),
        )):
            key = QLabel(keys)
            key.setObjectName("repairShortcutKey")
            detail = QLabel(caption)
            detail.setObjectName("repairHelp")
            detail.setWordWrap(True)
            shortcuts.addWidget(key, row, 0, Qt.AlignmentFlag.AlignLeft)
            shortcuts.addWidget(detail, row, 1)
        shortcuts.setColumnStretch(1, 1)
        tips.addLayout(shortcuts)
        layout.addWidget(card)
        layout.addStretch()

        self.update_diameter(DEFAULT_BRUSH_DIAMETER)
        self.set_state(0, hidden=False, split=False)

    @staticmethod
    def make_card(title):
        card = QFrame()
        card.setObjectName("repairCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(6)
        layout.addWidget(panel_heading(title))
        return card, layout

    def choose_diameter(self, value):
        self.presets[value].setChecked(True)
        self.diameter.slider.setValue(value)

    def update_diameter(self, value):
        self.preview.set_diameter(value)
        for diameter, button in self.presets.items():
            button.setChecked(diameter == value)

    def set_state(self, count, *, hidden, split):
        self.count.setText(tr("已修复 {count} 处", count=count))
        self.visibility.setText(tr("显示修复效果" if hidden else "隐藏修复效果"))
        for button in (self.undo_stroke, self.clear_strokes, self.visibility):
            button.setEnabled(count > 0)
        self.diameter.setEnabled(not split)
        self.algorithm_card.setEnabled(not split)
        for button in self.presets.values():
            button.setEnabled(not split)
        hint = ""
        if split:
            hint = "分割对比已开启。点击顶部「分割对比」退出后即可使用笔刷。"
        elif hidden:
            hint = "修复效果已隐藏。重新显示后可继续涂抹。"
        self.block_hint.setText(tr(hint))
        self.block_hint.setVisible(bool(hint))
        self.preview.setAccessibleName(tr("笔刷预览 · {diameter} px", diameter=self.preview.diameter))
