from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from editor.i18n import tr
from editor.pipeline import FULL_FRAME
from editor.shortcut_bindings import shortcut_modifier
from editor.widgets import DropdownBox, ImageCanvas
from .operations import CROP_RATIOS, crop_bounds


class CropCanvas(ImageCanvas):
    selection_changed = Signal()

    HANDLES = {
        (-1, -1): Qt.CursorShape.SizeFDiagCursor,
        (0, -1): Qt.CursorShape.SizeVerCursor,
        (1, -1): Qt.CursorShape.SizeBDiagCursor,
        (-1, 0): Qt.CursorShape.SizeHorCursor,
        (1, 0): Qt.CursorShape.SizeHorCursor,
        (-1, 1): Qt.CursorShape.SizeBDiagCursor,
        (0, 1): Qt.CursorShape.SizeVerCursor,
        (1, 1): Qt.CursorShape.SizeFDiagCursor,
    }

    def __init__(self, image: QImage, box: tuple[float, float, float, float], source_size: QSize | None = None):
        super().__init__()
        self.set_image(image)
        self.box = box
        self.source_size = source_size or image.size()
        self.aspect = None
        self.drag_origin = None
        self.start_box = None
        self.drag_handle = None
        self.drag_box = None
        self.setMouseTracking(True)

    def normalized(self, point: QPointF) -> QPointF:
        rect = self.image_rect()
        return QPointF((point.x() - rect.left()) / rect.width(), (point.y() - rect.top()) / rect.height())

    @staticmethod
    def handle_point(rect: QRectF, direction: tuple[int, int]) -> QPointF:
        x, y = direction
        center = rect.center()
        return center + QPointF(x * rect.width() / 2, y * rect.height() / 2)

    def handle_at(self, position: QPointF):
        rect = self.display_selection()
        if rect.isEmpty():
            return None
        nearest = None
        nearest_distance = 10
        for direction in self.HANDLES:
            delta = self.handle_point(rect, direction) - position
            distance = max(abs(delta.x()), abs(delta.y()))
            if distance < nearest_distance:
                nearest, nearest_distance = direction, distance
        return nearest

    def can_move_selection(self, position: QPointF) -> bool:
        return self.box != FULL_FRAME and self.display_selection().contains(position)

    def update_cursor(self, position: QPointF) -> None:
        handle = self.handle_at(position)
        if handle is not None:
            self.setCursor(self.HANDLES[handle])
        elif self.can_move_selection(position):
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        elif self.image_rect().contains(position):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.image_rect().isEmpty():
            return
        position = event.position()
        handle = self.handle_at(position)
        if handle is None and not self.image_rect().contains(position):
            return
        redraw = shortcut_modifier(self, "redraw_crop", event.modifiers())
        if handle is None and self.can_move_selection(position) and not redraw:
            handle = (0, 0)
        if redraw:
            handle = None
        self.drag_origin = self.normalized(position)
        self.start_box = self.selection_rect()
        self.drag_handle = handle
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self.drag_origin is None:
            self.update_cursor(event.position())
            return
        self.drag_box = self.drag_selection(event.position())
        self.update()
        self.selection_changed.emit()

    def drag_selection(self, position: QPointF) -> QRectF:
        point = self.normalized(position)
        if self.drag_handle is None:
            return self.draw_selection(point)
        delta = point - self.drag_origin
        if self.drag_handle == (0, 0):
            box = self.start_box
            dx = max(-box.left(), min(1 - box.right(), delta.x()))
            dy = max(-box.top(), min(1 - box.bottom(), delta.y()))
            return box.translated(dx, dy)
        return self.resize_selection(delta)

    def draw_selection(self, point: QPointF) -> QRectF:
        start = QPointF(max(0, min(1, self.drag_origin.x())), max(0, min(1, self.drag_origin.y())))
        point = QPointF(max(0, min(1, point.x())), max(0, min(1, point.y())))
        if self.aspect is not None:
            delta = point - start
            width = min(abs(delta.x()), abs(delta.y()) * self.aspect)
            height = width / self.aspect
            point = start + QPointF(width if delta.x() >= 0 else -width,
                                    height if delta.y() >= 0 else -height)
        return QRectF(start, point).normalized()

    def resize_selection(self, delta: QPointF) -> QRectF:
        box = self.start_box
        area = self.image_rect()
        x, y = self.drag_handle
        anchor = self.handle_point(box, (-x, -y))
        min_width = min(box.width(), max(1 / self.source_size.width(), 6 / area.width()))
        min_height = min(box.height(), max(1 / self.source_size.height(), 6 / area.height()))
        max_width = (1 - anchor.x() if x > 0 else anchor.x()) if x else 2 * min(anchor.x(), 1 - anchor.x())
        max_height = (1 - anchor.y() if y > 0 else anchor.y()) if y else 2 * min(anchor.y(), 1 - anchor.y())
        width = box.width() + x * delta.x()
        height = box.height() + y * delta.y()

        if self.aspect is not None:
            if not x:
                width = height * self.aspect
            elif y:
                # Project corner motion onto the locked diagonal in canvas pixels.
                screen_aspect = self.aspect * area.width() / area.height()
                weight = screen_aspect ** 2
                width = (width * weight + height * self.aspect) / (weight + 1)
            width = min(max_width, max_height * self.aspect, max(width, min_width, min_height * self.aspect))
            height = width / self.aspect
        else:
            width = min(max_width, max(min_width, width)) if x else box.width()
            height = min(max_height, max(min_height, height)) if y else box.height()

        left = anchor.x() - width * (1 - x) / 2
        top = anchor.y() - height * (1 - y) / 2
        return QRectF(left, top, width, height)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.drag_origin is None:
            return
        if self.normalized(event.position()) != self.drag_origin:
            box = self.drag_selection(event.position())
            area = self.image_rect()
            if (self.drag_handle is not None or
                    (box.width() >= min(6 / area.width(), 0.1) and box.height() >= min(6 / area.height(), 0.1))):
                self.box = (max(0, box.left()), max(0, box.top()), min(1, box.right()), min(1, box.bottom()))
        self.drag_origin = None
        self.start_box = None
        self.drag_handle = None
        self.drag_box = None
        self.update_cursor(event.position())
        self.update()
        self.selection_changed.emit()

    def set_aspect(self, ratio: float | None, *, transpose: bool = False, fit: bool = True) -> None:
        if ratio is None:
            self.aspect = None
            return
        source_aspect = self.source_size.width() / self.source_size.height()
        self.aspect = ratio / source_aspect
        if not fit:
            return
        box = self.selection_rect()
        if transpose:
            width = min(box.height() / source_aspect, 1, self.aspect)
        else:
            width = min(box.width(), box.height() * self.aspect)
        height = width / self.aspect
        center = box.center()
        left = max(0, min(1 - width, center.x() - width / 2))
        top = max(0, min(1 - height, center.y() - height / 2))
        self.box = (left, top, left + width, top + height)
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

    def display_selection(self) -> QRectF:
        area = self.image_rect()
        box = self.selection_rect()
        return QRectF(
            area.left() + area.width() * box.left(), area.top() + area.height() * box.top(),
            area.width() * box.width(), area.height() * box.height(),
        )

    def paint_overlay(self, painter: QPainter) -> None:
        area = self.image_rect()
        selected = self.display_selection()
        shade = QPainterPath()
        shade.setFillRule(Qt.FillRule.OddEvenFill)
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
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(0, 0, 0, 200), 1))
        painter.setBrush(QColor("white"))
        for direction in self.HANDLES:
            grip = QRectF(0, 0, 9, 9)
            grip.moveCenter(self.handle_point(selected, direction))
            painter.drawRoundedRect(grip, 2, 2)


class CropDialog(QDialog):
    def __init__(self, image: QImage, box: tuple[float, float, float, float], parent=None,
                 *, source_size: QSize | None = None, crop_ratio: tuple[int, int] | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("裁剪图片"))
        unit = self.fontMetrics().height()
        available = self.screen().availableGeometry().size()
        self.resize(QSize(780, 600).boundedTo(available - QSize(unit * 2, unit * 4)))
        self.canvas = CropCanvas(image, box, source_size)
        self.canvas.setMinimumHeight(unit * 10)
        self.ratio = DropdownBox()
        self.ratio.setObjectName("cropRatio")
        self.ratio.setAccessibleName(tr("裁剪比例"))
        self.ratio.setSizeAdjustPolicy(DropdownBox.SizeAdjustPolicy.AdjustToContents)
        self.ratio.addItem(tr("自由"))
        portrait = crop_ratio is not None and crop_ratio[0] < crop_ratio[1]
        for width, height in CROP_RATIOS:
            if portrait:
                width, height = height, width
            self.ratio.addItem(f"{width}:{height}", (width, height))
        if crop_ratio is not None:
            self.ratio.setCurrentIndex(max(0, self.ratio.findData(crop_ratio)))
        self.orientation = QPushButton(tr("横／竖"))
        self.orientation.setAccessibleName(tr("裁剪比例方向"))
        self.orientation.setToolTip(tr("切换横向／竖向"))
        self.orientation.setCheckable(True)
        self.orientation.setChecked(portrait)
        self.update_aspect(fit=False)
        self.orientation.toggled.connect(self.change_orientation)
        self.ratio.currentIndexChanged.connect(lambda: self.update_aspect())
        self.dimensions = QLabel()
        self.dimensions.setObjectName("fileInfo")
        self.canvas.selection_changed.connect(self.update_dimensions)
        self.update_dimensions()
        buttons = QDialogButtonBox()
        apply = buttons.addButton(tr("应用裁剪"), QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setObjectName("primary")
        buttons.addButton(tr("取消"), QDialogButtonBox.ButtonRole.RejectRole)
        reset = QPushButton(tr("恢复完整画幅"))
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset.clicked.connect(self.reset_crop)
        layout = QVBoxLayout(self)
        options = QHBoxLayout()
        ratio_label = QLabel(tr("裁剪比例"))
        ratio_label.setBuddy(self.ratio)
        options.addWidget(ratio_label)
        options.addWidget(self.ratio)
        options.addWidget(self.orientation)
        options.addStretch()
        options.addWidget(self.dimensions)
        layout.addLayout(options)
        layout.addWidget(QLabel(tr("拖动手柄调整大小，拖动框内移动选区。")))
        layout.addWidget(self.canvas, 1)
        layout.addWidget(buttons)

    def update_aspect(self, *, transpose: bool = False, fit: bool = True) -> None:
        dimensions = self.locked_ratio()
        ratio = dimensions[0] / dimensions[1] if dimensions else None
        can_transpose = ratio is not None and ratio != 1
        portrait = self.orientation.isChecked()
        self.orientation.setEnabled(can_transpose)
        self.orientation.setText((tr("竖向") if portrait else tr("横向")) if can_transpose else tr("横／竖"))
        self.canvas.set_aspect(ratio, transpose=transpose and can_transpose, fit=fit)

    def locked_ratio(self) -> tuple[int, int] | None:
        dimensions = self.ratio.currentData()
        return tuple(dimensions) if dimensions is not None else None

    def change_orientation(self, portrait: bool) -> None:
        for index, (width, height) in enumerate(CROP_RATIOS, start=1):
            if portrait:
                width, height = height, width
            self.ratio.setItemData(index, (width, height))
            self.ratio.setItemText(index, f"{width}:{height}")
        self.update_aspect(transpose=True)

    def update_dimensions(self) -> None:
        size = self.canvas.selection_size()
        self.dimensions.setText(tr("{width} × {height} 像素", width=size.width(), height=size.height()))

    def reset_crop(self) -> None:
        self.ratio.setCurrentIndex(0)
        self.orientation.setChecked(False)
        self.canvas.reset()
