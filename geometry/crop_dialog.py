from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from editor.pipeline import FULL_FRAME
from editor.widgets import ImageCanvas
from .operations import crop_bounds


class CropCanvas(ImageCanvas):
    selection_changed = Signal()

    def __init__(self, image: QImage, box: tuple[float, float, float, float], source_size: QSize | None = None):
        super().__init__()
        self.set_image(image)
        self.box = box
        self.source_size = source_size or image.size()
        self.aspect = None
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
            self.drag_box = self.drag_selection(event.position())
            self.update()
            self.selection_changed.emit()

    def drag_selection(self, position: QPointF) -> QRectF:
        point = self.normalized(position)
        if self.aspect is not None:
            delta = point - self.anchor
            width = min(abs(delta.x()), abs(delta.y()) * self.aspect)
            height = width / self.aspect
            point = self.anchor + QPointF(width if delta.x() >= 0 else -width,
                                          height if delta.y() >= 0 else -height)
        return QRectF(self.anchor, point).normalized()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.anchor is None:
            return
        box = self.drag_selection(event.position())
        bounds = self.image_rect()
        pixel_width = max(1, min(6, bounds.width() * 0.1))
        pixel_height = max(1, min(6, bounds.height() * 0.1))
        if box.width() * bounds.width() >= pixel_width and box.height() * bounds.height() >= pixel_height:
            self.box = (box.left(), box.top(), box.right(), box.bottom())
        self.anchor = None
        self.drag_box = None
        self.update()
        self.selection_changed.emit()

    def set_aspect(self, ratio: float | None) -> None:
        self.aspect = None if ratio is None else ratio * self.source_size.height() / self.source_size.width()
        if self.aspect is not None:
            self.fit_aspect()

    def fit_aspect(self) -> None:
        left, top, right, bottom = self.box
        width = min(right - left, (bottom - top) * self.aspect)
        height = width / self.aspect
        x, y = (left + right) / 2, (top + bottom) / 2
        self.box = (x - width / 2, y - height / 2, x + width / 2, y + height / 2)
        self.update()
        self.selection_changed.emit()

    def reset(self) -> None:
        self.box = FULL_FRAME
        self.update()
        self.selection_changed.emit()

    def selection_rect(self) -> QRectF:
        if self.drag_box is not None:
            return self.drag_box
        left, top, right, bottom = self.box
        return QRectF(left, top, right - left, bottom - top)

    def selection_size(self) -> QSize:
        box = self.selection_rect()
        x1, y1, x2, y2 = crop_bounds(self.source_size.width(), self.source_size.height(),
                                    (box.left(), box.top(), box.right(), box.bottom()))
        return QSize(x2 - x1, y2 - y1)

    def paint_overlay(self, painter: QPainter) -> None:
        area = self.image_rect()
        box = self.selection_rect()
        selected = QRectF(
            area.left() + area.width() * box.left(), area.top() + area.height() * box.top(),
            area.width() * box.width(), area.height() * box.height(),
        )
        shade = QPainterPath()
        shade.addRect(area)
        shade.addRect(selected)
        painter.fillPath(shade, QColor(0, 0, 0, 150))
        for color, width in ((QColor(0, 0, 0, 125), 2), (QColor(255, 255, 255, 170), 1)):
            painter.setPen(QPen(color, width))
            for fraction in (1 / 3, 2 / 3):
                x = selected.left() + selected.width() * fraction
                y = selected.top() + selected.height() * fraction
                painter.drawLine(QPointF(x, selected.top()), QPointF(x, selected.bottom()))
                painter.drawLine(QPointF(selected.left(), y), QPointF(selected.right(), y))
        painter.setPen(QPen(QColor(self.colors["accent"]), 1))
        painter.drawRect(selected)


class CropDialog(QDialog):
    def __init__(self, image: QImage, box: tuple[float, float, float, float], parent=None,
                 *, source_size: QSize | None = None):
        super().__init__(parent)
        self.setWindowTitle("裁剪图片")
        unit = self.fontMetrics().height()
        available = self.screen().availableGeometry().size()
        self.resize(QSize(780, 600).boundedTo(available - QSize(unit * 2, unit * 4)))
        self.canvas = CropCanvas(image, box, source_size)
        self.canvas.setMinimumHeight(unit * 10)
        self.ratio = QComboBox()
        self.ratio.setAccessibleName("裁剪比例")
        for name, ratio in (("自由", None), ("1:1", 1.0), ("4:3", 4 / 3), ("16:9", 16 / 9), ("3:2", 3 / 2)):
            self.ratio.addItem(name, ratio)
        self.ratio.currentIndexChanged.connect(lambda: self.canvas.set_aspect(self.ratio.currentData()))
        self.dimensions = QLabel()
        self.dimensions.setObjectName("fileInfo")
        self.canvas.selection_changed.connect(self.update_dimensions)
        self.update_dimensions()
        buttons = QDialogButtonBox()
        apply = buttons.addButton("应用裁剪", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setObjectName("primary")
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        reset = QPushButton("恢复完整画幅")
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset.clicked.connect(self.reset_crop)
        layout = QVBoxLayout(self)
        options = QHBoxLayout()
        options.addWidget(QLabel("裁剪比例"))
        options.addWidget(self.ratio)
        options.addStretch()
        options.addWidget(self.dimensions)
        layout.addLayout(options)
        layout.addWidget(QLabel("在图片上拖动，框选要保留的区域。"))
        layout.addWidget(self.canvas, 1)
        layout.addWidget(buttons)

    def update_dimensions(self) -> None:
        size = self.canvas.selection_size()
        self.dimensions.setText(f"{size.width()} × {size.height()} 像素")

    def reset_crop(self) -> None:
        self.ratio.setCurrentIndex(0)
        self.canvas.reset()
