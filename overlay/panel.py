from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QColorDialog, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from editor.widgets import SliderRow
from .annotations import TextSettings


class OverlayPanel(QWidget):
    changed = Signal()

    def __init__(self, defaults: TextSettings, placeholder: str):
        super().__init__()
        self.color = defaults.color
        self.custom_position = defaults.custom_position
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
        self.position.currentTextChanged.connect(self.change_position)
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
        ratio = self.devicePixelRatioF()
        size = self.fontMetrics().height()
        pixmap = QPixmap(round(size * ratio), round(size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#87939e"), 1))
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 3, 3)
        painter.end()
        self.color_button.setIcon(QIcon(pixmap))
        self.color_button.setIconSize(QSize(size, size))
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
            self.opacity.slider.value(), self.color, self.custom_position,
        )

    def change_position(self, position):
        if position != "自定义":
            self.set_position(position, None)
        self.changed.emit()

    def set_position(self, position, coordinates):
        self.custom_position = coordinates
        with QSignalBlocker(self.position):
            custom_index = self.position.findText("自定义")
            if coordinates is not None:
                if custom_index < 0:
                    self.position.addItem("自定义")
                self.position.setCurrentText("自定义")
            else:
                self.position.setCurrentText(position)
                if custom_index >= 0:
                    self.position.removeItem(custom_index)

    def set_settings(self, settings: TextSettings) -> None:
        if self.content.text() != settings.content:
            self.content.setText(settings.content)
        self.set_position(settings.position, settings.custom_position)
        self.size.slider.setValue(settings.size)
        self.opacity.slider.setValue(settings.opacity)
        self.color = settings.color
        self.update_color_button()
