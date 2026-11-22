from collections import deque
from dataclasses import replace
from pathlib import Path
import json
import numpy as np

from PySide6.QtCore import QEvent, QPropertyAnimation, QSettings, QSize, QThreadPool, QTimer, Qt
from PySide6.QtGui import QAction, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QInputDialog, QMenu, QPushButton, QSizePolicy, QSplitter, QStackedWidget, QStyle, QVBoxLayout, QWidget,
)

from fileio.images import load_image, to_array, to_qimage
from filters.panel import FilterPanel
from geometry.crop_dialog import CropDialog
from geometry.operations import (
    Corrections, correct_geometry, crop_to_box, resize_for_preview, rotate_right_angles, rotation_matrix,
)
from overlay.annotations import TextSettings
from overlay.panel import OverlayPanel
from tone.panel import TonePanel
from tone.adjustments import auto_tone
from tone.styles import LOOKS, ColorFeatures, match_style, record_style, restore_style
from .preview import PreviewCanvas
from .export_dialog import ExportDialog
from .pipeline import FULL_FRAME, EditSettings, FaceAnalysis, output_size
from .theme import STYLESHEET, THEMES
from .theme_transition import ThemeButton, ThemeReveal
from .tool_navigation import ToolNavigation
from .widgets import DefaultSlider, DragScrollArea, ElidedLabel, SliderRow
from .worker import RenderTask, brightness_histogram


class EditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ShowPicture")
        self.setAcceptDrops(True)
        self.preferences = QSettings("ShowPicture", "ShowPicture")
        self.original = None
        self.face_analysis = None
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
        self.text_layers = ()
        self.active_text_index = 0
        self.restoring = False
        self.gesture_start = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.preview_timer = QTimer(self, singleShot=True, interval=16)
        self.preview_timer.timeout.connect(self.start_preview)
        self.export_message_timer = QTimer(self, singleShot=True, interval=9000)
        self.export_message_timer.timeout.connect(self.clear_export_message)
        self.build_ui()
        self.theme_reveal = ThemeReveal(self)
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
        self.theme_button = ThemeButton()
        self.theme_button.clicked.connect(self.toggle_theme)
        self.theme_corner = QWidget(self.menuBar())
        self.theme_corner.setObjectName("themeCorner")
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
        self.canvas.resolution_changed.connect(self.schedule_preview)
        self.canvas.sampled.connect(self.sample_white_balance)
        self.canvas.annotation_drag_started.connect(self.start_history_group)
        self.canvas.annotation_moved.connect(self.move_annotation)
        self.canvas.annotation_drag_finished.connect(self.end_history_group)
        self.canvas.annotation_edit_requested.connect(self.edit_annotation)
        self.canvas.annotation_resized.connect(self.resize_annotation)
        self.canvas.annotation_selected.connect(self.select_text_layer)
        self.canvas.text_copy_requested.connect(self.copy_text_layer)
        self.canvas.text_delete_requested.connect(self.delete_text_layer)
        self.canvas.inline_changed.connect(self.change_inline_text)
        self.canvas.inline_started.connect(self.start_history_group)
        self.canvas.inline_finished.connect(self.end_history_group)
        view_bar = QHBoxLayout()
        view_bar.addWidget(self.stage_label, 1)
        self.fit_button = QPushButton("适应窗口")
        self.fit_button.clicked.connect(lambda: self.canvas.set_zoom(None))
        self.pixel_button = QPushButton("100%")
        self.pixel_button.clicked.connect(lambda: self.canvas.set_zoom(1.0))
        view_bar.addWidget(self.fit_button)
        view_bar.addWidget(self.pixel_button)
        stage.addLayout(view_bar)
        stage.addWidget(self.canvas, 1)
        self.file_info = QLabel()
        self.file_info.setObjectName("fileInfo")
        stage.addWidget(self.file_info)
        self.body.addWidget(stage_widget)

        self.tabs = QStackedWidget()
        self.tabs.setObjectName("toolPages")
        self.tool_navigation = ToolNavigation()
        geometry = QWidget()
        geometry_layout = QVBoxLayout(geometry)
        crop_button = QPushButton("裁剪")
        crop_button.clicked.connect(self.edit_crop)
        geometry_layout.addWidget(crop_button)
        for title, steps in (("顺时针旋转 90°", 1), ("逆时针旋转 90°", -1)):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, delta=steps: self.rotate(delta))
            geometry_layout.addWidget(button)
        self.rotation_input = QDoubleSpinBox()
        self.rotation_input.setRange(-360, 360)
        self.rotation_input.setDecimals(2)
        self.rotation_input.setSingleStep(1)
        self.rotation_input.setSuffix("°")
        self.rotation_input.setKeyboardTracking(False)
        self.rotation_input.setAccessibleName("旋转角度")
        self.rotation_input.valueChanged.connect(self.schedule_preview)
        geometry_layout.addWidget(QLabel("旋转角度（顺时针为正）"))
        geometry_layout.addWidget(self.rotation_input)
        self.crop_rotation_corners = QCheckBox("裁去旋转空角")
        self.crop_rotation_corners.setToolTip("居中裁剪旋转后的画面，保留当前宽高比并去掉空角")
        self.crop_rotation_corners.toggled.connect(self.schedule_preview)
        geometry_layout.addWidget(self.crop_rotation_corners)
        self.flip_x = QCheckBox("水平镜像")
        self.flip_y = QCheckBox("垂直镜像")
        for checkbox in (self.flip_x, self.flip_y):
            geometry_layout.addWidget(checkbox)
            checkbox.toggled.connect(self.schedule_preview)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-45, 45)
        self.angle.setDecimals(1)
        self.angle.setSingleStep(0.1)
        self.angle.setSuffix("°")
        self.angle.valueChanged.connect(self.schedule_preview)
        geometry_layout.addWidget(QLabel("拉直角度"))
        geometry_layout.addWidget(self.angle)
        self.horizontal = SliderRow("水平透视", -100, 100)
        self.vertical = SliderRow("垂直透视", -100, 100)
        for row in (self.horizontal, self.vertical):
            geometry_layout.addWidget(row)
            row.slider.valueChanged.connect(self.schedule_preview)
        self.grid = QCheckBox("显示构图参考线")
        self.grid.toggled.connect(self.update_grid)
        geometry_layout.addWidget(self.grid)
        geometry_layout.addStretch()
        self.add_panel(geometry, "构图")

        self.tone = TonePanel()
        self.auto_button = QPushButton("自动调色")
        self.auto_button.clicked.connect(self.apply_auto)
        self.styles_button = QPushButton("一键调色风格")
        self.styles_menu = QMenu(self.styles_button)
        self.styles_button.setMenu(self.styles_menu)
        self.saved_styles = {}
        try:
            records = json.loads(self.preferences.value("colorFeatures/v1", "{}", type=str))
            for name, record in records.items():
                features = ColorFeatures(**record)
                if np.isfinite(features.vector()).all():
                    self.saved_styles[name] = features
        except (AttributeError, ValueError, TypeError):
            pass
        self.feature_records = json.loads(self.preferences.value("colorFeatures/v2", "{}", type=str))
        self.saved_styles.update(self.feature_records)
        self.delete_style_action = QAction("删除自定义调色风格…", self)
        self.delete_style_action.triggered.connect(self.delete_style)
        self.delete_style_action.setEnabled(bool(self.saved_styles))
        edit_menu.addAction(self.delete_style_action)
        self.styles_menu.aboutToShow.connect(self.build_style_menu)
        self.picker = QPushButton("白平衡吸管")
        self.picker.setCheckable(True)
        self.picker.setToolTip("点击图片中本应为中性灰的区域")
        self.picker.toggled.connect(self.toggle_picker)
        self.tone.layout().insertWidget(0, self.picker)
        self.tone.layout().insertWidget(0, self.auto_button)
        self.tone.layout().insertWidget(1, self.styles_button)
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

        self.filters = FilterPanel(self.preferences, self.pool)
        self.filters.changed.connect(self.schedule_preview)
        self.add_panel(self.filters, "滤镜", scroll=False)

        self.default_text = TextSettings(position="居中", size=5)
        self.text = OverlayPanel(self.default_text, "双击编辑文字")
        self.text.changed.connect(self.schedule_preview)
        self.text.content.installEventFilter(self)
        self.text.selection_requested.connect(self.select_panel_text)
        self.text.add_requested.connect(self.add_text_layer)
        self.text.template_requested.connect(self.add_template_layer)
        self.text.text_required.connect(self.show_text_required_notice)
        self.text.style_edit_started.connect(self.start_history_group)
        self.text.style_edit_finished.connect(self.end_history_group)
        self.add_panel(self.text, "文字")
        self.overlay_scroll = self.tabs.widget(self.tabs.count() - 1)
        self.text_required_notice = QLabel("请先添加文本", self.canvas)
        self.text_required_notice.setObjectName("textRequiredNotice")
        self.text_required_notice.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text_required_notice.hide()
        self.text_required_timer = QTimer(self, singleShot=True, interval=1800)
        self.text_required_timer.timeout.connect(self.text_required_notice.hide)
        # Reserve the scrollbar gutter even on shorter typography tabs.
        self.overlay_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        tools_panel = QWidget()
        tools_layout = QHBoxLayout(tools_panel)
        tools_layout.setContentsMargins(0, 0, 0, 0)
        tools_layout.setSpacing(6)
        tools_layout.addWidget(self.tabs, 1)
        tools_layout.addWidget(self.tool_navigation)
        self.body.addWidget(tools_panel)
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
        self.tabs.currentChanged.connect(self.update_grid)
        self.tool_navigation.setCurrentRow(self.tabs.currentIndex())
        self.tool_navigation.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.select_tool)
        self.update_availability()
        self.update_status()

    def add_panel(self, widget: QWidget, label: str, *, scroll: bool = True) -> None:
        self.tabs.addWidget(DragScrollArea(widget) if scroll else widget)
        self.tool_navigation.addItem(label)

    def select_tool(self, index: int) -> None:
        self.tool_navigation.setCurrentRow(index)
        self.tool_navigation.refresh(self.colors)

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
        self.tab_effect_widget = panel.viewport() if isinstance(panel, DragScrollArea) else panel
        effect = QGraphicsOpacityEffect(self.tab_effect_widget)
        self.tab_effect_widget.setGraphicsEffect(effect)
        self.tab_animation.setTargetObject(effect)
        self.tab_animation.start()

    def toggle_theme(self) -> None:
        name = "light" if self.theme_name == "dark" else "dark"
        animate = (
            self.isVisible()
            and QApplication.isEffectEnabled(Qt.UIEffect.UI_General)
            and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration)
        )
        frame = self.grab() if animate else QPixmap()
        self.theme_reveal.clear()
        self.set_theme(name)
        self.preferences.setValue("theme", name)
        if animate and not frame.isNull():
            origin = self.theme_button.mapTo(self, self.theme_button.rect().center())
            self.theme_reveal.start(frame, origin)

    def resizeEvent(self, event) -> None:
        if hasattr(self, "theme_reveal"):
            self.theme_reveal.clear()
        super().resizeEvent(event)
        if hasattr(self, "text_required_notice") and self.text_required_notice.isVisible():
            self.position_text_required_notice()

    def position_text_required_notice(self) -> None:
        notice = self.text_required_notice
        notice.adjustSize()
        visible_image = self.canvas.image_rect().intersected(self.canvas.rect())
        if visible_image.isEmpty():
            visible_image = self.canvas.rect()
        notice.move(round(visible_image.center().x() - notice.width() / 2), round(visible_image.top()) + 12)

    def show_text_required_notice(self) -> None:
        self.position_text_required_notice()
        self.text_required_notice.show()
        self.text_required_notice.raise_()
        self.text_required_timer.start()

    def set_theme(self, name: str) -> None:
        self.theme_name = name if name in THEMES else "dark"
        name = self.theme_name
        self.colors = THEMES[name]
        self.setStyleSheet(STYLESHEET.substitute(self.colors))
        self.theme_button.set_appearance(name == "light", self.colors["text"])
        self.text.set_theme(self.colors, light=name == "light")
        self.tool_navigation.refresh(self.colors)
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
            self.theme_layout.setContentsMargins(0, 2, unit, 2)
            self.body.setSizes([unit * 44, unit * 19 + self.tool_navigation.width()])
        self.filename.update_text()

    def update_availability(self) -> None:
        loaded = self.original is not None
        self.fit_button.setEnabled(loaded)
        self.pixel_button.setEnabled(loaded)
        self.tabs.setEnabled(loaded)
        self.tool_navigation.setEnabled(loaded)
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
        self.canvas.finish_inline()
        self.original = original
        self.face_analysis = FaceAnalysis(original)
        self.canvas.select_annotation(None)
        self.canvas.zoom = None
        self.picker.setChecked(False)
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
        self.filters.set_source(original, self.face_analysis)
        self.tone.set_histogram(brightness_histogram(to_array(thumbnail)))
        self.face_info.clear()
        self.update_availability()
        self.show_image(False)

    def reset_edits(self) -> None:
        self.canvas.finish_inline()
        self.apply_settings(EditSettings())

    def apply_settings(self, edits: EditSettings) -> None:
        selection = self.canvas.selected_annotation
        selected_text = selection is not None and selection < len(self.text_layers)
        self.restoring = True
        try:
            self.rotation, self.crop = edits.rotation, edits.crop
            self.rotation_input.setValue((edits.rotation * 90 + edits.rotation_angle + 180) % 360 - 180)
            self.crop_rotation_corners.setChecked(edits.crop_rotation_corners)
            self.angle.setValue(edits.geometry.angle)
            self.horizontal.slider.setValue(edits.geometry.horizontal)
            self.vertical.slider.setValue(edits.geometry.vertical)
            self.flip_x.setChecked(edits.geometry.mirror_x)
            self.flip_y.setChecked(edits.geometry.mirror_y)
            self.tone.set_settings(edits.tone)
            for row, value in zip(self.detail_controls, (edits.smooth, edits.sharpen, edits.dehaze, edits.beauty)):
                row.slider.setValue(value)
            self.filters.set_settings(edits.image_filter, edits.face_filter)
            self.text_layers = edits.texts
            self.active_text_index = min(self.active_text_index, max(0, len(edits.texts) - 1))
            self.text.set_settings(edits.texts[self.active_text_index] if edits.texts else self.default_text)
        finally:
            self.restoring = False
        self.schedule_preview()
        if selected_text:
            self.canvas.select_annotation(self.active_text_index if edits.texts else None)

    def start_history_group(self) -> None:
        self.gesture_start = self.current_edits

    def end_history_group(self) -> None:
        previous = self.gesture_start
        self.gesture_start = None
        if previous is not None and previous != self.current_edits:
            self.record_edit(previous)
            self.update_availability()
        if (previous is not None and self.canvas.zoom is not None and not self.preview_pending
                and self.edited_preview.size() != self.canvas.source_size):
            self.start_preview(full=True)

    def record_edit(self, previous: EditSettings) -> None:
        self.history.append(previous)
        self.redo_history.clear()

    def undo(self) -> None:
        self.canvas.finish_inline()
        self.end_history_group()
        self.restore_history(self.history, self.redo_history)

    def redo(self) -> None:
        self.canvas.finish_inline()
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
        previous = self.current_edits.geometry
        rotated_geometry = replace(previous, mirror_x=previous.mirror_y, mirror_y=previous.mirror_x,
                                   horizontal=-steps * previous.vertical, vertical=steps * previous.horizontal)
        self.apply_settings(replace(self.current_edits, rotation=self.rotation, crop=self.crop,
                                    geometry=rotated_geometry))

    def edit_crop(self) -> None:
        rotated = rotate_right_angles(self.original, self.rotation)
        height, width = rotated.shape[:2]
        dialog = CropDialog(to_qimage(resize_for_preview(rotated)), self.crop, self, source_size=QSize(width, height))
        if self.current_edits.geometry != Corrections() or self.current_edits.rotation_angle:
            dialog.setWindowTitle("裁剪原始画幅（裁剪后应用构图调整）")
        dialog.canvas.colors = self.colors
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.crop = dialog.canvas.box
            self.schedule_preview()
        dialog.deleteLater()

    def settings(self) -> EditSettings:
        layers = list(self.text_layers)
        text = self.text.settings()
        if layers:
            layers[self.active_text_index] = text
        image_filter, face_filter = self.filters.settings()
        return EditSettings(
            rotation=self.rotation, crop=self.crop, tone=self.tone.settings(),
            smooth=self.smooth.slider.value(), sharpen=self.sharpen.slider.value(),
            dehaze=self.dehaze.slider.value(), beauty=self.beauty.slider.value(),
            texts=tuple(layers),
            geometry=Corrections(self.angle.value(), self.horizontal.slider.value(), self.vertical.slider.value(),
                                 self.flip_x.isChecked(), self.flip_y.isChecked()),
            rotation_angle=round((self.rotation_input.value() - self.rotation * 90 + 180) % 360 - 180, 2),
            crop_rotation_corners=self.crop_rotation_corners.isChecked(),
            image_filter=image_filter, face_filter=face_filter,
        )

    def update_grid(self):
        self.canvas.grid = self.grid.isChecked() and self.tabs.currentIndex() == 0
        if self.tabs.currentIndex() != 1:
            self.picker.setChecked(False)
        if self.tabs.currentWidget() is not self.overlay_scroll:
            self.canvas.finish_inline()
            self.canvas.select_annotation(None)
        self.canvas.update()

    def toggle_picker(self, enabled):
        self.canvas.picking = enabled
        self.canvas.sync_text_actions()
        self.canvas.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update_status()

    def cropped_original(self):
        return crop_to_box(rotate_right_angles(self.original, self.rotation), self.crop)

    def analysis_image(self):
        return correct_geometry(resize_for_preview(self.cropped_original(), 800), self.current_edits.geometry)

    def apply_auto(self):
        tone = auto_tone(self.analysis_image(), self.current_edits.tone)
        self.apply_settings(replace(self.current_edits, tone=tone))

    def build_style_menu(self):
        self.styles_menu.clear()
        for group in (LOOKS, self.saved_styles):
            for name, features in group.items():
                action = self.styles_menu.addAction(name)
                action.triggered.connect(lambda checked=False, target=features: self.apply_style(target))
            if group:
                self.styles_menu.addSeparator()
        self.styles_menu.addAction("记录当前调色特征…", self.save_style)
        self.styles_menu.addAction(self.delete_style_action)

    def delete_style(self):
        if not self.saved_styles:
            return
        dialog = QInputDialog(self)
        dialog.setWindowTitle("删除自定义调色风格")
        dialog.setLabelText("选择要删除的风格")
        dialog.setComboBoxItems(list(self.saved_styles))
        dialog.setComboBoxEditable(False)
        dialog.setOkButtonText("删除")
        dialog.setCancelButtonText("取消")
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        name = dialog.textValue()
        dialog.deleteLater()
        if not accepted or name not in self.saved_styles:
            return
        for key in ("colorFeatures/v1", "colorFeatures/v2"):
            records = json.loads(self.preferences.value(key, "{}", type=str))
            if name in records:
                del records[name]
                self.preferences.setValue(key, json.dumps(records, ensure_ascii=False))
        self.feature_records.pop(name, None)
        del self.saved_styles[name]
        self.delete_style_action.setEnabled(bool(self.saved_styles))

    def apply_style(self, target):
        image = self.analysis_image()
        tone = match_style(image, target) if isinstance(target, ColorFeatures) else restore_style(image, target)
        self.apply_settings(replace(self.current_edits, tone=tone))

    def save_style(self):
        name, accepted = QInputDialog.getText(self, "记录当前调色特征", "风格名称")
        name = name.strip()
        if not accepted or not name:
            return
        if name in LOOKS or name in self.saved_styles:
            QMessageBox.information(self, "名称已使用", "请使用不同的风格名称。")
            return
        record = record_style(self.analysis_image(), self.current_edits.tone)
        self.saved_styles[name] = self.feature_records[name] = record
        self.delete_style_action.setEnabled(True)
        self.preferences.setValue("colorFeatures/v2", json.dumps(self.feature_records, ensure_ascii=False))

    def sample_white_balance(self, u, v):
        if self.preview_pending or self.preview_error:
            return
        image = self.analysis_image()
        h, w = image.shape[:2]
        edits = self.current_edits
        matrix, (out_w, out_h) = rotation_matrix(w, h, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
        point = np.array([u * out_w - 0.5, v * out_h - 0.5])
        source_x, source_y = matrix[:, :2].T @ (point - matrix[:, 2])
        x, y = round(source_x), round(source_y)
        if not (0 <= x < w and 0 <= y < h):
            self.statusBar().showMessage("请在照片区域内取样", 2000)
            return
        r, g, b = image[max(0,y-2):y+3, max(0,x-2):x+3].mean(axis=(0,1)) / 255
        tone = self.current_edits.tone
        gain = 2 ** (tone.exposure / 50 + tone.contrast / 75)
        temperature = int(np.clip(round((b-r)*200*gain), -100, 100))
        tint = int(np.clip(round((g-(r+b)/2)*250*gain), -100, 100))
        self.picker.setChecked(False)
        self.apply_settings(replace(self.current_edits, tone=replace(tone, temperature=temperature, tint=tint)))

    def select_panel_text(self) -> None:
        if self.restoring or not self.text_layers:
            return
        self.canvas.select_annotation(self.active_text_index)

    def select_text_layer(self, index: int) -> None:
        if not 0 <= index < len(self.text_layers) or index == self.active_text_index:
            return
        self.active_text_index = index
        self.restoring = True
        try:
            self.text.set_settings(self.text_layers[index])
        finally:
            self.restoring = False

    def add_text_layer(self) -> None:
        self.add_template_layer(replace(self.default_text, content="双击编辑文字"))
        self.edit_annotation(self.active_text_index)
        self.canvas.inline_editor.selectAll()

    def add_template_layer(self, settings: TextSettings) -> None:
        if self.original is None:
            return
        self.canvas.finish_inline()
        edits = self.settings()
        self.active_text_index = len(edits.texts)
        self.apply_settings(replace(edits, texts=(*edits.texts, settings)))
        self.canvas.select_annotation(self.active_text_index)

    def change_inline_text(self, text: str) -> None:
        if self.text.content.toPlainText() != text:
            self.text.content.setPlainText(text)

    def copy_text_layer(self) -> None:
        index = self.canvas.selected_annotation
        if index is None or not 0 <= index < len(self.text_layers):
            return
        self.canvas.finish_inline()
        edits = self.settings()
        self.active_text_index = len(edits.texts)
        self.apply_settings(replace(edits, texts=(*edits.texts, edits.texts[index])))

    def delete_text_layer(self) -> None:
        index = self.canvas.selected_annotation
        if index is None or not 0 <= index < len(self.text_layers):
            return
        self.canvas.finish_inline()
        edits = self.settings()
        self.active_text_index = index
        self.apply_settings(replace(edits, texts=edits.texts[:index] + edits.texts[index + 1:]))

    def edit_annotation(self, index: int) -> None:
        if not 0 <= index < len(self.text_layers):
            return
        self.tabs.setCurrentWidget(self.overlay_scroll)
        if self.text.text_tabs.currentIndex() == 0:
            self.text.text_tabs.setCurrentIndex(2)
        self.select_text_layer(index)
        self.canvas.begin_inline(index)

    def resize_annotation(self, index: int, size: int, u: float, v: float) -> None:
        self.select_text_layer(index)
        self.text.set_position("自定义", (u, v))
        self.text.size_input.setValue(size)

    def move_annotation(self, index: int, u: float, v: float) -> None:
        self.select_text_layer(index)
        self.text.set_position("自定义", (u, v))
        self.schedule_preview()

    def schedule_preview(self) -> None:
        if self.original is None or self.restoring:
            return
        edits = self.settings()
        self.text_layers = edits.texts
        self.text.set_has_text_layers(bool(edits.texts))
        if edits.texts:
            self.text_required_timer.stop()
            self.text_required_notice.hide()
        self.canvas.set_annotations(*edits.texts)
        if edits != self.current_edits:
            previous = self.current_edits
            if self.gesture_start is None:
                self.record_edit(previous)
            self.current_edits = edits
            self.update_availability()
            if replace(edits, texts=previous.texts) == previous:
                return
        self.revision += 1
        self.preview_pending = True
        self.preview_error = ""
        self.clear_export_message()
        if self.preview_task is None and not self.preview_timer.isActive():
            self.preview_timer.start()

    def start_preview(self, full=False) -> None:
        if self.preview_task is None and not self.closing:
            self.preview_pending = True
            self.preview_task = RenderTask(self.revision, self.original, self.current_edits,
                                           full_preview=full, face_analysis=self.face_analysis)
            self.preview_task.signals.finished.connect(self.finish_preview)
            self.pool.start(self.preview_task)

    def finish_preview(self, revision, output, faces, error) -> None:
        task = self.preview_task
        self.preview_task = None
        if self.closing:
            return
        same_frame = (task.original is self.original and task.settings.rotation == self.rotation
                      and task.settings.crop == self.crop
                      and task.settings.rotation_angle == self.current_edits.rotation_angle
                      and task.settings.crop_rotation_corners == self.current_edits.crop_rotation_corners)
        if same_frame and not error:
            self.edited_preview, histogram = output
            self.tone.set_histogram(histogram)
            self.show_image(self.compare.isDown())
            if task.settings.beauty:
                self.face_info.setText(f"检测到 {faces} 张人脸" if faces else "未检测到人脸")
            else:
                self.face_info.clear()
            if task.settings.face_filter == self.current_edits.face_filter:
                self.filters.set_face_count(faces if task.settings.uses_face_filter() else None)
        if revision != self.revision:
            self.start_preview()
        elif (not error and not task.full_preview and self.canvas.zoom is not None
              and self.gesture_start is None and self.edited_preview.size() != self.canvas.source_size):
            self.start_preview(full=True)
        else:
            self.preview_pending = False
            self.preview_error = error
            if error:
                self.face_info.clear()
                self.filters.set_face_count(None)
            self.update_status()

    def show_image(self, compare: bool) -> None:
        if compare:
            self.canvas.finish_inline()
        self.canvas.show_annotations = not compare
        image = self.original_preview if compare else self.edited_preview
        self.canvas.set_image(image)
        self.stage_label.setText("原图" if compare else "预览")
        if self.original is not None:
            height, width = self.original.shape[:2]
            w, h = (width, height) if compare else output_size(width, height, self.current_edits)
            self.canvas.source_size = QSize(w, h)
            if compare and self.canvas.zoom is not None:
                self.canvas.set_image(to_qimage(self.original))
            self.file_info.setText(f"原图 {width} × {height}")
            self.canvas.sync_inline()
            if self.text_required_notice.isVisible():
                self.position_text_required_notice()

    def export_image(self) -> None:
        if self.original is None or self.export_task is not None:
            return
        dialog = ExportDialog(self.original, self.current_edits, self.pool, self,
                              face_analysis=self.face_analysis)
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
        self.export_task = RenderTask(self.revision, self.original, self.settings(), path, encoded=data,
                                      face_analysis=self.face_analysis)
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
        elif self.canvas.picking:
            message = "点击图片中的中性灰区域取样"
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
