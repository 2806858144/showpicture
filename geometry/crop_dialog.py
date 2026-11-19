from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout

from editor.pipeline import FULL_FRAME
from editor.widgets import ImageCanvas


class CropCanvas(ImageCanvas):
    def __init__(self, image: QImage, box: tuple[float, float, float, float]):
        super().__init__()
        self.set_image(image)
        self.box = box
        self.anchor = None
        self.drag_box = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def normalized(self, point: QPointF) -> QPointF:
        rect = self.image_rect()
        x = (point.x() - rect.left()) / rect.width()
        y = (point.y() - rect.top()) / rect.height()
        return QPointF(max(0, min(1, x)), max(0, min(1, y)))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.image_rect().contains(event.position()):
            self.anchor = self.normalized(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self.anchor is not None:
            point = self.normalized(event.position())
            self.drag_box = QRectF(self.anchor, point).normalized()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.anchor is None:
            return
        box = QRectF(self.anchor, self.normalized(event.position())).normalized()
        bounds = self.image_rect()
        pixel_width = max(1, min(6, bounds.width() * 0.1))
        pixel_height = max(1, min(6, bounds.height() * 0.1))
        if box.width() * bounds.width() >= pixel_width and box.height() * bounds.height() >= pixel_height:
            self.box = (box.left(), box.top(), box.right(), box.bottom())
        self.anchor = None
        self.drag_box = None
        self.update()

    def reset(self) -> None:
        self.box = FULL_FRAME
        self.update()

    def paint_overlay(self, painter: QPainter) -> None:
        area = self.image_rect()
        box = self.drag_box
        if box is None:
            left, top, right, bottom = self.box
            box = QRectF(left, top, right - left, bottom - top)
        selected = QRectF(
            area.left() + area.width() * box.left(), area.top() + area.height() * box.top(),
            area.width() * box.width(), area.height() * box.height(),
        )
        shade = QPainterPath()
        shade.addRect(area)
        shade.addRect(selected)
        painter.fillPath(shade, QColor(0, 0, 0, 150))
        painter.setPen(QPen(QColor(self.colors["accent"]), 1))
        painter.drawRect(selected)


class CropDialog(QDialog):
    def __init__(self, image: QImage, box: tuple[float, float, float, float], parent=None):
        super().__init__(parent)
        self.setWindowTitle("裁剪图片")
        self.resize(780, 600)
        self.canvas = CropCanvas(image, box)
        buttons = QDialogButtonBox()
        apply = buttons.addButton("应用裁剪", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setObjectName("primary")
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        reset = QPushButton("恢复完整画幅")
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset.clicked.connect(self.canvas.reset)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("在图片上拖动，框选要保留的区域。"))
        layout.addWidget(self.canvas, 1)
        layout.addWidget(buttons)
