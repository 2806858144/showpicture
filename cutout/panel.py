from dataclasses import replace

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QColorDialog, QFrame, QGridLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from editor.i18n import tr
from editor.theme import DARK, luminance
from editor.widgets import SliderRow, checkerboard_brush, paint_check_mark, panel_heading
from .matte import EDGE_SHIFT_LIMIT, FEATHER_LIMIT, CutoutSettings, CutoutStage, ModelStatus, model_status


BACKGROUND_PRESETS = (
    ("透明", None),
    ("纯白", (255, 255, 255)),
    ("浅灰", (229, 229, 229)),
    ("证件蓝", (67, 142, 219)),
    ("证件红", (217, 0, 27)),
    ("深灰", (64, 64, 64)),
    ("纯黑", (0, 0, 0)),
)
KEEP_BACKGROUND = object()
THUMBNAIL_SIZE = QSize(242, 128)


class BackgroundSwatch(QToolButton):
    def __init__(self, name, rgb=None, *, custom=False):
        super().__init__()
        self.name = name
        self.rgb = rgb
        self.custom = custom
        self.setObjectName("cutoutSwatch")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setIconSize(QSize(30, 23))

    def nextCheckState(self):
        # The check follows the current or pending background, including after undo.
        pass

    def sync(self, colors, selected):
        self.setChecked(selected)
        name = tr(self.name)
        swatch = QColor(*self.rgb) if self.rgb is not None else QColor(colors["control"])
        detail = swatch.name().upper() if self.rgb is not None else ""
        self.setText(name)
        self.setAccessibleName(name)
        self.setToolTip(f"{name} · {detail}" if detail else name)
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(self.iconSize() * ratio)
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1, 1, self.iconSize().width() - 2, self.iconSize().height() - 2)
        path = QPainterPath()
        path.addRoundedRect(rect, 4, 4)
        if self.rgb is None and not self.custom:
            fill = checkerboard_brush(colors["checker_light"], colors["checker_dark"])
        else:
            fill = swatch
        painter.fillPath(path, fill)
        painter.setPen(QPen(QColor(colors["border"]), 1))
        painter.drawPath(path)
        if selected:
            plate = QRectF(rect.center().x() - 7, rect.center().y() - 7, 14, 14)
            ink = "#161a1d" if self.rgb is not None and luminance(swatch.name()) > 0.27 else "#ffffff"
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 190) if ink == "#161a1d" else QColor(0, 0, 0, 170))
            painter.drawEllipse(plate)
            paint_check_mark(painter, plate, QColor(ink))
        elif self.custom:
            painter.setPen(QPen(QColor(colors["text"]), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            x, y = rect.center().x(), rect.center().y()
            painter.drawLine(round(x - 4), round(y), round(x + 4), round(y))
            painter.drawLine(round(x), round(y - 4), round(x), round(y + 4))
        painter.end()
        self.setIcon(QIcon(pixmap))


class CutoutPanel(QWidget):
    requested = Signal(object)
    changed = Signal()
    model_checked = Signal(object)

    def __init__(self, pool):
        super().__init__()
        self.pool = pool
        self.settings = CutoutSettings()
        self.source_has_alpha = False
        self.stage = None
        self.error = ""
        self.pending_color = KEEP_BACKGROUND
        self.selected_color = (255, 255, 255)
        self.colors = DARK
        self.model_status = ModelStatus.CHECKING
        self.checking_model = False
        self.model_checked.connect(self.set_model_status, Qt.ConnectionType.QueuedConnection)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.start = QPushButton("抠出主体")
        self.start.setObjectName("primary")
        self.start.clicked.connect(lambda: self.requested.emit(self.pending_color))
        layout.addWidget(self.start)

        card, presets = self.make_card()
        presets.addWidget(panel_heading("常用背景色预设"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self.swatches = {}
        for index, (name, rgb) in enumerate(BACKGROUND_PRESETS):
            button = BackgroundSwatch(name, rgb)
            button.clicked.connect(lambda _, rgb=rgb: self.choose_background(rgb))
            grid.addWidget(button, index // 4, index % 4)
            grid.setColumnStretch(index % 4, 1)
            self.swatches[rgb] = button
        self.custom = BackgroundSwatch("自定义", custom=True)
        self.custom.clicked.connect(self.pick_color)
        grid.addWidget(self.custom, 1, 3)
        presets.addLayout(grid)
        layout.addWidget(card)

        card, result = self.make_card()
        self.status_title = panel_heading("模型状态")
        result.addWidget(self.status_title)
        self.status = QLabel()
        self.status.setObjectName("cutoutStatus")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        result.addWidget(self.status)
        self.hint = QLabel()
        self.hint.setObjectName("cutoutHint")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        result.addWidget(self.hint)
        self.matte_preview = QLabel()
        self.matte_preview.setObjectName("cutoutMatte")
        self.matte_preview.setAccessibleName("主体黑白蒙版")
        self.matte_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.matte_preview.setFixedHeight(THUMBNAIL_SIZE.height() + 8)
        self.matte_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        result.addWidget(self.matte_preview)
        self.rerun = QPushButton("重新抠图")
        self.rerun.clicked.connect(lambda: self.requested.emit(KEEP_BACKGROUND))
        result.addWidget(self.rerun)
        self.restore = QPushButton("恢复原背景")
        self.restore.clicked.connect(self.restore_background)
        result.addWidget(self.restore)
        layout.addWidget(card)

        self.edges, edge_layout = self.make_card()
        edge_layout.addWidget(panel_heading("边缘微调"))
        self.edge_shift = SliderRow("边缘收缩/扩张", -EDGE_SHIFT_LIMIT, EDGE_SHIFT_LIMIT, suffix=" px")
        self.edge_shift.setToolTip("按蒙版像素计，负值收缩，正值扩张。")
        self.feather = SliderRow("边缘羽化", 0, FEATHER_LIMIT, suffix=" px")
        self.feather.setToolTip("按蒙版像素计，软化主体边缘。")
        self.edge_shift.slider.valueChanged.connect(self.change_edges)
        self.feather.slider.valueChanged.connect(self.change_edges)
        edge_layout.addWidget(self.edge_shift)
        edge_layout.addWidget(self.feather)
        layout.addWidget(self.edges)
        layout.addStretch()
        self.sync_controls()

    @staticmethod
    def make_card():
        card = QFrame()
        card.setObjectName("cutoutCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        return card, layout

    @property
    def busy(self):
        return self.stage is not None and not self.error

    @property
    def activity_text(self):
        if self.stage is None:
            return ""
        template = "{stage}失败" if self.error else "正在{stage}…"
        return tr(template, stage=tr(self.stage.value))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.checking_model and self.model_status is not ModelStatus.CACHED and not self.settings.matte_png:
            self.checking_model = True
            self.pool.start(self.check_model)

    def check_model(self):
        self.model_checked.emit(model_status())

    def set_model_status(self, status):
        self.checking_model = False
        if self.model_status is not ModelStatus.CACHED:
            self.model_status = status
            self.sync_controls()

    def set_theme(self, colors):
        self.colors = colors
        self.sync_controls()

    def set_settings(self, settings, *, source_has_alpha):
        if settings.matte_png != self.settings.matte_png:
            self.matte_preview.clear()
        self.settings = settings
        self.source_has_alpha = source_has_alpha
        for row, value in ((self.edge_shift, settings.edge_shift), (self.feather, settings.feather)):
            if row.slider.value() != value:
                with QSignalBlocker(row.slider):
                    row.slider.setValue(value)
                row.update_value_display(value)
        self.sync_controls()

    def set_activity(self, stage=None, *, error=""):
        self.stage = stage
        self.error = error
        if stage is None:
            self.pending_color = KEEP_BACKGROUND
        elif stage is CutoutStage.INFERENCE:
            self.model_status = ModelStatus.CACHED
        self.sync_controls()

    def set_matte_preview(self, matte_key, image):
        if not image.isNull() and matte_key == self.settings.matte_key():
            pixmap = QPixmap.fromImage(image).scaled(
                THUMBNAIL_SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            self.matte_preview.setPixmap(pixmap)

    def sync_controls(self):
        has_matte = bool(self.settings.matte_png)
        self.start.setText(tr("重试抠图" if self.error else "抠出主体"))
        self.start.setVisible(not has_matte)
        self.start.setEnabled(not self.busy)
        self.status_title.setText(tr("主体蒙版预览" if has_matte else "模型状态"))
        self.status.setText(self.activity_text or tr(self.model_status.value))
        self.status.setVisible(not has_matte or self.busy or bool(self.error))
        ready = self.stage is None and self.model_status is ModelStatus.CACHED
        if self.status.property("ready") != ready:
            self.status.setProperty("ready", ready)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        hint = tr(self.error) if self.error else ""
        if self.busy and self.stage is CutoutStage.DOWNLOAD_MODEL:
            hint = tr("模型约 176 MB，下载完成后可离线使用。")
        elif self.stage is None and self.model_status is ModelStatus.MISSING_DEPENDENCIES and not has_matte:
            hint = tr("请先在项目虚拟环境安装 requirements-cutout.txt，然后重试。")
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self.matte_preview.setVisible(has_matte)
        if has_matte and self.matte_preview.pixmap().isNull():
            self.matte_preview.setText(tr("正在生成蒙版预览…"))
        self.rerun.setText(tr("重试抠图" if self.error else "重新抠图"))
        self.rerun.setVisible(has_matte)
        self.rerun.setEnabled(not self.busy)
        self.restore.setVisible(has_matte or self.settings.color is not None)
        self.restore.setEnabled(not self.busy)
        self.edges.setVisible(has_matte)
        self.edges.setEnabled(not self.busy)

        selected = self.pending_color
        if selected is KEEP_BACKGROUND and (has_matte or self.source_has_alpha):
            selected = self.settings.color
        for rgb, button in self.swatches.items():
            button.setEnabled(not self.busy)
            button.sync(self.colors, selected == rgb)
        self.custom.rgb = selected if selected is not KEEP_BACKGROUND and selected not in self.swatches else None
        self.custom.setEnabled(not self.busy)
        self.custom.sync(self.colors, self.custom.rgb is not None)

    def choose_background(self, color):
        if self.busy:
            return
        if self.settings.matte_png or self.source_has_alpha:
            self.change_settings(replace(self.settings, color=color))
        else:
            self.requested.emit(color)

    def pick_color(self):
        initial = self.custom.rgb or self.settings.color or self.selected_color
        chosen = QColorDialog.getColor(QColor(*initial), self, tr("选择背景颜色"))
        if chosen.isValid():
            self.selected_color = chosen.red(), chosen.green(), chosen.blue()
            self.choose_background(self.selected_color)

    def change_edges(self):
        self.settings = replace(
            self.settings, edge_shift=self.edge_shift.slider.value(), feather=self.feather.slider.value(),
        )
        self.changed.emit()

    def restore_background(self):
        self.set_activity()
        self.change_settings(CutoutSettings())

    def change_settings(self, settings):
        if settings != self.settings:
            self.set_settings(settings, source_has_alpha=self.source_has_alpha)
            self.changed.emit()
