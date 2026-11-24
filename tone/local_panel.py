from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from editor.i18n import tr
from editor.widgets import CheckBox, DropdownBox, SliderRow
from .local import MASK_NAMES, LocalMask


class LocalTonePanel(QWidget):
    changed = Signal()
    view_changed = Signal()

    def __init__(self):
        super().__init__()
        self.masks = ()
        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        self.add_radial = QPushButton("添加径向蒙版")
        self.add_linear = QPushButton("添加线性渐变")
        for button, kind in ((self.add_radial, "radial"), (self.add_linear, "linear")):
            buttons.addWidget(button, 1)
            button.clicked.connect(lambda checked=False, shape=kind: self.add_mask(shape))
        layout.addLayout(buttons)

        self.help = QLabel()
        self.help.setObjectName("fileInfo")
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        self.controls = QWidget()
        controls = QVBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        chooser = QHBoxLayout()
        self.selection = DropdownBox()
        self.selection.setAccessibleName("当前蒙版")
        self.delete = QPushButton("删除")
        self.delete.setAccessibleName("删除当前蒙版")
        self.delete.clicked.connect(self.remove_active)
        chooser.addWidget(self.selection, 1)
        chooser.addWidget(self.delete)
        controls.addLayout(chooser)
        options = QHBoxLayout()
        self.coverage = CheckBox("显示覆盖范围")
        self.inverted = CheckBox("反选")
        self.inverted.setToolTip("反转蒙版内外的调色范围")
        options.addWidget(self.coverage)
        options.addWidget(self.inverted)
        options.addStretch()
        controls.addLayout(options)
        self.sliders = {
            "feather": SliderRow("羽化", 0, 100, 60, suffix="%"),
            "exposure": SliderRow("曝光", -100, 100),
            "temperature": SliderRow("色温", -100, 100),
            "saturation": SliderRow("饱和度", -100, 100),
        }
        for name, row in self.sliders.items():
            controls.addWidget(row)
            row.slider.valueChanged.connect(lambda value, field=name: self.change_value(field, value))
        self.selection.currentIndexChanged.connect(self.sync_controls)
        self.inverted.toggled.connect(lambda checked: self.change_value("inverted", checked))
        self.coverage.toggled.connect(lambda _: self.view_changed.emit())
        layout.addWidget(self.controls)
        layout.addStretch()
        self.sync_controls()

    def active_mask(self) -> LocalMask | None:
        index = self.selection.currentIndex()
        return self.masks[index] if 0 <= index < len(self.masks) else None

    def set_masks(self, masks, active=None):
        index = self.selection.currentIndex() if active is None else active
        self.masks = masks
        with QSignalBlocker(self.selection):
            self.selection.clear()
            for position, mask in enumerate(masks, 1):
                self.selection.addItem(f"{position} · {tr(MASK_NAMES[mask.kind])}")
            if masks:
                self.selection.setCurrentIndex(max(0, min(index, len(masks) - 1)))
        self.sync_controls()

    def sync_controls(self):
        mask = self.active_mask()
        self.controls.setVisible(mask is not None)
        self.update_help(mask)
        if mask is not None:
            with QSignalBlocker(self.inverted):
                self.inverted.setChecked(mask.inverted)
            for field, row in self.sliders.items():
                with QSignalBlocker(row.slider):
                    row.slider.setValue(getattr(mask, field))
                row.update_value_display(row.slider.value())
        self.view_changed.emit()

    def retranslate(self):
        with QSignalBlocker(self.selection):
            for index, mask in enumerate(self.masks):
                self.selection.setItemText(index, f"{index + 1} · {tr(MASK_NAMES[mask.kind])}")
        self.update_help(self.active_mask())

    def update_help(self, mask):
        if mask is None:
            self.help.setText(tr("添加蒙版后，在画布上调整位置和范围。"))
        else:
            self.help.setText(tr(
                "拖动中心移动蒙版，拖动边缘调整大小。" if mask.kind == "radial" else
                "拖动中心移动渐变，两端调整方向和范围。\n实心端效果最强。"
            ))

    def add_mask(self, kind):
        mask = LocalMask() if kind == "radial" else LocalMask(kind="linear", extent=(0.0, 0.25))
        self.set_masks((*self.masks, mask), len(self.masks))
        self.changed.emit()

    def remove_active(self):
        index = self.selection.currentIndex()
        if index >= 0:
            self.set_masks(self.masks[:index] + self.masks[index + 1:], index)
            self.changed.emit()

    def change_value(self, field, value):
        mask = self.active_mask()
        if mask is not None:
            self.replace_active(replace(mask, **{field: value}))

    def replace_active(self, mask):
        index = self.selection.currentIndex()
        if index >= 0 and self.masks[index] != mask:
            self.masks = (*self.masks[:index], mask, *self.masks[index + 1:])
            self.changed.emit()
