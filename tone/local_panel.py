from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from editor.animated_menu import AnimatedDropdownButton
from editor.i18n import tr
from editor.theme import DARK
from editor.widgets import CheckableItemDelegate, CheckBox, SliderRow, panel_heading
from .local import MASK_NAMES, MASK_PRESETS, LocalMask


MASK_CREATION = {
    "radial": ("添加径向蒙版", "突出人像或画面局部。"),
    "linear": ("添加线性渐变", "让天空或地面平滑过渡。"),
}


class MaskDiagram(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.colors = DARK
        self.setFixedHeight(52)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        center = rect.center()
        tile = QPainterPath()
        tile.addRoundedRect(rect, 6, 6)
        painter.fillPath(tile, QColor(self.colors["canvas"]))
        painter.setClipPath(tile)

        tint = QColor(self.colors["accent"])
        tint.setAlpha(116)
        clear = QColor(tint)
        clear.setAlpha(0)
        if self.kind == "radial":
            gradient = QRadialGradient(center, rect.height() * 0.62)
        else:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0, tint)
        gradient.setColorAt(1, clear)
        painter.fillPath(tile, gradient)

        ink = QColor(self.colors["accent_label"])
        painter.setPen(QPen(ink, 1.2))
        if self.kind == "radial":
            painter.drawEllipse(center, 11, 11)
        else:
            half_width = min(36, rect.width() * 0.4)
            painter.drawLine(center - QPointF(half_width, 0), center + QPointF(half_width, 0))
        ink.setAlpha(155)
        painter.setPen(QPen(ink, 1, Qt.PenStyle.DashLine))
        if self.kind == "radial":
            painter.drawEllipse(center, 19, 19)
        else:
            for offset in (-12, 12):
                painter.drawLine(center + QPointF(-half_width, offset), center + QPointF(half_width, offset))


class MaskCreateButton(QPushButton):
    def __init__(self, kind, action, description):
        super().__init__()
        self.setObjectName("maskCreateCard")
        self.setAccessibleName(action)
        self.setAccessibleDescription(description)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(128)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(5)
        self.diagram = MaskDiagram(kind)
        title = QLabel(MASK_NAMES[kind])
        title.setObjectName("maskCreateTitle")
        summary = QLabel(description)
        summary.setObjectName("maskHelp")
        summary.setWordWrap(True)
        for widget in (self.diagram, title, summary):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(widget)
        layout.addStretch()


def mask_layer_icon(kind, color, ratio):
    pixmap = QPixmap(QSize(18, 18) * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if kind == "radial":
        painter.drawEllipse(QPointF(9, 9), 6.3, 6.3)
        painter.drawEllipse(QPointF(9, 9), 2.6, 2.6)
    elif kind in ("subject", "sky"):
        painter.drawEllipse(QPointF(9, 5), 2.7, 2.7)
        painter.drawArc(QRectF(3, 9, 12, 12), 0, 180 * 16)
    else:
        for y, inset in ((4, 5), (9, 2), (14, 5)):
            painter.drawLine(inset, y, 18 - inset, y)
    painter.end()
    icon = QIcon(pixmap)
    icon.addPixmap(pixmap, QIcon.Mode.Selected)
    return icon


class LocalTonePanel(QWidget):
    changed = Signal()
    view_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("localTonePanel")
        self.masks = ()
        self.icons = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.empty = QWidget()
        self.editing = QWidget()
        for state in (self.empty, self.editing):
            box = QVBoxLayout(state)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(10)
            layout.addWidget(state)
        self.build_creation(self.empty.layout())
        self.build_layers(self.editing.layout())
        self.build_controls(self.editing.layout())
        layout.addStretch()
        self.sync_controls()

    @staticmethod
    def add_card(layout, title):
        card = QFrame()
        card.setObjectName("localToneCard")
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(7)
        box.addWidget(panel_heading(title))
        layout.addWidget(card)
        return box

    def build_creation(self, layout):
        layout.addWidget(panel_heading("创建蒙版"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.creation_buttons = {}
        for kind, (action, description) in MASK_CREATION.items():
            button = MaskCreateButton(kind, action, description)
            button.clicked.connect(lambda _, kind=kind: self.add_mask(kind))
            row.addWidget(button, 1)
            self.creation_buttons[kind] = button
        layout.addLayout(row)
        presets = self.add_card(layout, "常用局部预设")
        self.preset_buttons = {}
        for name, mask in MASK_PRESETS:
            button = QPushButton(name)
            button.setObjectName("localMaskAction")
            button.clicked.connect(lambda _, mask=mask: self.append_mask(mask))
            presets.addWidget(button)
            self.preset_buttons[name] = button

    def build_layers(self, layout):
        layers = self.add_card(layout, "蒙版层")
        self.layer_list = QListWidget()
        self.layer_list.setObjectName("localMaskList")
        self.layer_list.setAccessibleName("蒙版层（勾选以显示）")
        self.layer_list.setItemDelegate(CheckableItemDelegate(self.layer_list))
        self.layer_list.setIconSize(QSize(18, 18))
        self.layer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.layer_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.layer_list.currentRowChanged.connect(self.sync_controls)
        self.layer_list.itemChanged.connect(self.update_visibility)
        layers.addWidget(self.layer_list)
        actions = QHBoxLayout()
        self.duplicate = QPushButton("复制")
        self.duplicate.setAccessibleName("复制当前蒙版")
        self.duplicate.clicked.connect(self.duplicate_active)
        self.delete = QPushButton("删除")
        self.delete.setAccessibleName("删除当前蒙版")
        self.delete.clicked.connect(self.remove_active)
        for button in (self.duplicate, self.delete):
            button.setObjectName("localMaskAction")
            actions.addWidget(button)
        layers.addLayout(actions)

        choices = QHBoxLayout()
        choices.setSpacing(4)
        self.compact_buttons = {}
        for kind, (action, _) in MASK_CREATION.items():
            button = QPushButton(action)
            button.setObjectName("localMaskAction")
            button.clicked.connect(lambda _, kind=kind: self.add_mask(kind))
            choices.addWidget(button, 1)
            self.compact_buttons[kind] = button
        layers.addLayout(choices)
        self.preset_menu = AnimatedDropdownButton("常用局部预设")
        for name, mask in MASK_PRESETS:
            self.preset_menu.menu().addAction(name, lambda checked=False, mask=mask: self.append_mask(mask))
        layers.addWidget(self.preset_menu)

    def build_controls(self, layout):
        geometry = self.add_card(layout, "蒙版范围")
        options = QHBoxLayout()
        self.coverage = CheckBox("显示覆盖范围")
        self.inverted = CheckBox("反选")
        self.inverted.setToolTip("反转蒙版内外的调色范围")
        self.inverted.toggled.connect(lambda checked: self.change_value("inverted", checked))
        self.coverage.toggled.connect(lambda _: self.view_changed.emit())
        options.addWidget(self.coverage)
        options.addWidget(self.inverted)
        options.addStretch()
        geometry.addLayout(options)
        self.sliders = {}
        self.add_slider(geometry, "feather", SliderRow("羽化", 0, 100, 60, suffix="%"))
        self.help = QLabel()
        self.help.setObjectName("maskHelp")
        self.help.setWordWrap(True)
        geometry.addWidget(self.help)

        light = self.add_card(layout, "光线")
        color = self.add_card(layout, "色彩")
        for box, fields in (
            (light, (("exposure", "曝光"), ("contrast", "对比度"), ("highlights", "高光"), ("shadows", "阴影"))),
            (color, (("temperature", "色温"), ("saturation", "饱和度"))),
        ):
            for field, title in fields:
                self.add_slider(box, field, SliderRow(title, -100, 100))

    def add_slider(self, box, field, row):
        box.addWidget(row)
        row.slider.valueChanged.connect(lambda value: self.change_value(field, value))
        self.sliders[field] = row

    def active_mask(self) -> LocalMask | None:
        index = self.layer_list.currentRow()
        return self.masks[index] if 0 <= index < len(self.masks) else None

    def set_masks(self, masks, active=None):
        index = self.layer_list.currentRow() if active is None else active
        self.masks = masks
        with QSignalBlocker(self.layer_list):
            while self.layer_list.count() > len(masks):
                self.layer_list.takeItem(self.layer_list.count() - 1)
            for row, mask in enumerate(masks):
                item = self.layer_list.item(row)
                if item is None:
                    item = QListWidgetItem()
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    self.layer_list.addItem(item)
                self.update_item(item, row, mask)
            if masks:
                row = max(0, min(index, len(masks) - 1))
                self.layer_list.setCurrentRow(row)
                height = sum(self.layer_list.sizeHintForRow(i) for i in range(min(4, len(masks))))
                self.layer_list.setFixedHeight(height + 2 * self.layer_list.frameWidth() + 2)
                self.layer_list.scrollToItem(self.layer_list.currentItem())
        self.sync_controls()

    def update_item(self, item, row, mask):
        item.setText(f"{row + 1} · {tr(MASK_NAMES[mask.kind])}")
        item.setIcon(self.icons.get(mask.kind, QIcon()))
        item.setCheckState(Qt.CheckState.Checked if mask.visible else Qt.CheckState.Unchecked)

    def sync_controls(self):
        mask = self.active_mask()
        self.empty.setVisible(not self.masks)
        self.editing.setVisible(bool(self.masks))
        for button in (self.delete, self.duplicate):
            button.setEnabled(mask is not None)
        self.update_help(mask)
        if mask is not None:
            self.coverage.setEnabled(mask.visible)
            self.sliders["feather"].setEnabled(mask.kind not in ("subject", "sky"))
            with QSignalBlocker(self.inverted):
                self.inverted.setChecked(mask.inverted)
            for field, row in self.sliders.items():
                with QSignalBlocker(row.slider):
                    row.slider.setValue(getattr(mask, field))
                row.update_value_display(row.slider.value())
        self.view_changed.emit()

    def set_theme(self, colors):
        self.icons = {kind: mask_layer_icon(kind, colors["text"], self.devicePixelRatioF()) for kind in MASK_NAMES}
        self.layer_list.itemDelegate().check_ink = QColor(colors["accent_text"])
        for button in self.creation_buttons.values():
            button.diagram.colors = colors
            button.diagram.update()
        self.retranslate()

    def retranslate(self):
        with QSignalBlocker(self.layer_list):
            for row, mask in enumerate(self.masks):
                self.update_item(self.layer_list.item(row), row, mask)
        self.update_help(self.active_mask())

    def update_help(self, mask):
        if mask is None:
            return
        if not mask.visible:
            hint = "蒙版已隐藏，勾选后可在画布上调整。"
        elif mask.kind == "radial":
            hint = "拖动中心移动蒙版，拖动边缘调整大小。"
        elif mask.kind == "sky":
            hint = "蒙版跟随原图天空区域，显示覆盖可检查范围。"
        elif mask.kind == "subject":
            hint = "蒙版跟随原图主体轮廓。反向可调整背景，显示覆盖可检查范围。"
        else:
            hint = "拖动中心移动渐变，两端调整方向和范围。\n实心端效果最强。"
        self.help.setText(tr(hint))

    def add_mask(self, kind):
        mask = LocalMask() if kind == "radial" else LocalMask(kind="linear", extent=(0.0, 0.25))
        self.append_mask(mask)

    def append_mask(self, mask):
        self.set_masks((*self.masks, mask), len(self.masks))
        self.changed.emit()

    def duplicate_active(self):
        mask = self.active_mask()
        if mask is not None:
            index = self.layer_list.currentRow() + 1
            self.set_masks((*self.masks[:index], mask, *self.masks[index:]), index)
            self.changed.emit()

    def remove_active(self):
        index = self.layer_list.currentRow()
        if index >= 0:
            self.set_masks(self.masks[:index] + self.masks[index + 1:], index)
            self.changed.emit()

    def update_visibility(self, item):
        index = self.layer_list.row(item)
        mask = self.masks[index]
        visible = item.checkState() == Qt.CheckState.Checked
        if mask.visible != visible:
            self.masks = (*self.masks[:index], replace(mask, visible=visible), *self.masks[index + 1:])
            if index == self.layer_list.currentRow():
                self.sync_controls()
            self.changed.emit()

    def change_value(self, field, value):
        mask = self.active_mask()
        if mask is not None:
            self.replace_active(replace(mask, **{field: value}))

    def replace_active(self, mask):
        index = self.layer_list.currentRow()
        if index >= 0 and self.masks[index] != mask:
            self.masks = (*self.masks[:index], mask, *self.masks[index + 1:])
            self.changed.emit()
