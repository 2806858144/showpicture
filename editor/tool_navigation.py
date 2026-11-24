from PySide6.QtCore import QItemSelectionModel, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyledItemDelegate, QStyleOptionViewItem

from .i18n import tr
from .theme import DARK


COMPACT_NAVIGATION_WIDTH = 950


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
    elif index == 8:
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

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self.parent().compact:
            option.text = ""
            option.features &= ~QStyleOptionViewItem.ViewItemFeature.HasDisplay
            option.decorationAlignment = Qt.AlignmentFlag.AlignCenter
            option.decorationPosition = QStyleOptionViewItem.Position.Top


class ToolNavigation(QListWidget):
    tool_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("toolNavigation")
        self.setAccessibleName("编辑工具")
        self.setIconSize(QSize(20, 20))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSpacing(2)
        self.colors = DARK
        self.compact = False
        self.active_row = -1
        self.setItemDelegate(ToolNavigationDelegate(self))
        self.itemClicked.connect(lambda item: self.tool_requested.emit(self.row(item)))

    def add_tool(self, label):
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, label)
        self.addItem(item)

    def set_editing_available(self, available):
        for row in range(self.count() - 1):
            item = self.item(row)
            flags = item.flags()
            enabled = Qt.ItemFlag.ItemIsEnabled
            item.setFlags(flags | enabled if available else flags & ~enabled)

    def refresh(self, colors):
        self.colors = colors
        self.setAccessibleName(tr("编辑工具"))
        for row in range(self.count()):
            item = self.item(row)
            item.setText(tr(item.data(Qt.ItemDataRole.UserRole)))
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
        if self.count():
            margins = self.contentsMargins()
            self.setFixedWidth(self.sizeHintForColumn(0) + margins.left() + margins.right() + 2 * self.spacing())

    def set_active_tool(self, index, panel_open):
        self.active_row = index if panel_open else -1
        selection = QItemSelectionModel.SelectionFlag.ClearAndSelect if panel_open else QItemSelectionModel.SelectionFlag.Clear
        self.setCurrentRow(index, selection)
        self.update_items()

    def update_items(self):
        for row in range(self.count()):
            item = self.item(row)
            active = row == self.active_row
            color = self.colors["text_selected_label" if active else "muted"]
            item.setIcon(tool_icon(row, color, self.devicePixelRatioF()))
            item.setToolTip(tr("收起「{name}」面板" if active else "展开「{name}」面板", name=item.text()))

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
