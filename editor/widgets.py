from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QStyle,
    QStyleOptionSlider, QVBoxLayout, QWidget,
)

from .theme import DARK


class ElidedLabel(QLabel):
    def set_filename(self, name: str) -> None:
        self.name = name
        self.update_text()

    def update_text(self) -> None:
        self.setText(self.fontMetrics().elidedText(getattr(self, "name", ""), Qt.TextElideMode.ElideMiddle, self.width()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update_text()


class ImageCanvas(QWidget):
    def __init__(self, placeholder: str = ""):
        super().__init__()
        self.image = QImage()
        self.placeholder = placeholder
        self.colors = DARK

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def image_rect(self) -> QRectF:
        if self.image.isNull():
            return QRectF()
        padding = min(self.fontMetrics().height(), self.width() / 4, self.height() / 4)
        area = QRectF(self.rect()).adjusted(padding, padding, -padding, -padding)
        scale = min(area.width() / self.image.width(), area.height() / self.image.height())
        rect = QRectF(0, 0, self.image.width() * scale, self.image.height() * scale)
        rect.moveCenter(area.center())
        return rect

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        if self.image.isNull():
            self.paint_empty(painter)
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(self.image_rect(), self.image, QRectF(self.image.rect()))
            self.paint_overlay(painter)

    def paint_overlay(self, painter: QPainter) -> None:
        pass

    def paint_empty(self, painter: QPainter) -> None:
        unit = self.fontMetrics().height()
        center = QRectF(self.rect()).center()
        icon = QRectF(0, 0, unit * 3.4, unit * 2.5)
        icon.moveCenter(center - QPointF(0, unit * 1.35))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.colors["guide"]), 1.5, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(icon, 8, 8)
        x, y = icon.center().x(), icon.center().y()
        painter.setPen(QPen(QColor(self.colors["accent"]), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x, y - unit / 2), QPointF(x, y + unit / 2))
        painter.drawLine(QPointF(x - unit / 3, y + unit / 6), QPointF(x, y + unit / 2))
        painter.drawLine(QPointF(x + unit / 3, y + unit / 6), QPointF(x, y + unit / 2))
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(QRectF(0, center.y() + unit / 2, self.width(), unit * 2),
                         Qt.AlignmentFlag.AlignCenter, self.placeholder)


class PreviewCanvas(ImageCanvas):
    toggle_zoom = Signal()

    def __init__(self, placeholder: str):
        super().__init__(placeholder)
        self.factor = 1
        self.offset = QPointF()
        self.drag_position = None
        self.setToolTip("双击切换放大和适应窗口，放大后可拖动查看细节")

    def set_zoom(self, factor: int):
        self.factor = factor
        self.offset = QPointF()
        self.drag_position = None
        self.setCursor(Qt.CursorShape.OpenHandCursor if factor > 1 else Qt.CursorShape.ArrowCursor)
        self.update()

    def image_rect(self) -> QRectF:
        rect = super().image_rect()
        center = rect.center()
        rect.setSize(rect.size() * self.factor)
        dx = max(0, (rect.width() - self.width()) / 2)
        dy = max(0, (rect.height() - self.height()) / 2)
        self.offset = QPointF(max(-dx, min(dx, self.offset.x())), max(-dy, min(dy, self.offset.y())))
        rect.moveCenter(center + self.offset)
        return rect

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.image.isNull():
            self.toggle_zoom.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.factor > 1:
            self.drag_position = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag_position is not None:
            self.offset += event.position() - self.drag_position
            self.drag_position = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.drag_position is not None:
            self.drag_position = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)


class ResetButton(QPushButton):
    def __init__(self, title: str):
        super().__init__("重置")
        self.setObjectName("parameterReset")
        self.setAccessibleName(f"重置{title}")
        self.setToolTip(f"重置{title}")
        self.setFixedSize(48, 24)
        self.setEnabled(False)


class DefaultSlider(QSlider):
    def __init__(self, default: int):
        super().__init__(Qt.Orientation.Horizontal)
        self.default = default
        self.colors = DARK
        self.setMinimumHeight(self.fontMetrics().height())

    def paintEvent(self, event) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_Slider
        handle = QStyle.SubControl.SC_SliderHandle
        style = self.style()

        def center_at(value: int):
            option.sliderPosition = value
            return QRectF(style.subControlRect(control, option, handle, self)).center()

        current = center_at(self.sliderPosition())
        start, end = center_at(self.minimum()), center_at(self.maximum())
        neutral = center_at(self.default)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = QColor(self.colors["accent"] if self.isEnabled() else self.colors["disabled_text"])
        painter.setPen(QPen(QColor(self.colors["track"]), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(start, end)
        if current != neutral:
            painter.setPen(QPen(active, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(neutral, current)
        if self.minimum() < self.default < self.maximum():
            painter.setPen(QPen(QColor(self.colors["muted"]), 1))
            painter.drawLine(neutral - QPointF(0, 7), neutral + QPointF(0, 7))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(active)
        painter.drawEllipse(current, 6, 6)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(active, 1))
            painter.drawEllipse(current, 8, 8)


class SliderRow(QWidget):
    def __init__(self, title: str, minimum: int, maximum: int, default: int = 0):
        super().__init__()
        self.default = default
        self.slider = DefaultSlider(default)
        self.slider.setRange(minimum, maximum)
        self.slider.setAccessibleName(title)
        self.slider.setValue(default)
        self.value = QLabel()
        self.value.setObjectName("parameterValue")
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
        self.update_value_display(default)

    def update_value_display(self, number: int) -> None:
        self.value.setText(f"{number:+d}" if self.slider.minimum() < 0 and number else str(number))
        changed = number != self.default
        if self.value.property("adjusted") != changed:
            self.value.setProperty("adjusted", changed)
            self.value.style().unpolish(self.value)
            self.value.style().polish(self.value)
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
        # Combo box popups are QObject children in separate windows. Keep their
        # item viewports out of the panel's drag-to-scroll gesture.
        panel_widgets = (widget for widget in content.findChildren(QWidget) if content.isAncestorOf(widget))
        for widget in (self.viewport(), content, *panel_widgets):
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
