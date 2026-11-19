from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from .theme import DARK


class ImageCanvas(QWidget):
    def __init__(self, placeholder: str = ""):
        super().__init__()
        self.image = QImage()
        self.placeholder = placeholder
        self.colors = DARK
        self.setMinimumSize(220, 200)

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def image_rect(self) -> QRectF:
        if self.image.isNull():
            return QRectF()
        area = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        scale = min(area.width() / self.image.width(), area.height() / self.image.height())
        rect = QRectF(0, 0, self.image.width() * scale, self.image.height() * scale)
        rect.moveCenter(area.center())
        return rect

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        if self.image.isNull():
            painter.setPen(QColor(self.colors["muted"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.placeholder)
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(self.image_rect(), self.image, QRectF(self.image.rect()))
            self.paint_overlay(painter)

    def paint_overlay(self, painter: QPainter) -> None:
        pass


class ResetButton(QPushButton):
    def __init__(self, title: str):
        super().__init__("重置")
        self.setObjectName("parameterReset")
        self.setAccessibleName(f"重置{title}")
        self.setToolTip(f"重置{title}")
        self.setFixedSize(48, 24)
        self.setEnabled(False)


class SliderRow(QWidget):
    def __init__(self, title: str, minimum: int, maximum: int, default: int = 0):
        super().__init__()
        self.default = default
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setAccessibleName(title)
        self.slider.setValue(default)
        self.value = QLabel(str(default))
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setMinimumWidth(35)
        self.reset_button = ResetButton(title)
        self.reset_button.clicked.connect(self.reset)
        self.slider.valueChanged.connect(self.update_value_display)
        caption = QHBoxLayout()
        caption.addWidget(QLabel(title))
        caption.addStretch()
        caption.addWidget(self.value)
        caption.addWidget(self.reset_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addLayout(caption)
        layout.addWidget(self.slider)

    def update_value_display(self, number: int) -> None:
        self.value.setText(str(number))
        self.reset_button.setEnabled(number != self.default)

    def reset(self) -> None:
        self.slider.setValue(self.default)


class DragScrollArea(QScrollArea):
    def __init__(self, content: QWidget):
        super().__init__()
        self.drag_targets = set()
        self.drag_start = None
        self.dragging = False
        self.setWidgetResizable(True)
        self.setWidget(content)
        # Only passive areas handle scrolling gestures. Sliders, buttons and the
        # curve editor retain their own mouse interactions.
        for widget in (self.viewport(), content, *content.findChildren(QWidget)):
            if type(widget) is QWidget or isinstance(widget, (QLabel, SliderRow)):
                self.drag_targets.add(widget)
                widget.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if watched not in self.drag_targets:
            return super().eventFilter(watched, event)
        event_type = event.type()
        scrollbar = self.verticalScrollBar()
        if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if scrollbar.maximum() > scrollbar.minimum():
                self.drag_start = (event.globalPosition().y(), scrollbar.value())
                self.dragging = False
                return True
        elif event_type == QEvent.Type.MouseMove and self.drag_start is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                y, value = self.drag_start
                distance = round(y - event.globalPosition().y())
                if self.dragging or abs(distance) >= QApplication.startDragDistance():
                    self.dragging = True
                    scrollbar.setValue(value + distance)
                return True
            self.drag_start = None
        elif event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self.drag_start is not None:
                self.drag_start = None
                return True
        return super().eventFilter(watched, event)
