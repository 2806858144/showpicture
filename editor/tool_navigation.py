from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget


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
    painter.end()
    return QIcon(pixmap)


class ToolNavigation(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("toolNavigation")
        self.setAccessibleName("编辑工具")
        self.setIconSize(QSize(20, 20))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSpacing(2)

    def refresh(self, colors):
        if self.count():
            longest = max(self.fontMetrics().horizontalAdvance(self.item(row).text()) for row in range(self.count()))
            self.setFixedWidth(longest + self.iconSize().width() + 38)
        for row in range(self.count()):
            color = colors["accent_label"] if row == self.currentRow() else colors["muted"]
            self.item(row).setIcon(tool_icon(row, color, self.devicePixelRatioF()))
