from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QToolButton, QWidget

from detail.repair_brush import RepairBrush
from overlay.annotations import TEXT_MAX_SIZE, annotation_coordinates, annotation_layout, paint_annotation
from tone.local_canvas import LocalMaskOverlay

from .i18n import tr
from .widgets import ImageCanvas


def text_action_icon(copy: bool, ratio: float, foreground: str) -> QIcon:
    pixmap = QPixmap(round(18 * ratio), round(18 * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(foreground), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if copy:
        painter.drawRoundedRect(QRectF(3, 5, 9, 10), 1.4, 1.4)
        painter.drawLine(6, 2, 14, 2)
        painter.drawLine(15, 3, 15, 12)
    else:
        painter.drawLine(3, 5, 15, 5)
        painter.drawLine(7, 2, 11, 2)
        painter.drawRoundedRect(QRectF(5, 5, 8, 10), 1.4, 1.4)
    painter.end()
    return QIcon(pixmap)


class PreviewCanvas(ImageCanvas):
    MIN_ZOOM = 0.02
    MAX_ZOOM = 16.0
    ZOOM_STEP = 1.25
    ADJUSTMENT_KEYS = {
        Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
        Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
    }
    ANNOTATION_HELP = "拖动文字移动，拖动角点调整字号。方向键微调，按住 Shift 加大步长，Delete 删除。滚轮缩放。"

    resolution_changed = Signal()
    zoom_changed = Signal()
    sampled = Signal(float, float)
    annotation_drag_started = Signal()
    annotation_moved = Signal(int, float, float)
    annotation_nudged = Signal(int, float, float)
    annotation_drag_finished = Signal()
    annotation_edit_requested = Signal(int)
    annotation_resized = Signal(int, int, float, float)
    annotation_selected = Signal(int)
    text_copy_requested = Signal()
    text_delete_requested = Signal()
    inline_changed = Signal(str)
    inline_started = Signal()
    inline_finished = Signal()
    mask_drag_started = Signal()
    mask_moved = Signal(object)
    mask_drag_finished = Signal()
    repair_completed = Signal(object)

    def __init__(self, placeholder):
        super().__init__(placeholder)
        self.source_size = QSize()
        self.zoom = None
        self.offset = QPointF()
        self.drag = None
        self.split_mode = False
        self.split_before = None
        self.split_position = 0.5
        self.split_dragging = False
        self.picking = False
        self.grid = False
        self.annotations = ()
        self.show_annotations = True
        self.local_mask = LocalMaskOverlay()
        self.repair = RepairBrush()
        self.annotation_drag = None
        self.annotation_resize = None
        self.selected_annotation = None
        self.inline_index = None
        self.inline_original = ""
        self.inline_editor = QPlainTextEdit(self)
        self.inline_editor.setObjectName("canvasTextInput")
        self.inline_editor.setAccessibleName("画布文字输入")
        self.inline_editor.setPlaceholderText("输入文字")
        self.inline_editor.setTabChangesFocus(True)
        self.inline_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.inline_editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inline_editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inline_editor.document().setDocumentMargin(0)
        self.inline_editor.installEventFilter(self)
        self.inline_editor.textChanged.connect(self.emit_inline_text)
        self.inline_editor.hide()
        self.text_actions = QWidget(self)
        self.text_actions.setObjectName("canvasTextActions")
        actions = QHBoxLayout(self.text_actions)
        actions.setContentsMargins(3, 3, 3, 3)
        actions.setSpacing(2)
        self.text_action_buttons = {}
        for label, copy, signal in (
            ("复制文字", True, self.text_copy_requested), ("删除文字", False, self.text_delete_requested),
        ):
            button = QToolButton()
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setIcon(text_action_icon(copy, self.devicePixelRatioF(), self.colors["text"]))
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(26, 26)
            button.clicked.connect(signal.emit)
            actions.addWidget(button)
            self.text_action_buttons[copy] = button
        self.text_actions.adjustSize()
        self.text_actions.hide()
        self.setMouseTracking(True)
        self.setToolTip(self.ANNOTATION_HELP)

    def set_theme_colors(self, colors):
        self.colors = colors
        for copy, button in self.text_action_buttons.items():
            button.setIcon(text_action_icon(copy, button.devicePixelRatioF(), colors["text"]))
        self.update()

    def set_annotations(self, *annotations):
        self.annotations = annotations
        index = self.selected_annotation
        if index is not None and (index >= len(annotations) or not annotations[index].visible):
            self.select_annotation(None)
        self.sync_inline()
        self.update()

    def set_local_mask(self, mask, coverage):
        if mask is None:
            self.end_mask_drag()
        self.local_mask.mask = mask
        self.local_mask.coverage = coverage
        self.update()

    def local_mask_active(self):
        return self.show_annotations and not self.split_mode and self.local_mask.mask is not None

    def set_repair_frame(self, active, source_size, mapping):
        if mapping is None:
            self.cancel_repair()
        self.repair.set_frame(active, source_size, mapping)
        self.update()

    def set_repair_diameter(self, value):
        self.repair.diameter = value
        self.update()

    def set_repair_algorithm(self, algorithm):
        self.repair.algorithm = algorithm

    def repair_point(self, position):
        return self.repair.point_at(position, self.image_rect(), self.image.size())

    def cancel_repair(self):
        if self.repair.points or self.repair.hover is not None:
            self.repair.cancel()
            self.unsetCursor()
            self.update()

    def set_split_preview(self, active, before):
        changed = active != self.split_mode
        self.split_mode = active
        self.split_before = before
        if changed:
            self.retranslate()
        if before is None:
            self.end_split_drag()

    def retranslate(self):
        self.setToolTip(tr("拖动分割线对比。滚轮缩放，拖动图片平移。" if self.split_mode else self.ANNOTATION_HELP))

    def split_x(self, visible):
        return visible.left() + visible.width() * self.split_position

    def split_at(self, position, area):
        visible = area.intersected(QRectF(self.rect()))
        return (self.split_before is not None and visible.contains(position)
                and abs(position.x() - self.split_x(visible)) <= 10)

    def end_split_drag(self):
        if self.split_dragging:
            self.split_dragging = False
            self.unsetCursor()

    def select_annotation(self, index):
        if index != self.selected_annotation:
            self.selected_annotation = index
            self.sync_text_actions()
            self.update()

    def display_annotation(self, index):
        settings = self.annotations[index]
        if not settings.content.strip():
            return replace(settings, content=tr("输入文字"), opacity=min(settings.opacity, 60))
        return settings

    def begin_inline(self, index):
        self.finish_inline()
        self.select_annotation(index)
        self.inline_original = self.annotations[index].content
        self.inline_editor.setPlainText(self.inline_original)
        self.inline_index = index
        self.sync_inline()
        self.inline_started.emit()
        self.inline_editor.show()
        self.inline_editor.setFocus()
        cursor = self.inline_editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.inline_editor.setTextCursor(cursor)
        self.update()

    def emit_inline_text(self):
        if self.inline_index is not None:
            text = self.inline_editor.toPlainText()
            if len(text) > 120:
                self.inline_editor.setPlainText(text[:120])
                cursor = self.inline_editor.textCursor()
                cursor.movePosition(cursor.MoveOperation.End)
                self.inline_editor.setTextCursor(cursor)
            else:
                self.inline_changed.emit(text)

    def sync_inline(self):
        self.sync_text_actions()
        if self.inline_index is None or self.inline_index >= len(self.annotations):
            return
        area = self.image_rect()
        if area.isEmpty() or self.source_size.isEmpty():
            return
        settings = self.display_annotation(self.inline_index)
        font, lines, box, *_ = annotation_layout(settings, self.source_size.width(), self.source_size.height())
        frame = self.selection_frame(box, area)
        if frame.isEmpty():
            return
        visible = area.intersected(QRectF(self.rect())).adjusted(2, 2, -2, -2)
        if visible.isEmpty():
            return
        sx = area.width() / self.source_size.width()
        sy = area.height() / self.source_size.height()
        font.setPixelSize(max(1, round(font.pixelSize() * sy)))
        editor = self.inline_editor
        color = QColor(settings.color).name()
        stylesheet = f"QPlainTextEdit {{ color: {color}; }}"
        if editor.styleSheet() != stylesheet:
            editor.setStyleSheet(stylesheet)
        document = editor.document()
        if document.defaultFont() != font:
            document.setDefaultFont(font)
        alignment, anchor = {
            "left": (Qt.AlignmentFlag.AlignLeft, 0),
            "center": (Qt.AlignmentFlag.AlignHCenter, 0.5),
            "right": (Qt.AlignmentFlag.AlignRight, 1),
        }[settings.style.alignment]
        option = document.defaultTextOption()
        if option.alignment() != alignment:
            option.setAlignment(alignment)
            document.setDefaultTextOption(option)
        metrics = QFontMetricsF(font)
        text_width = max(metrics.horizontalAdvance(line) for _, line in lines)
        width = min(visible.width(), max(16, text_width + 8))
        x0 = area.left() + min(point.x() for point, _ in lines) * sx
        # Keep the text in place when adding room for typing and the caret.
        x0 -= max(0, width - text_width) * anchor
        y0 = area.top() + lines[0][0].y() * sy - metrics.ascent()
        height = min(visible.height(), max(frame.height(), metrics.height() + 3))
        x = max(visible.left(), min(visible.right() - width, x0))
        y = max(visible.top(), min(visible.bottom() - height, y0))
        editor.setGeometry(QRectF(x, y, width, height).toAlignedRect())

    def sync_text_actions(self):
        index = self.selected_annotation
        if (self.show_annotations and not self.split_mode and not self.picking and index is not None
                and index < len(self.annotations) and not self.source_size.isEmpty()):
            area = self.image_rect()
            settings = self.display_annotation(index)
            box = annotation_layout(settings, self.source_size.width(), self.source_size.height())[2]
            frame = self.selection_frame(box, area).intersected(QRectF(self.rect()))
            if not frame.isEmpty():
                width, height = self.text_actions.width(), self.text_actions.height()
                x = max(0, min(self.width() - width, round(frame.center().x() - width / 2)))
                y = round(frame.top()) - height - 7
                if y < 0:
                    y = min(self.height() - height, round(frame.bottom()) + 7)
                self.text_actions.move(x, max(0, y))
                self.text_actions.show()
                self.text_actions.raise_()
                return
        self.text_actions.hide()

    def finish_inline(self, *, cancel=False):
        if self.inline_index is None:
            return
        self.inline_index = None
        if cancel:
            self.inline_changed.emit(self.inline_original)
        self.inline_editor.hide()
        self.inline_finished.emit()
        self.update()

    def eventFilter(self, watched, event):
        if watched is self.inline_editor and self.inline_index is not None:
            if event.type() == QEvent.Type.FocusOut:
                if event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
                    self.finish_inline()
            elif event.type() == QEvent.Type.KeyPress:
                if event.key() == Qt.Key.Key_Escape:
                    self.finish_inline(cancel=True)
                    return True
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self.finish_inline()
                    return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_inline()
        self.zoom_changed.emit()

    def annotation_layouts(self):
        if self.show_annotations and not self.source_size.isEmpty():
            for index in range(len(self.annotations)):
                settings = self.display_annotation(index)
                if settings.visible:
                    yield index, settings, annotation_layout(
                        settings, self.source_size.width(), self.source_size.height()
                    )

    def image_point(self, position, area):
        point = position - area.topLeft()
        return QPointF(point.x() * self.source_size.width() / area.width(),
                       point.y() * self.source_size.height() / area.height())

    def annotation_at(self, position, area):
        if not area.contains(position) or area.isEmpty():
            return None
        point = self.image_point(position, area)
        pad_x = 4 * self.source_size.width() / area.width()
        pad_y = 4 * self.source_size.height() / area.height()
        for index, _, layout in reversed(list(self.annotation_layouts())):
            box = layout[2]
            if box.adjusted(-pad_x, -pad_y, pad_x, pad_y).contains(point):
                return index, point - box.topLeft()
        return None

    def selection_frame(self, box, area):
        sx = area.width() / self.source_size.width()
        sy = area.height() / self.source_size.height()
        frame = QRectF(area.x() + box.x() * sx, area.y() + box.y() * sy,
                       box.width() * sx, box.height() * sy)
        return frame.adjusted(-4, -4, 4, 4).intersected(area.adjusted(1, 1, -1, -1))

    def corner_at(self, position, area):
        for index, settings, layout in self.annotation_layouts():
            if index != self.selected_annotation:
                continue
            box = layout[2]
            frame = self.selection_frame(box, area)
            if frame.isEmpty():
                return None
            for corner, point in enumerate((frame.topLeft(), frame.topRight(), frame.bottomLeft(), frame.bottomRight())):
                if (point - position).manhattanLength() <= 9:
                    return index, settings.size, box, corner
        return None

    @staticmethod
    def resize_cursor(corner):
        return Qt.CursorShape.SizeFDiagCursor if corner in (0, 3) else Qt.CursorShape.SizeBDiagCursor

    def resize_annotation(self, position):
        index, start_size, box, corner, press = self.annotation_resize
        area = self.image_rect()
        if area.isEmpty():
            return
        pin_right, pin_bottom = not (corner & 1), not (corner & 2)
        diagonal = QPointF(-box.width() if pin_right else box.width(),
                           -box.height() if pin_bottom else box.height())
        delta = self.image_point(position, area) - press
        distance = QPointF.dotProduct(diagonal, diagonal)
        if not distance:
            return
        fraction = 1 + QPointF.dotProduct(delta, diagonal) / distance
        size = max(1, min(TEXT_MAX_SIZE, round(start_size * fraction)))
        settings = self.display_annotation(index)
        if size == settings.size:
            return
        resized, space = annotation_layout(
            replace(settings, size=size), self.source_size.width(), self.source_size.height()
        )[2:4]
        x = box.right() - resized.width() if pin_right else box.left()
        y = box.bottom() - resized.height() if pin_bottom else box.top()
        self.annotation_resized.emit(index, size, *annotation_coordinates(space, QPointF(x, y)))

    def image_rect(self):
        if self.zoom is None or self.source_size.isEmpty():
            return super().image_rect()
        scale = self.zoom / self.devicePixelRatioF()
        width, height = self.source_size.width() * scale, self.source_size.height() * scale
        bounds = QRectF(self.rect())
        limit_x = max(0, (width - bounds.width()) / 2)
        limit_y = max(0, (height - bounds.height()) / 2)
        offset = QPointF(max(-limit_x, min(limit_x, self.offset.x())),
                         max(-limit_y, min(limit_y, self.offset.y())))
        area = QRectF(0, 0, width, height)
        area.moveCenter(bounds.center() + offset)
        return area

    def set_zoom(self, value, anchor=None):
        if self.image.isNull():
            return
        old = self.image_rect()
        full = self.zoom is not None
        center = QRectF(self.rect()).center()
        if anchor is None:
            anchor = center
        self.zoom = value
        self.offset = QPointF()
        if value is not None and old.width() > 0:
            ratio = self.image_rect().width() / old.width()
            self.offset = anchor - center - (anchor - old.center()) * ratio
        self.update()
        self.sync_inline()
        if full != (value is not None):
            self.resolution_changed.emit()
        self.zoom_changed.emit()

    def zoom_factor(self):
        if self.image.isNull() or self.source_size.isEmpty():
            return None
        if self.zoom is not None:
            return self.zoom
        return self.image_rect().width() * self.devicePixelRatioF() / self.source_size.width()

    def step_zoom(self, step, anchor=None):
        current = self.zoom_factor()
        if current is not None:
            value = current * self.ZOOM_STEP ** step
            self.set_zoom(max(self.MIN_ZOOM, min(self.MAX_ZOOM, value)), anchor)

    def wheelEvent(self, event):
        if self.repair.points:
            return
        if self.image.isNull() or self.source_size.isEmpty():
            return
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        step = max(-4, min(4, delta / 120))
        self.step_zoom(step, event.position())
        event.accept()

    def mousePressEvent(self, event):
        area = self.image_rect()
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.finish_inline()
        if not area.contains(event.position()):
            self.select_annotation(None)
            return
        if self.split_mode:
            if self.split_at(event.position(), area):
                self.split_dragging = True
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif self.zoom is not None:
                self.drag = event.position()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if self.repair.active:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if self.zoom is not None:
                    self.repair.hover = None
                    self.drag = event.position()
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self.update()
            else:
                point = self.repair_point(event.position())
                if point is not None:
                    self.repair.points = [point]
                    self.repair.hover = point
                    self.setCursor(Qt.CursorShape.CrossCursor)
                    self.update()
            return
        if self.picking:
            p = event.position() - area.topLeft()
            self.sampled.emit(p.x() / area.width(), p.y() / area.height())
            return
        mask_active = self.local_mask_active()
        if mask_active and self.local_mask.start_drag(event.position(), area):
            self.mask_drag_started.emit()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        corner = None if mask_active else self.corner_at(event.position(), area)
        if corner is not None:
            self.annotation_resize = (*corner, self.image_point(event.position(), area))
            self.annotation_drag_started.emit()
            self.setCursor(self.resize_cursor(corner[-1]))
            return
        self.annotation_drag = None if mask_active else self.annotation_at(event.position(), area)
        if self.annotation_drag is not None:
            self.select_annotation(self.annotation_drag[0])
            self.annotation_selected.emit(self.annotation_drag[0])
            self.annotation_drag_started.emit()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.zoom is not None:
            self.select_annotation(None)
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.select_annotation(None)

    def mouseDoubleClickEvent(self, event):
        area = self.image_rect()
        if event.button() == Qt.MouseButton.LeftButton and not self.picking and area.contains(event.position()):
            if self.repair.active:
                self.mousePressEvent(event)
                return
            if self.split_mode:
                if not self.split_at(event.position(), area):
                    self.set_zoom(1.0 if self.zoom is None else None, event.position())
                return
            if self.local_mask_active():
                if self.local_mask.handle_at(event.position(), area) is None:
                    self.set_zoom(1.0 if self.zoom is None else None, event.position())
                return
            if self.corner_at(event.position(), area) is not None:
                return
            hit = self.annotation_at(event.position(), area)
            if hit is not None:
                self.annotation_edit_requested.emit(hit[0])
            else:
                self.set_zoom(1.0 if self.zoom is None else None, event.position())

    def mouseMoveEvent(self, event):
        if self.split_dragging:
            visible = self.image_rect().intersected(QRectF(self.rect()))
            if not visible.isEmpty():
                relative_x = (event.position().x() - visible.left()) / visible.width()
                self.split_position = max(0.02, min(0.98, relative_x))
                self.update()
        elif self.repair.points:
            self.repair.trace(self.repair_point(event.position()))
            self.update()
        elif self.local_mask.drag is not None:
            area = self.image_rect()
            if not area.isEmpty():
                self.mask_moved.emit(self.local_mask.move_drag(event.position(), area))
        elif self.annotation_resize is not None:
            self.resize_annotation(event.position())
        elif self.annotation_drag is not None:
            index, grab_offset = self.annotation_drag
            area = self.image_rect()
            if area.isEmpty():
                return
            point = self.image_point(event.position(), area) - grab_offset
            settings = self.display_annotation(index)
            space = annotation_layout(settings, self.source_size.width(), self.source_size.height())[3]
            self.annotation_moved.emit(index, *annotation_coordinates(space, point))
        elif self.drag is not None:
            self.offset = self.image_rect().center() - QRectF(self.rect()).center() + event.position() - self.drag
            self.drag = event.position()
            self.sync_inline()
            self.update()
        elif self.repair.active:
            point = self.repair_point(event.position())
            self.repair.hover = point
            if point is None:
                self.unsetCursor()
            else:
                self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
        elif not self.picking:
            area = self.image_rect()
            if self.split_mode:
                if self.split_at(event.position(), area):
                    self.setCursor(Qt.CursorShape.SizeHorCursor)
                else:
                    self.unsetCursor()
                return
            if self.local_mask_active():
                if self.local_mask.handle_at(event.position(), area) is not None:
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
                else:
                    self.unsetCursor()
                return
            corner = self.corner_at(event.position(), area)
            if corner is not None:
                self.setCursor(self.resize_cursor(corner[-1]))
            elif self.annotation_at(event.position(), area) is not None:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.repair.points:
                self.repair.trace(self.repair_point(event.position()), final=True)
                self.repair_completed.emit(self.repair.finish())
                self.update()
            self.end_split_drag()
            self.end_annotation_drag()
            self.end_mask_drag()
        if self.drag is not None:
            self.drag = None
            self.unsetCursor()

    def event(self, event):
        if event.type() == QEvent.Type.UngrabMouse:
            if self.repair.points:
                self.cancel_repair()
            self.end_split_drag()
            self.end_annotation_drag()
            self.end_mask_drag()
        handled = super().event(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self.zoom_changed.emit()
        return handled

    def leaveEvent(self, event):
        if self.repair.hover is not None:
            self.repair.hover = None
            self.unsetCursor()
            self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape and self.repair.points:
            self.cancel_repair()
            event.accept()
            return
        index = self.selected_annotation
        if (index is not None and self.inline_index is None and self.show_annotations and not self.split_mode
                and not self.picking and not self.repair.active and not self.local_mask_active()
                and self.annotation_drag is None and self.annotation_resize is None and not self.source_size.isEmpty()):
            modifiers = event.modifiers()
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and modifiers == Qt.KeyboardModifier.NoModifier:
                if not event.isAutoRepeat():
                    self.text_delete_requested.emit()
                event.accept()
                return
            direction = self.ADJUSTMENT_KEYS.get(key)
            if direction is not None and modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
                self.nudge_annotation(index, direction, 10 if modifiers == Qt.KeyboardModifier.ShiftModifier else 1)
                event.accept()
                return
        super().keyPressEvent(event)

    def nudge_annotation(self, index, direction, step):
        _, _, box, space, *_ = annotation_layout(
            self.display_annotation(index), self.source_size.width(), self.source_size.height(),
        )
        offset = QPointF(direction[0] * step, direction[1] * step)
        position = annotation_coordinates(space, box.topLeft() + offset)
        if position != annotation_coordinates(space, box.topLeft()):
            self.annotation_nudged.emit(index, *position)

    def end_annotation_drag(self):
        if self.annotation_drag is not None or self.annotation_resize is not None:
            self.annotation_drag = None
            self.annotation_resize = None
            self.unsetCursor()
            self.annotation_drag_finished.emit()

    def end_mask_drag(self):
        if self.local_mask.drag is not None:
            self.local_mask.drag = None
            self.unsetCursor()
            self.mask_drag_finished.emit()

    def paint_overlay(self, painter):
        area = self.image_rect()
        if self.split_before is not None:
            self.paint_split(painter, area)
            return
        if self.local_mask_active():
            self.local_mask.paint(painter, area, self.source_size, self.colors)
        if self.grid:
            for color, width in ((QColor(0, 0, 0, 100), 2), (QColor(255, 255, 255, 180), 1)):
                painter.setPen(QPen(color, width))
                for fraction in (1/3, 2/3):
                    x = area.left() + area.width() * fraction
                    y = area.top() + area.height() * fraction
                    painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                    painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        self.paint_annotations(painter, area)
        if self.repair.active:
            self.repair.paint(painter, area, self.image.size(), self.colors)

    def paint_split(self, painter, area):
        visible = area.intersected(QRectF(self.rect()))
        if visible.isEmpty():
            return
        x = self.split_x(visible)
        left = QRectF(visible.left(), visible.top(), x - visible.left(), visible.height())
        right = QRectF(x, visible.top(), visible.right() - x, visible.height())
        # Both images use the same destination rectangle. Clipping only changes visibility.
        painter.save()
        painter.setClipRect(left)
        self.paint_image(painter, self.split_before, area)
        painter.restore()
        painter.save()
        painter.setClipRect(right)
        self.paint_annotations(painter, area)
        painter.restore()

        painter.save()
        painter.setClipRect(visible)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        white = QColor("#ffffff")
        dark = QColor(20, 24, 28, 210)
        for color, width in ((dark, 3), (white, 1)):
            painter.setPen(QPen(color, width))
            painter.drawLine(QPointF(x, visible.top()), QPointF(x, visible.bottom()))
        center = QPointF(x, visible.center().y())
        painter.setBrush(dark)
        painter.drawEllipse(center, 13, 13)
        for direction in (-1, 1):
            tip = center + QPointF(direction * 7, 0)
            for vertical in (-4, 4):
                painter.drawLine(tip, center + QPointF(direction * 3, vertical))

        metrics = painter.fontMetrics()
        for label, side, align_right in ((tr("修前"), left, False), (tr("修后"), right, True)):
            width, height = metrics.horizontalAdvance(label) + 16, metrics.height() + 8
            if side.width() >= width + 20 and side.height() >= height + 20:
                label_x = side.right() - width - 10 if align_right else side.left() + 10
                badge = QRectF(label_x, side.top() + 10, width, height)
                painter.fillRect(badge, dark)
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter.value, label)
        painter.restore()

    def paint_annotations(self, painter, area):
        if not self.source_size.isEmpty() and self.show_annotations:
            painter.save()
            painter.setClipRect(area, Qt.ClipOperation.IntersectClip)
            painter.translate(area.topLeft())
            painter.scale(area.width() / self.source_size.width(), area.height() / self.source_size.height())
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            selection = None
            for index, settings, layout in self.annotation_layouts():
                paint_annotation(painter, settings, layout, show_text=index != self.inline_index)
                if index == self.selected_annotation and not self.split_mode:
                    selection = layout[2]
            painter.restore()

            if selection is not None:
                frame = self.selection_frame(selection, area)
                if not frame.isEmpty():
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QPen(QColor(self.colors["accent"]), 1.5))
                    painter.drawRect(frame)
                    painter.setBrush(QColor(self.colors["canvas"]))
                    for corner in (frame.topLeft(), frame.topRight(), frame.bottomLeft(), frame.bottomRight()):
                        painter.drawEllipse(corner, 4, 4)
                    painter.restore()
