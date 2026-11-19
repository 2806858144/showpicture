from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from editor.widgets import SliderRow
from .annotations import TextSettings


class OverlayPanel(QWidget):
    changed = Signal()

    def __init__(self, defaults: TextSettings, placeholder: str):
        super().__init__()
        self.defaults = defaults
        self.color = defaults.color
        self.content = QLineEdit()
        self.content.setPlaceholderText(placeholder)
        self.content.setMaxLength(120)
        self.position = QComboBox()
        self.position.addItems(["左上", "右上", "居中", "左下", "右下"])
        self.position.setCurrentText(defaults.position)
        self.size = SliderRow("字号（短边百分比）", 1, 15, defaults.size)
        self.opacity = SliderRow("不透明度（%）", 1, 100, defaults.opacity)
        self.color_button = QPushButton()
        self.update_color_button()
        self.color_button.clicked.connect(self.select_color)
        self.content.textChanged.connect(self.changed)
        self.position.currentTextChanged.connect(self.changed)
        self.size.slider.valueChanged.connect(self.changed)
        self.opacity.slider.valueChanged.connect(self.changed)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("内容"))
        layout.addWidget(self.content)
        layout.addWidget(QLabel("位置"))
        layout.addWidget(self.position)
        layout.addWidget(self.size)
        layout.addWidget(self.opacity)
        layout.addWidget(self.color_button)
        layout.addStretch()

    def update_color_button(self) -> None:
        self.color_button.setText(f"文字颜色  {self.color.upper()}")

    def select_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.color), self, "选择文字颜色")
        if color.isValid():
            self.color = color.name()
            self.update_color_button()
            self.changed.emit()

    def settings(self) -> TextSettings:
        return TextSettings(
            self.content.text(), self.position.currentText(), self.size.slider.value(),
            self.opacity.slider.value(), self.color,
        )

    def reset(self) -> None:
        self.content.clear()
        self.position.setCurrentText(self.defaults.position)
        self.size.reset()
        self.opacity.reset()
        self.color = self.defaults.color
        self.update_color_button()
