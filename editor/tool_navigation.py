from PySide6.QtCore import QItemSelectionModel, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QSizePolicy, QToolButton, QWidget,
)

from .i18n import tr
from .liquid_glass import GlassPane, LENS_GLASS, RAIL_GLASS
from .theme import DARK


COMPACT_NAVIGATION_WIDTH = 950
COLLAPSED_NAVIGATION_WIDTH = 52
NAVIGATION_ICON_INSET = COLLAPSED_NAVIGATION_WIDTH // 2


class SidebarToggle(QToolButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("sidebarToggle")
        self.setCheckable(True)
        self.setChecked(True)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.colors = DARK

    def update_hint(self):
        hint = tr("收起右侧栏" if self.isChecked() else "展开右侧栏")
        self.setToolTip(hint)
        self.setAccessibleName(hint)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        ink = QColor(self.colors["muted" if self.isChecked() else "text"])
        painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawRoundedRect(QRectF(-8.5, -6.5, 17, 13), 2.5, 2.5)
        if self.isChecked():
            fill = QPainterPath()
            fill.addRoundedRect(QRectF(-8.5, -6.5, 17, 13), 2.5, 2.5)
            painter.setClipRect(QRectF(2.5, -7, 7, 14))
            painter.fillPath(fill, ink)
        else:
            painter.drawLine(3, -6, 3, 6)


class PanelWidthGrip(QWidget):
    width_requested = Signal(int)
    drag_finished = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("panelWidthGrip")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFixedWidth(7)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.start_x = None
        self.start_width = 0

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_x = event.globalPosition().x()
            self.start_width = self.parentWidget().panel.width()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.start_x is not None:
            self.width_requested.emit(round(self.start_width + self.start_x - event.globalPosition().x()))
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.start_x is not None:
            self.start_x = None
            self.drag_finished.emit()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        colors = self.window().colors
        painter.setPen(QColor(colors["scroll_thumb" if self.underMouse() or self.start_x is not None else "border"]))
        painter.drawLine(self.width() // 2, 0, self.width() // 2, self.height())


class ToolPanelViewport(QWidget):
    MIN_PANEL_WIDTH = 260

    def __init__(self, panel, canvas, preferred):
        super().__init__()
        self.panel = panel
        self.canvas = canvas
        self.panel.setParent(self)
        self.grip = PanelWidthGrip(self)
        self.preferred = max(self.MIN_PANEL_WIDTH, min(preferred, self.maximumWidth() - self.grip.width()))
        self.transitioning = False
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.set_extent(self.preferred + self.grip.width())

    def sizeHint(self):
        return QSize(self.extent, 0)

    def open_extent(self):
        available = self.parentWidget().width() - self.canvas.minimumWidth()
        return min(self.preferred + self.grip.width(), max(self.MIN_PANEL_WIDTH + self.grip.width(), available))

    def set_extent(self, width):
        self.extent = width
        self.setMinimumWidth(min(width, self.MIN_PANEL_WIDTH + self.grip.width()))
        self.setMaximumWidth(width)
        self.updateGeometry()

    def sync_children(self):
        width = self.open_extent() if self.transitioning else self.width()
        if width > self.grip.width():
            self.panel.setFixedWidth(width - self.grip.width())
        self.panel.move(self.grip.width(), 0)
        self.panel.resize(self.panel.width(), self.height())
        self.grip.resize(self.grip.width(), self.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_children()


TOOL_ICON_LABELS = ("构图", "调色", "细节", "滤镜", "文字", "局部调色", "污点修复", "抠图换底", "助手", "工具")


def tool_icon(index: int, color: str, pixel_ratio: float) -> QIcon:
    size = 20
    pixmap = QPixmap(round(size * pixel_ratio), round(size * pixel_ratio))
    pixmap.setDevicePixelRatio(pixel_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    outlines = (
        (((6, 3), (6, 14), (17, 14)), ((3, 6), (14, 6), (14, 17))),
        (((3, 6), (9, 6)), ((13, 6), (17, 6)), ((3, 14), (6, 14)), ((10, 14), (17, 14))),
        (((3, 15), (8, 5), (11, 11), (13, 8), (17, 15), (3, 15)),),
        (((3, 4), (17, 4), (12, 10), (12, 15), (8, 17), (8, 10), (3, 4)),),
        (((4, 7), (4, 4), (16, 4), (16, 7)), ((10, 4), (10, 16)), ((7, 16), (13, 16))),
        (((12, 10), (17, 10)),),
        (((8, 13), (12, 9), (16, 13), (12, 17), (8, 17), (8, 13)), ((10, 11), (14, 15)),
         ((5, 3), (5, 7)), ((3, 5), (7, 5))),
        (((6, 3), (3, 3), (3, 6)), ((14, 3), (17, 3), (17, 6)),
         ((3, 14), (3, 17), (6, 17)), ((17, 14), (17, 17), (14, 17)),
         ((6, 14), (7, 11), (13, 11), (14, 14))),
        (((3, 4), (17, 4), (17, 13), (9, 13), (5, 17), (5, 13), (3, 13), (3, 4)),
         ((6, 8), (14, 8))),
        (((8, 3), (12, 3), (13, 5), (15, 5), (17, 8), (16, 10), (17, 12),
          (15, 15), (13, 15), (12, 17), (8, 17), (7, 15), (5, 15), (3, 12),
          (4, 10), (3, 8), (5, 5), (7, 5), (8, 3)),),
    )
    for line in outlines[index]:
        path = QPainterPath()
        path.moveTo(*line[0])
        for point in line[1:]:
            path.lineTo(*point)
        painter.drawPath(path)
    if index == 1:
        painter.drawEllipse(9, 4, 4, 4)
        painter.drawEllipse(6, 12, 4, 4)
    elif index == 5:
        painter.drawEllipse(3, 4, 14, 12)
        painter.drawEllipse(8, 8, 4, 4)
    elif index == 7:
        painter.drawEllipse(8, 5, 4, 4)
    elif index == 9:
        painter.drawEllipse(8, 8, 4, 4)
    painter.end()
    icon = QIcon(pixmap)
    icon.addPixmap(pixmap, QIcon.Mode.Selected)
    return icon


class ToolNavigationDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if self.parent().compact:
            size.setHeight(34)
        return size

    def icon_rect(self, row_rect):
        navigation = self.parent()
        viewport = navigation.viewport()
        size = navigation.iconSize()
        center_x = navigation.width() - viewport.x() - NAVIGATION_ICON_INSET
        return QRect(center_x - size.width() // 2, row_rect.y() + (row_rect.height() - size.height()) // 2,
                     size.width(), size.height())

    def paint(self, painter, option, index):
        navigation = self.parent()
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        icon, label = QIcon(item.icon), item.text
        item.icon, item.text = QIcon(), ""
        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        if selected and navigation.lens is not None and navigation.lens.paint(painter, navigation.lens_rect(item.rect)):
            if navigation.lens.has_foreground:
                return
        else:
            navigation.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, navigation)
        self.paint_foreground(painter, item, icon, label)

    def paint_foreground(self, painter, item, icon, label):
        navigation = self.parent()
        selected = bool(item.state & QStyle.StateFlag.State_Selected)
        enabled = bool(item.state & QStyle.StateFlag.State_Enabled)
        mode = QIcon.Mode.Disabled if not enabled else QIcon.Mode.Selected if selected else QIcon.Mode.Normal
        icon_rect = self.icon_rect(item.rect)
        icon.paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter, mode)

        opacity = navigation.label_opacity()
        text_rect = item.rect.adjusted(8, 0, 0, 0)
        text_rect.setRight(icon_rect.left() - 8)
        if opacity and text_rect.width() >= item.fontMetrics.horizontalAdvance(label):
            role = "disabled_text" if not enabled else "text_selected_label" if selected else "muted"
            painter.save()
            painter.setClipRect(text_rect)
            painter.setOpacity(opacity)
            painter.setPen(QColor(navigation.colors[role]))
            painter.setFont(item.font)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
            painter.restore()


class ToolNavigation(QListWidget):
    tool_requested = Signal(int)
    width_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("toolNavigation")
        self.setAccessibleName("编辑工具")
        self.setIconSize(QSize(20, 20))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(2)
        self.colors = DARK
        self.assistant_name = ""
        self.assistant_icon = QIcon()
        self.compact = False
        self.expansion = 1.0
        self.expanded_width = COLLAPSED_NAVIGATION_WIDTH
        self.active_row = -1
        self.panel_open = False
        self.glass = self.lens = None
        self.setItemDelegate(ToolNavigationDelegate(self))
        self.itemClicked.connect(lambda item: self.tool_requested.emit(self.row(item)))
        self.itemSelectionChanged.connect(self.invalidate_lens)

    def bind_glass(self, workspace):
        viewport = self.viewport()
        self.glass = GlassPane(viewport, lambda: workspace, RAIL_GLASS, bounds=self.glass_rect)
        self.lens = GlassPane(viewport, lambda: workspace, LENS_GLASS, bounds=self.lens_rect,
                              foreground=self.lens_foreground)
        self.verticalScrollBar().valueChanged.connect(self.invalidate_glass)

    def set_glass_enabled(self, enabled):
        if self.property("liquidGlass") == enabled:
            return
        self.setProperty("liquidGlass", enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        self.viewport().setAutoFillBackground(not enabled)
        self.viewport().update()

    def glass_rect(self):
        rect = self.viewport().rect().adjusted(0, 0, -2, 0)
        if self.count():
            rect.setBottom(min(rect.bottom(), self.visualItemRect(self.item(self.count() - 1)).bottom() + 4))
        return rect

    def lens_rect(self, row=None):
        if row is None:
            selected = self.selectedItems()
            if not selected:
                return QRect()
            row = self.visualItemRect(selected[0])
        viewport = self.viewport().rect()
        return row.adjusted(1, 1, min(0, viewport.right() - row.right()) - 3, -1)

    def lens_foreground(self, ratio):
        selected = self.selectedItems()
        if not selected:
            return None
        index = self.indexFromItem(selected[0])
        delegate = self.itemDelegate()
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        delegate.initStyleOption(option, index)
        option.rect = self.visualRect(index)
        option.state |= QStyle.StateFlag.State_Selected
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            option.state &= ~QStyle.StateFlag.State_Enabled
        bounds = self.lens_rect(option.rect)
        image = QImage(bounds.size() * ratio, QImage.Format.Format_RGBA8888)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.scale(image.width() / bounds.width(), image.height() / bounds.height())
        painter.translate(-bounds.topLeft())
        delegate.paint_foreground(painter, option, option.icon, option.text)
        painter.end()
        return image

    def invalidate_glass(self):
        if self.glass is not None:
            self.glass.invalidate()
            self.lens.invalidate()

    def invalidate_lens(self):
        if self.lens is not None:
            self.lens.clear()
            self.lens.invalidate()

    def paintEvent(self, event):
        if self.glass is not None and self.property("liquidGlass"):
            painter = QPainter(self.viewport())
            self.glass.paint(painter)
            painter.end()
        super().paintEvent(event)

    def add_tool(self, label, *, index=None):
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, label)
        self.insertItem(self.count() if index is None else index, item)

    def set_editing_available(self, available):
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.ItemDataRole.UserRole) in ("助手", "工具"):
                continue
            flags = item.flags()
            enabled = Qt.ItemFlag.ItemIsEnabled
            item.setFlags(flags | enabled if available else flags & ~enabled)

    def set_assistant_identity(self, name, icon):
        self.assistant_name = name
        self.assistant_icon = icon
        self.refresh(self.colors)

    def refresh(self, colors):
        self.colors = colors
        self.setAccessibleName(tr("编辑工具"))
        for row in range(self.count()):
            item = self.item(row)
            label = item.data(Qt.ItemDataRole.UserRole)
            if label == "助手" and self.assistant_name:
                item.setText(self.fontMetrics().elidedText(self.assistant_name, Qt.TextElideMode.ElideRight, 92))
                item.setData(Qt.ItemDataRole.AccessibleTextRole, self.assistant_name)
            else:
                item.setText(tr(label))
        self.update_items()
        self.update_width()

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        self.setProperty("compact", compact)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update_width()
        self.doItemsLayout()
        if self.currentItem() is not None:
            self.scrollToItem(self.currentItem())

    def update_width(self):
        margins = self.contentsMargins()
        self.expanded_width = max(COLLAPSED_NAVIGATION_WIDTH, self.sizeHintForColumn(0) + margins.left()
                                  + margins.right() + 2 * self.spacing())
        self.set_expansion(self.expansion)

    def set_expansion(self, expansion):
        self.expansion = expansion
        width = COLLAPSED_NAVIGATION_WIDTH
        if not self.compact:
            width += round((self.expanded_width - width) * expansion)
        if self.width() != width:
            self.setFixedWidth(width)
            self.width_changed.emit()
        self.invalidate_glass()
        self.viewport().update()

    def label_opacity(self):
        return 0.0 if self.compact else max(0.0, (self.expansion - 0.35) / 0.65) ** 2

    def set_active_tool(self, index, panel_open, *, keep_selected=False):
        self.panel_open = panel_open
        selected = panel_open or keep_selected
        self.active_row = index if selected else -1
        selection = QItemSelectionModel.SelectionFlag.ClearAndSelect if selected else QItemSelectionModel.SelectionFlag.Clear
        self.setCurrentRow(index, selection)
        self.update_items()

    def update_items(self):
        for row in range(self.count()):
            item = self.item(row)
            active = row == self.active_row
            color = self.colors["text_selected_label" if active else "muted"]
            assistant = item.data(Qt.ItemDataRole.UserRole) == "助手" and not self.assistant_icon.isNull()
            icon_index = TOOL_ICON_LABELS.index(item.data(Qt.ItemDataRole.UserRole))
            item.setIcon(self.assistant_icon if assistant else tool_icon(icon_index, color, self.devicePixelRatioF()))
            item.setToolTip(tr("收起「{name}」面板" if active and self.panel_open else "展开「{name}」面板", name=self.assistant_name if assistant else item.text()))
        self.invalidate_glass()

    def keyPressEvent(self, event):
        row = self.currentRow()
        if row >= 0 and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.tool_requested.emit(row)
            event.accept()
            return
        super().keyPressEvent(event)
        if self.currentRow() != row:
            self.tool_requested.emit(self.currentRow())
