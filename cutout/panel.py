from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QColorDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from editor.widgets import DropdownBox
from .matte import CutoutSettings


class CutoutPanel(QWidget):
    requested = Signal()
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.settings = CutoutSettings()
        self.source_has_alpha = False
        self.busy = False
        self.selected_color = (255, 255, 255)
        layout = QVBoxLayout(self)

        self.start = QPushButton("抠出主体")
        self.start.setObjectName("primary")
        self.start.clicked.connect(lambda: self.requested.emit())
        layout.addWidget(self.start)
        self.hint = QLabel("首次抠图需下载模型，之后可离线使用。")
        self.hint.setObjectName("fileInfo")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.background_row = QWidget()
        row = QHBoxLayout(self.background_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("背景"))
        self.mode = DropdownBox()
        self.mode.setAccessibleName("背景类型")
        self.mode.addItems(("透明", "纯色"))
        self.mode.currentIndexChanged.connect(self.change_mode)
        row.addWidget(self.mode, 1)
        self.color = QPushButton()
        self.color.setAccessibleName("选择背景颜色")
        self.color.setToolTip("选择背景颜色")
        self.color.clicked.connect(self.pick_color)
        row.addWidget(self.color)
        layout.addWidget(self.background_row)

        self.restore = QPushButton("恢复原背景")
        self.restore.clicked.connect(self.restore_background)
        layout.addWidget(self.restore)
        layout.addStretch()
        self.sync_controls()

    def set_settings(self, settings: CutoutSettings, *, source_has_alpha: bool):
        self.settings = settings
        self.source_has_alpha = source_has_alpha
        if settings.color is not None:
            self.selected_color = settings.color
        self.sync_controls()

    def set_busy(self, busy: bool):
        self.busy = busy
        self.sync_controls()

    def sync_controls(self):
        has_matte = bool(self.settings.matte_png)
        self.start.setText("正在本地抠图…" if self.busy else "重新抠图" if has_matte else "抠出主体")
        self.start.setEnabled(not self.busy)
        self.hint.setVisible(not self.busy and not has_matte)
        self.background_row.setVisible(self.source_has_alpha or has_matte)
        self.background_row.setEnabled(not self.busy)
        self.restore.setVisible(has_matte or self.settings.color is not None)
        self.restore.setEnabled(not self.busy)
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(int(self.settings.color is not None))
        self.color.setVisible(self.settings.color is not None)
        color = QColor(*self.selected_color)
        swatch = QPixmap(14, 14)
        swatch.fill(color)
        self.color.setIcon(QIcon(swatch))
        self.color.setText(color.name().upper())

    def change_mode(self, index):
        self.change_settings(replace(self.settings, color=self.selected_color if index == 1 else None))

    def pick_color(self):
        chosen = QColorDialog.getColor(QColor(*self.selected_color), self, "选择背景颜色")
        if chosen.isValid():
            self.selected_color = (chosen.red(), chosen.green(), chosen.blue())
            self.change_settings(replace(self.settings, color=self.selected_color))

    def restore_background(self):
        self.change_settings(CutoutSettings())

    def change_settings(self, settings):
        if settings != self.settings:
            self.settings = settings
            self.sync_controls()
            self.changed.emit()
