from pathlib import Path

from PySide6.QtCore import QSettings, QSize, QThreadPool, QTimer, Qt
from PySide6.QtGui import QAction, QActionGroup, QImage, QKeySequence
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton,
    QTabWidget, QVBoxLayout, QWidget,
)

from fileio.images import load_image, to_qimage
from geometry.crop_dialog import CropDialog
from geometry.operations import resize_for_preview, rotate_right_angles
from overlay.panel import OverlayPanel
from tone.panel import TonePanel
from .pipeline import FULL_FRAME, EditSettings
from .theme import STYLESHEET, THEMES
from .widgets import DragScrollArea, ImageCanvas, SliderRow
from .worker import RenderTask


class EditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ShowPicture")
        self.setMinimumSize(QSize(835, 540))
        self.resize(1150, 760)
        self.preferences = QSettings("ShowPicture", "ShowPicture")
        self.original = None
        self.source_path = None
        self.original_preview = QImage()
        self.edited_preview = QImage()
        self.rotation = 0
        self.crop = FULL_FRAME
        self.revision = 0
        self.preview_task = None
        self.export_task = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.preview_timer = QTimer(self, singleShot=True, interval=75)
        self.preview_timer.timeout.connect(self.start_preview)
        self.build_ui()
        self.set_theme(self.preferences.value("theme", "dark", type=str))

    def build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("topBar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(18, 11, 18, 11)
        brand = QLabel("ShowPicture")
        brand.setObjectName("brand")
        self.filename = QLabel()
        self.filename.setObjectName("filename")
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.open_button = QPushButton("打开图片")
        self.open_button.clicked.connect(self.open_image)
        self.compare = QPushButton("按住查看原图")
        self.compare.pressed.connect(lambda: self.show_image(True))
        self.compare.released.connect(lambda: self.show_image(False))
        self.reset_button = QPushButton("重置编辑")
        self.reset_button.clicked.connect(self.reset_edits)
        self.theme_button = QPushButton("外观")
        self.theme_button.setObjectName("appearance")
        self.theme_button.setMinimumWidth(70)
        theme_menu = QMenu(self.theme_button)
        theme_group = QActionGroup(theme_menu)
        self.theme_actions = {}
        for name, label in (("light", "浅色"), ("dark", "深色")):
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setData(name)
            theme_group.addAction(action)
            self.theme_actions[name] = action
        theme_group.triggered.connect(self.change_theme)
        self.theme_button.setMenu(theme_menu)
        self.export_button = QPushButton("导出")
        self.export_button.setObjectName("primary")
        self.export_button.clicked.connect(self.export_image)
        bar.addWidget(brand)
        bar.addWidget(self.filename, 1)
        for button in (self.open_button, self.compare, self.reset_button, self.theme_button, self.export_button):
            bar.addWidget(button)
        layout.addWidget(toolbar)

        body = QHBoxLayout()
        body.setContentsMargins(14, 14, 14, 0)
        body.setSpacing(14)
        stage = QVBoxLayout()
        self.stage_label = QLabel("预览")
        self.stage_label.setObjectName("stageLabel")
        self.canvas = ImageCanvas("打开图片开始编辑")
        stage.addWidget(self.stage_label)
        stage.addWidget(self.canvas, 1)
        self.file_info = QLabel()
        self.file_info.setObjectName("fileInfo")
        stage.addWidget(self.file_info)
        body.addLayout(stage, 1)

        self.tabs = QTabWidget()
        self.tabs.setFixedWidth(325)
        geometry = QWidget()
        geometry_layout = QVBoxLayout(geometry)
        crop_button = QPushButton("裁剪")
        crop_button.clicked.connect(self.edit_crop)
        geometry_layout.addWidget(crop_button)
        for title, steps in (("顺时针旋转 90°", 1), ("逆时针旋转 90°", -1)):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, delta=steps: self.rotate(delta))
            geometry_layout.addWidget(button)
        geometry_layout.addStretch()
        self.add_panel(geometry, "构图")

        self.tone = TonePanel()
        self.tone.changed.connect(self.schedule_preview)
        self.add_panel(self.tone, "调色")
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        self.smooth = SliderRow("平滑", 0, 100)
        self.sharpen = SliderRow("锐化", 0, 100)
        self.dehaze = SliderRow("去雾", 0, 100)
        self.beauty = SliderRow("人脸磨皮", 0, 100)
        self.face_info = QLabel()
        self.face_info.setWordWrap(True)
        self.detail_controls = (self.smooth, self.sharpen, self.dehaze, self.beauty)
        for row in self.detail_controls:
            row.slider.valueChanged.connect(self.schedule_preview)
            detail_layout.addWidget(row)
        detail_layout.addWidget(self.face_info)
        detail_layout.addStretch()
        self.add_panel(detail, "细节")

        defaults = EditSettings()
        self.text = OverlayPanel(defaults.text, "输入要添加的文字")
        self.watermark = OverlayPanel(defaults.watermark, "输入水印署名")
        self.text.changed.connect(self.schedule_preview)
        self.watermark.changed.connect(self.schedule_preview)
        self.add_panel(self.text, "文字")
        self.add_panel(self.watermark, "水印")
        body.addWidget(self.tabs)
        layout.addLayout(body, 1)

        self.open_action = QAction("打开图片", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self.open_image)
        self.addAction(self.open_action)
        self.export_action = QAction("导出图片", self)
        self.export_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.export_action.triggered.connect(self.export_image)
        self.addAction(self.export_action)
        self.update_availability()
        self.statusBar().showMessage("就绪")

    def add_panel(self, widget: QWidget, label: str) -> None:
        self.tabs.addTab(DragScrollArea(widget), label)

    def change_theme(self, action: QAction) -> None:
        name = action.data()
        self.set_theme(name)
        self.preferences.setValue("theme", name)

    def set_theme(self, name: str) -> None:
        name = name if name in THEMES else "dark"
        self.colors = THEMES[name]
        self.setStyleSheet(STYLESHEET.substitute(self.colors))
        self.theme_actions[name].setChecked(True)
        for widget in (self.canvas, self.tone.curve):
            widget.colors = self.colors
            widget.update()

    def update_availability(self) -> None:
        loaded = self.original is not None
        self.tabs.setEnabled(loaded)
        self.compare.setEnabled(loaded)
        self.reset_button.setEnabled(loaded)
        can_export = loaded and self.export_task is None
        self.export_button.setEnabled(can_export)
        self.export_action.setEnabled(can_export)

    def open_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开图片", "", "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        try:
            original = load_image(path)
            thumbnail = to_qimage(resize_for_preview(original))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "打开失败", str(error))
            return
        self.original = original
        self.source_path = Path(path)
        self.original_preview = thumbnail
        self.edited_preview = self.original_preview
        self.filename.setText(self.source_path.name)
        self.filename.setToolTip(str(self.source_path))
        self.reset_edits()
        self.update_availability()
        self.show_image(False)

    def reset_edits(self) -> None:
        self.rotation = 0
        self.crop = FULL_FRAME
        self.tone.reset()
        for row in self.detail_controls:
            row.reset()
        self.text.reset()
        self.watermark.reset()
        self.schedule_preview()

    def rotate(self, steps: int) -> None:
        self.rotation = (self.rotation + steps) % 4
        left, top, right, bottom = self.crop
        if steps == 1:
            self.crop = (1 - bottom, left, 1 - top, right)
        else:
            self.crop = (top, 1 - right, bottom, 1 - left)
        self.schedule_preview()

    def edit_crop(self) -> None:
        rotated = rotate_right_angles(self.original, self.rotation)
        dialog = CropDialog(to_qimage(resize_for_preview(rotated)), self.crop, self)
        dialog.canvas.colors = self.colors
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.crop = dialog.canvas.box
            self.schedule_preview()

    def settings(self) -> EditSettings:
        return EditSettings(
            rotation=self.rotation, crop=self.crop, tone=self.tone.settings(),
            smooth=self.smooth.slider.value(), sharpen=self.sharpen.slider.value(),
            dehaze=self.dehaze.slider.value(), beauty=self.beauty.slider.value(),
            text=self.text.settings(), watermark=self.watermark.settings(),
        )

    def schedule_preview(self) -> None:
        if self.original is None:
            return
        self.revision += 1
        self.preview_timer.start()

    def start_preview(self) -> None:
        if self.preview_task is None:
            self.preview_task = RenderTask(self.revision, self.original, self.settings())
            self.preview_task.signals.finished.connect(self.finish_preview)
            self.pool.start(self.preview_task)

    def finish_preview(self, revision, image, faces, error) -> None:
        self.preview_task = None
        if revision != self.revision:
            if not self.preview_timer.isActive():
                self.start_preview()
            return
        if error:
            self.statusBar().showMessage(f"预览失败：{error}")
            return
        self.edited_preview = image
        self.show_image(self.compare.isDown())
        if self.beauty.slider.value():
            self.face_info.setText(f"检测到 {faces} 张人脸" if faces else "未检测到人脸")
        else:
            self.face_info.clear()
        if self.statusBar().currentMessage().startswith("预览失败"):
            self.statusBar().showMessage("就绪")

    def show_image(self, compare: bool) -> None:
        image = self.original_preview if compare else self.edited_preview
        self.canvas.set_image(image)
        self.stage_label.setText("原图" if compare else "预览")
        if self.original is not None:
            height, width = self.original.shape[:2]
            self.file_info.setText(f"原图 {width} × {height}")

    def export_image(self) -> None:
        if self.original is None or self.export_task is not None:
            return
        suggestion = self.source_path.with_stem(f"{self.source_path.stem}-edited").with_suffix(".png")
        path, chosen = QFileDialog.getSaveFileName(
            self, "导出图片", str(suggestion), "PNG (*.png);;JPEG (*.jpg *.jpeg)"
        )
        if not path:
            return
        if not Path(path).suffix:
            path += ".jpg" if chosen.startswith("JPEG") else ".png"
        if Path(path).resolve() == self.source_path.resolve():
            QMessageBox.warning(self, "请选择其他文件名", "导出文件需与当前打开的原图使用不同路径。")
            return
        self.export_to(path)

    def export_to(self, path: str) -> None:
        self.export_task = RenderTask(self.revision, self.original, self.settings(), path)
        self.export_task.signals.finished.connect(self.finish_export)
        self.update_availability()
        self.statusBar().showMessage("正在以原始分辨率导出…")
        self.pool.start(self.export_task)

    def finish_export(self, revision, path, faces, error) -> None:
        self.export_task = None
        self.update_availability()
        if error:
            QMessageBox.warning(self, "导出失败", error)
            self.statusBar().showMessage("导出失败")
        else:
            self.statusBar().showMessage(f"已导出 {path}", 9000)

    def closeEvent(self, event) -> None:
        if self.export_task is not None:
            self.statusBar().showMessage("正在导出，完成后即可关闭窗口。")
            event.ignore()
            return
        self.preview_timer.stop()
        self.pool.waitForDone()
        super().closeEvent(event)
