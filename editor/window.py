from collections import deque
from pathlib import Path

from PySide6.QtCore import QEvent, QPropertyAnimation, QSettings, QSize, QThreadPool, QTimer, Qt
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QSizePolicy, QSplitter, QStyle, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from fileio.images import load_image, to_array, to_qimage
from geometry.crop_dialog import CropDialog
from geometry.operations import resize_for_preview, rotate_right_angles
from overlay.panel import OverlayPanel
from tone.panel import TonePanel
from .export_dialog import ExportDialog
from .pipeline import FULL_FRAME, EditSettings
from .theme import STYLESHEET, THEMES
from .widgets import DefaultSlider, DragScrollArea, ElidedLabel, PreviewCanvas, SliderRow
from .worker import RenderTask, brightness_histogram


class EditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ShowPicture")
        self.setAcceptDrops(True)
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
        self.preview_pending = False
        self.preview_error = ""
        self.export_message = ""
        self.closing = False
        self.history = deque(maxlen=60)
        self.redo_history = deque(maxlen=60)
        self.current_edits = EditSettings()
        self.restoring = False
        self.gesture_start = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.preview_timer = QTimer(self, singleShot=True, interval=75)
        self.preview_timer.timeout.connect(self.start_preview)
        self.export_message_timer = QTimer(self, singleShot=True, interval=9000)
        self.export_message_timer.timeout.connect(self.clear_export_message)
        self.build_ui()
        self.set_theme(self.preferences.value("theme", "dark", type=str))
        available = self.screen().availableGeometry().size()
        unit = self.fontMetrics().height()
        self.resize(QSize(1150, 760).boundedTo(available - QSize(unit * 2, unit * 4)))

    def build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("topBar")
        bar = QHBoxLayout(toolbar)
        brand = QLabel("ShowPicture")
        brand.setObjectName("brand")
        self.filename = ElidedLabel()
        self.filename.setObjectName("filename")
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.open_button = QPushButton("打开图片")
        self.open_button.clicked.connect(self.open_image)
        self.compare = QPushButton("按住查看原图")
        self.compare.pressed.connect(lambda: self.show_image(True))
        self.compare.released.connect(lambda: self.show_image(False))
        file_menu = self.menuBar().addMenu("文件")
        self.open_action = file_menu.addAction("打开图片", self.open_image)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.export_action = file_menu.addAction("导出图片…", self.export_image)
        self.export_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        edit_menu = self.menuBar().addMenu("编辑")
        self.undo_action = edit_menu.addAction("撤销", self.undo)
        self.undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self.redo_action = edit_menu.addAction("重做", self.redo)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        edit_menu.addSeparator()
        self.reset_action = edit_menu.addAction("重置编辑", self.reset_edits)
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("themeToggle")
        self.theme_button.clicked.connect(self.toggle_theme)
        self.theme_corner = QWidget(self.menuBar())
        self.theme_layout = QHBoxLayout(self.theme_corner)
        self.theme_layout.addWidget(self.theme_button)
        self.menuBar().setCornerWidget(self.theme_corner, Qt.Corner.TopRightCorner)
        self.export_button = QPushButton("导出")
        self.export_button.setObjectName("primary")
        self.export_button.clicked.connect(self.export_image)
        bar.addWidget(brand)
        bar.addWidget(self.filename, 1)
        for button in (self.open_button, self.compare, self.export_button):
            bar.addWidget(button)
        layout.addWidget(toolbar)

        self.body = QSplitter(Qt.Orientation.Horizontal)
        self.body.setChildrenCollapsible(False)
        self.bar_layout = bar
        stage_widget = QWidget()
        stage = QVBoxLayout(stage_widget)
        stage.setContentsMargins(0, 0, 0, 0)
        self.stage_label = QLabel("预览")
        self.stage_label.setObjectName("stageLabel")
        self.canvas = PreviewCanvas("拖入一张图片，或点击「打开图片」")
        stage.addWidget(self.stage_label)
        stage.addWidget(self.canvas, 1)
        self.file_info = QLabel()
        self.file_info.setObjectName("fileInfo")
        view_bar = QHBoxLayout()
        view_bar.addWidget(self.file_info, 1)
        self.zoom = QComboBox()
        self.zoom.setAccessibleName("预览放大倍数")
        for label, factor in (("适应窗口", 1), ("放大 2×", 2), ("放大 4×", 4)):
            self.zoom.addItem(label, factor)
        self.zoom.currentIndexChanged.connect(lambda: self.canvas.set_zoom(self.zoom.currentData()))
        self.canvas.toggle_zoom.connect(lambda: self.zoom.setCurrentIndex(1 if self.zoom.currentIndex() == 0 else 0))
        view_bar.addWidget(self.zoom)
        stage.addLayout(view_bar)
        self.body.addWidget(stage_widget)

        self.tabs = QTabWidget()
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
        overlays = QWidget()
        overlay_layout = QVBoxLayout(overlays)
        for title, panel, expanded in (("文字", self.text, True), ("水印", self.watermark, False)):
            toggle = QToolButton()
            toggle.setObjectName("overlaySection")
            toggle.setText(title)
            toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            toggle.setCheckable(True)
            toggle.setChecked(expanded)
            toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
            toggle.toggled.connect(panel.setVisible)
            toggle.toggled.connect(lambda opened, button=toggle: button.setArrowType(
                Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow
            ))
            panel.setVisible(expanded)
            panel.content.installEventFilter(self)
            overlay_layout.addWidget(toggle)
            overlay_layout.addWidget(panel)
        overlay_layout.addStretch()
        self.add_panel(overlays, "文字与水印")
        self.body.addWidget(self.tabs)
        self.body.setStretchFactor(0, 1)
        self.body.setStretchFactor(1, 0)
        layout.addWidget(self.body, 1)

        self.sliders = self.tabs.findChildren(DefaultSlider)
        for slider in self.sliders:
            slider.sliderPressed.connect(self.start_history_group)
            slider.sliderReleased.connect(self.end_history_group)
        self.tone.curve.editing_started.connect(self.start_history_group)
        self.tone.curve.editing_finished.connect(self.end_history_group)
        self.tab_effect_widget = None
        self.tab_animation = QPropertyAnimation(parent=self, propertyName=b"opacity", duration=50)
        self.tab_animation.setStartValue(0.72)
        self.tab_animation.setEndValue(1.0)
        self.tab_animation.finished.connect(self.clear_tab_effect)
        self.tabs.currentChanged.connect(self.animate_tab)
        self.update_availability()
        self.update_status()

    def add_panel(self, widget: QWidget, label: str) -> None:
        self.tabs.addTab(DragScrollArea(widget), label)

    def clear_tab_effect(self) -> None:
        self.tab_animation.setTargetObject(None)
        if self.tab_effect_widget is not None:
            self.tab_effect_widget.setGraphicsEffect(None)
            self.tab_effect_widget = None

    def animate_tab(self, index: int) -> None:
        self.tab_animation.stop()
        self.clear_tab_effect()
        panel = self.tabs.widget(index)
        if panel is None or not self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration):
            return
        self.tab_effect_widget = panel.viewport()
        effect = QGraphicsOpacityEffect(self.tab_effect_widget)
        self.tab_effect_widget.setGraphicsEffect(effect)
        self.tab_animation.setTargetObject(effect)
        self.tab_animation.start()

    def toggle_theme(self) -> None:
        name = "light" if self.theme_name == "dark" else "dark"
        self.set_theme(name)
        self.preferences.setValue("theme", name)

    def set_theme(self, name: str) -> None:
        self.theme_name = name if name in THEMES else "dark"
        name = self.theme_name
        light = name == "light"
        self.theme_button.setText("☀️" if light else "🌙")
        hint = "当前浅色，切换到深色" if light else "当前深色，切换到浅色"
        self.theme_button.setAccessibleName(hint)
        self.theme_button.setToolTip(hint)
        self.colors = THEMES[name]
        self.setStyleSheet(STYLESHEET.substitute(self.colors))
        for widget in (self.canvas, self.tone.curve, *self.sliders):
            widget.colors = self.colors
            widget.update()
        if not self.tabs.minimumWidth():
            unit = self.canvas.fontMetrics().height()
            self.tabs.setMinimumWidth(unit * 16)
            self.tabs.setMaximumWidth(unit * 23)
            self.canvas.setMinimumSize(unit * 14, unit * 11)
            self.body.setHandleWidth(unit)
            self.body.setContentsMargins(unit, unit // 2, unit, 0)
            self.bar_layout.setContentsMargins(unit, unit // 2, unit, unit // 2)
            self.theme_layout.setContentsMargins(0, 0, unit, 0)
            self.body.setSizes([unit * 44, unit * 19])
        self.filename.update_text()

    def update_availability(self) -> None:
        loaded = self.original is not None
        self.zoom.setEnabled(loaded)
        self.tabs.setEnabled(loaded)
        self.compare.setEnabled(loaded)
        self.reset_action.setEnabled(loaded and self.current_edits != EditSettings())
        self.undo_action.setEnabled(loaded and bool(self.history))
        self.redo_action.setEnabled(loaded and bool(self.redo_history))
        can_export = loaded and self.export_task is None
        self.export_button.setEnabled(can_export)
        self.export_action.setEnabled(can_export)

    def open_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开图片", "", "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def dragEnterEvent(self, event) -> None:
        if any(url.isLocalFile() and Path(url.toLocalFile()).is_file() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile() and Path(url.toLocalFile()).is_file():
                self.load_path(url.toLocalFile())
                event.acceptProposedAction()
                return

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride:
            key = QKeySequence(event.keyCombination())
            if key in (self.undo_action.shortcut(), self.redo_action.shortcut()):
                event.ignore()
                return True
        return super().eventFilter(watched, event)

    def load_path(self, path: str) -> None:
        try:
            original = load_image(path)
            thumbnail = to_qimage(resize_for_preview(original))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "打开失败", str(error))
            return
        self.zoom.setCurrentIndex(0)
        self.original = original
        self.source_path = Path(path)
        self.original_preview = thumbnail
        self.edited_preview = self.original_preview
        self.filename.set_filename(self.source_path.name)
        self.filename.setToolTip(str(self.source_path))
        self.history.clear()
        self.redo_history.clear()
        self.gesture_start = None
        self.current_edits = EditSettings()
        self.apply_settings(self.current_edits)
        self.tone.set_histogram(brightness_histogram(to_array(thumbnail)))
        self.face_info.clear()
        self.update_availability()
        self.show_image(False)

    def reset_edits(self) -> None:
        self.apply_settings(EditSettings())

    def apply_settings(self, edits: EditSettings) -> None:
        self.restoring = True
        try:
            self.rotation, self.crop = edits.rotation, edits.crop
            self.tone.set_settings(edits.tone)
            for row, value in zip(self.detail_controls, (edits.smooth, edits.sharpen, edits.dehaze, edits.beauty)):
                row.slider.setValue(value)
            self.text.set_settings(edits.text)
            self.watermark.set_settings(edits.watermark)
        finally:
            self.restoring = False
        self.schedule_preview()

    def start_history_group(self) -> None:
        self.gesture_start = self.current_edits

    def end_history_group(self) -> None:
        previous = self.gesture_start
        self.gesture_start = None
        if previous is not None and previous != self.current_edits:
            self.record_edit(previous)
            self.update_availability()

    def record_edit(self, previous: EditSettings) -> None:
        self.history.append(previous)
        self.redo_history.clear()

    def undo(self) -> None:
        self.end_history_group()
        self.restore_history(self.history, self.redo_history)

    def redo(self) -> None:
        self.end_history_group()
        self.restore_history(self.redo_history, self.history)

    def restore_history(self, source, destination) -> None:
        if source:
            destination.append(self.current_edits)
            self.current_edits = source.pop()
            self.apply_settings(self.current_edits)
            self.update_availability()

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
        height, width = rotated.shape[:2]
        dialog = CropDialog(to_qimage(resize_for_preview(rotated)), self.crop, self, source_size=QSize(width, height))
        dialog.canvas.colors = self.colors
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.crop = dialog.canvas.box
            self.schedule_preview()
        dialog.deleteLater()

    def settings(self) -> EditSettings:
        return EditSettings(
            rotation=self.rotation, crop=self.crop, tone=self.tone.settings(),
            smooth=self.smooth.slider.value(), sharpen=self.sharpen.slider.value(),
            dehaze=self.dehaze.slider.value(), beauty=self.beauty.slider.value(),
            text=self.text.settings(), watermark=self.watermark.settings(),
        )

    def schedule_preview(self) -> None:
        if self.original is None or self.restoring:
            return
        edits = self.settings()
        if edits != self.current_edits:
            if self.gesture_start is None:
                self.record_edit(self.current_edits)
            self.current_edits = edits
            self.update_availability()
        self.revision += 1
        self.preview_pending = True
        self.preview_error = ""
        self.clear_export_message()
        self.preview_timer.start()

    def start_preview(self) -> None:
        if self.preview_task is None and not self.closing:
            self.preview_task = RenderTask(self.revision, self.original, self.current_edits)
            self.preview_task.signals.finished.connect(self.finish_preview)
            self.pool.start(self.preview_task)

    def finish_preview(self, revision, output, faces, error) -> None:
        self.preview_task = None
        if self.closing:
            return
        if revision != self.revision:
            if not self.preview_timer.isActive():
                self.start_preview()
            return
        self.preview_pending = False
        self.preview_error = error
        self.update_status()
        if error:
            self.face_info.clear()
            return
        self.edited_preview, histogram = output
        self.tone.set_histogram(histogram)
        self.show_image(self.compare.isDown())
        if self.beauty.slider.value():
            self.face_info.setText(f"检测到 {faces} 张人脸" if faces else "未检测到人脸")
        else:
            self.face_info.clear()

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
        dialog = ExportDialog(self.original, self.current_edits, self.pool, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        image_format, _ = dialog.options()
        data = dialog.data
        dialog.deleteLater()
        if not accepted or data is None:
            return

        extensions = (".jpg", ".jpeg") if image_format == b"jpeg" else (".png",)
        file_type = "JPEG (*.jpg *.jpeg)" if image_format == b"jpeg" else "PNG (*.png)"
        suggestion = self.source_path.with_name(f"{self.source_path.stem}-edited{extensions[0]}")
        picker = QFileDialog(self, "保存图片", str(suggestion.parent), file_type)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setDefaultSuffix(extensions[0][1:])
        picker.selectFile(suggestion.name)
        while picker.exec() == QDialog.DialogCode.Accepted:
            filenames = picker.selectedFiles()
            if not filenames:
                break
            path = Path(filenames[0])
            if path.suffix.lower() not in extensions:
                QMessageBox.warning(self, "文件扩展名不匹配", f"请选择 {' 或 '.join(extensions)} 文件名。")
            elif path.resolve() == self.source_path.resolve():
                QMessageBox.warning(self, "请选择其他文件名", "导出文件需与当前打开的原图使用不同路径。")
            else:
                self.export_to(str(path), data)
                break
        picker.deleteLater()

    def export_to(self, path: str, data=None) -> None:
        self.export_task = RenderTask(self.revision, self.original, self.settings(), path, encoded=data)
        self.export_task.signals.finished.connect(self.finish_export)
        self.update_availability()
        self.clear_export_message()
        self.pool.start(self.export_task)

    def finish_export(self, revision, path, faces, error) -> None:
        self.export_task = None
        self.update_availability()
        if error:
            self.export_message = "导出失败"
            QMessageBox.warning(self, "导出失败", error)
        else:
            self.export_message = f"已导出 {path}"
            self.export_message_timer.start()
        self.update_status()

    def clear_export_message(self) -> None:
        self.export_message_timer.stop()
        self.export_message = ""
        self.update_status()

    def update_status(self) -> None:
        if self.export_task is not None:
            message = "正在导出图片…"
        elif self.preview_pending:
            message = "正在更新预览…"
        elif self.preview_error:
            message = f"预览失败：{self.preview_error}"
        else:
            message = self.export_message or "就绪"
        self.statusBar().showMessage(message)

    def closeEvent(self, event) -> None:
        if self.export_task is not None:
            self.update_status()
            event.ignore()
            return
        self.closing = True
        self.preview_timer.stop()
        self.pool.waitForDone()
        super().closeEvent(event)
