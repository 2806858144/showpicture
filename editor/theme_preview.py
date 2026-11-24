from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .i18n import tr
from .theme import STYLESHEET
from .tool_navigation import tool_icon
from .widgets import CompareButton, ImageCanvas, OpenImageButton, SliderRow, panel_heading


def sample_image():
    image = QImage(338, 210, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    sky = QLinearGradient(0, 0, 0, 160)
    sky.setColorAt(0, QColor("#5d80a3"))
    sky.setColorAt(1, QColor("#f0ba99"))
    painter.fillRect(image.rect(), sky)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffddac"))
    painter.drawEllipse(QPointF(233, 72), 22, 22)
    for color, points in (
        ("#798caa", ((0, 120), (75, 57), (125, 108), (174, 79), (222, 126), (338, 106))),
        ("#495f78", ((0, 146), (68, 111), (111, 126), (160, 102), (214, 141), (338, 122))),
        ("#304c58", ((0, 148), (68, 154), (136, 177), (212, 166), (277, 143), (338, 153))),
        ("#203d47", ((0, 174), (68, 181), (146, 197), (223, 189), (304, 164), (338, 173))),
    ):
        ridge = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            ridge.lineTo(*point)
        ridge.lineTo(image.width(), image.height())
        ridge.lineTo(0, image.height())
        ridge.closeSubpath()
        painter.fillPath(ridge, QColor(color))
    painter.end()
    return image


class ThemePreview(QWidget):
    """Render a miniature workspace with the same canvas, toolbar buttons and sliders as the editor."""

    def __init__(self, *, small=False):
        super().__init__()
        self.small = small
        self.setFixedHeight(76 if small else 224)
        self.setAccessibleName(tr("主题预览"))
        self.colors = None
        self.model = QWidget(self)
        self.model.hide()
        self.model.resize(520, 246)
        layout = QVBoxLayout(self.model)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        toolbar = QWidget()
        toolbar.setObjectName("topBar")
        toolbar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(11, 4, 9, 4)
        bar.setSpacing(5)
        self.file = QLabel()
        self.edit = QLabel()
        self.open = OpenImageButton()
        self.compare = CompareButton(split=True)
        self.export = QPushButton()
        self.export.setObjectName("primary")
        for widget in (self.file, self.edit):
            bar.addWidget(widget)
            bar.addSpacing(6)
        bar.addStretch(1)
        for widget in (self.open, self.compare, self.export):
            bar.addWidget(widget)
        layout.addWidget(toolbar)

        content = QHBoxLayout()
        content.setSpacing(0)
        self.canvas = ImageCanvas()
        self.sample = sample_image()
        self.canvas.set_image(self.sample)
        content.addWidget(self.canvas, 1)
        controls = QWidget()
        controls.setFixedWidth(176)
        editor = QVBoxLayout(controls)
        editor.setSpacing(5)
        editor.setContentsMargins(10, 9, 10, 9)
        self.heading = panel_heading("")
        editor.addWidget(self.heading)
        self.exposure = SliderRow("曝光", -100, 100, suffix="%", decimals=0)
        self.contrast = SliderRow("对比度", -100, 100, suffix="%", decimals=0)
        for row, value in ((self.exposure, 32), (self.contrast, 15)):
            row.slider.setValue(value)
            row.reset_button.setFixedWidth(38)
            row.value.setFixedWidth(52)
            row.reset_button.setVisible(False)
            editor.addWidget(row)
        editor.addStretch(1)
        content.addWidget(controls)
        rail = QWidget()
        rail.setObjectName("themeMiniRail")
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(5, 6, 5, 6)
        rail_layout.setSpacing(5)
        self.tool_icons = []
        for index in range(4):
            button = QPushButton()
            button.setObjectName("themeMiniTool")
            button.setFixedSize(28, 28)
            button.setIconSize(QSize(18, 18))
            button.setCheckable(True)
            button.setChecked(index == 1)
            rail_layout.addWidget(button)
            self.tool_icons.append(button)
        rail_layout.addStretch(1)
        content.addWidget(rail)
        layout.addLayout(content, 1)

    def set_image(self, image):
        if image.isNull():
            image = self.sample
        elif max(image.width(), image.height()) > 640:
            image = image.scaled(640, 640, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.canvas.set_image(image)
        self.update()

    def set_colors(self, colors):
        if colors != self.colors:
            self.colors = colors
            self.model.setStyleSheet(STYLESHEET.substitute(colors))
            for widget in (self.canvas, self.open, self.compare, self.exposure.slider, self.contrast.slider):
                widget.colors = colors
            for index, button in enumerate(self.tool_icons):
                color = colors["text_selected_label" if button.isChecked() else "muted"]
                button.setIcon(tool_icon(index, color, self.devicePixelRatioF()))
        self.update()

    def retranslate(self):
        self.setAccessibleName(tr("主题预览"))
        self.file.setText(tr("文件"))
        self.edit.setText(tr("编辑"))
        self.export.setText(tr("导出"))
        self.heading.setText(tr("光线"))
        self.exposure.title.setText(tr("曝光"))
        self.contrast.title.setText(tr("对比度"))
        self.update()

    def paintEvent(self, event):
        if self.colors is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin = 1 if self.small else 18
        if not self.small:
            card = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors["toolbar"]))
            painter.drawRoundedRect(card, 9, 9)
        available = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        scale = min(available.width() / self.model.width(), available.height() / self.model.height())
        target = QRectF(0, 0, self.model.width() * scale, self.model.height() * scale)
        target.moveCenter(available.center())
        outline = QPainterPath()
        outline.addRoundedRect(target, 3 if self.small else 6, 3 if self.small else 6)
        painter.setClipPath(outline)
        painter.translate(target.topLeft())
        painter.scale(scale, scale)
        self.model.render(painter, QPoint(), QRegion())
