from collections import deque
from dataclasses import replace
from functools import partial
from os.path import abspath
from pathlib import Path
import json
import numpy as np

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPropertyAnimation, QSettings, QSignalBlocker, QSize, QThreadPool, QTimer, Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QAction, QColor, QImage, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMenuBar, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QStackedWidget,
    QStyle, QTextEdit, QVBoxLayout, QWidget,
)

from cutout.matte import CutoutStage
from cutout.panel import CutoutPanel
from detail.repair import MAX_BRUSH_DIAMETER, RepairStroke
from detail.repair_brush import DEFAULT_BRUSH_DIAMETER
from fileio.drafts import DRAFT_FILTER, DRAFT_SUFFIX, load_draft, save_draft
from fileio.images import IMAGE_FILTER, format_file_size, load_image, to_array, to_qimage
from filters.panel import FilterPanel
from geometry.crop_dialog import CropDialog
from geometry.operations import (
    Corrections, resize_for_preview, rotate_right_angles, rotation_matrix,
)
from overlay.annotations import TextSettings, place_new_annotation
from overlay.panel import OverlayPanel
from tone.local_panel import LocalTonePanel
from tone.panel import TonePanel
from tone.adjustments import auto_tone
from tone.styles import LOOKS, ColorFeatures, fit_style, record_style
from .animated_menu import AnimatedDropdownButton, AnimatedMenuBarMenu
from .batch_dialog import BatchExportDialog
from .confirmation_dialog import ConfirmationDialog
from .parameter_groups import ParameterGroups, group_names
from .preview import PreviewCanvas
from .export_dialog import ExportDialog
from .i18n import LANGUAGES, UiText, set_language, tr
from .pipeline import FULL_FRAME, EditSettings, FaceAnalysis, color_analysis_image, output_size, source_projection
from .preview_cache import PreviewCache
from .settings_page import SettingsPage
from .theme import (
    COLOR_STYLES, DEFAULT_ACCENT, DEFAULT_COLOR_STYLE, STYLESHEET, THEME_MODES,
    apply_window_caption, normalize_accent, theme_colors,
)
from .theme_page import ThemePage
from .theme_transition import ThemeButton, ThemeFade, motion_enabled
from .tool_navigation import (
    COMPACT_NAVIGATION_WIDTH, NAVIGATION_ICON_INSET, SidebarToggle, ToolNavigation, ToolPanelViewport, tool_icon,
)
from .widgets import (
    CheckBox, CompareButton, DefaultSlider, DragScrollArea, DropdownBox, ElidedLabel, GeometryButton,
    OpenImageButton, SliderRow, panel_heading,
)
from .worker import CutoutTask, RenderTask, brightness_histogram
from .workspace_routes import WorkspaceRoutes


FINE_ROTATION_LIMIT = 45
REPAIR_HELP = "点击或拖过污点，松开后应用修复。\n放大后按住 Shift 拖动可平移。\nCtrl+Z 撤销上一笔。"


class EditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.preferences = QSettings("ShowPicture", "ShowPicture")
        set_language("zh_CN")
        self.language = "zh_CN"
        self.original = None
        self.face_analysis = None
        self.preview_caches = {}
        self.source_path = None
        self.source_bytes = None
        self.beauty_face_count = None
        self.draft_path = None
        self.saved_draft_edits = EditSettings()
        self.draft_source_changed = False
        self.original_preview = QImage()
        self.edited_preview = QImage()
        self.edited_composition = None
        self.edited_full_preview = False
        self.split_frames = {}
        self.split_before = None
        self.rotation = 0
        self.straighten_angle = 0
        self.crop = FULL_FRAME
        self.crop_ratio = None
        self.revision = 0
        self.preview_task = None
        self.export_task = None
        self.cutout_task = None
        self.discard_cutout_result = False
        self.preview_pending = False
        self.preview_error = ""
        self.file_message = None
        self.compare_key_held = False
        self.closing = False
        self.confirmation = None
        self.history = deque(maxlen=60)
        self.redo_history = deque(maxlen=60)
        self.current_edits = EditSettings()
        self.copied_parameters = {}
        self.export_queue: dict[Path, EditSettings] = {}
        self.last_exported_edits = None
        self.text_layers = ()
        self.repair_strokes = ()
        self.active_text_index = 0
        self.restoring = False
        self.gesture_start = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.preview_timer = QTimer(self, singleShot=True, interval=16)
        self.preview_timer.timeout.connect(self.start_preview)
        self.file_message_timer = QTimer(self, singleShot=True, interval=9000)
        self.file_message_timer.timeout.connect(self.clear_file_message)
        self.status_hint_timer = QTimer(self, singleShot=True, interval=2000)
        self.status_hint_timer.timeout.connect(self.update_status)
        self.build_ui()
        self.ui_text = UiText(self)
        self.theme_page = ThemePage()
        self.theme_page.back_requested.connect(lambda: self.show_settings_page(self.tools))
        self.theme_page.mode_requested.connect(self.apply_theme)
        self.theme_page.accent_requested.connect(lambda accent: self.apply_theme(self.theme_mode, accent))
        self.theme_page.style_requested.connect(lambda style: self.apply_theme(self.theme_mode, color_style=style))
        self.theme_page.pure_black_requested.connect(lambda pure: self.apply_theme(self.theme_mode, pure_black=pure))
        self.workspace.set_theme_route(self.tools, self.theme_page)
        self.workspace.currentChanged.connect(self.activate_workspace_page)
        QApplication.instance().installEventFilter(self)
        self.theme_fade = ThemeFade(self)
        self.theme_accent = normalize_accent(self.preferences.value("themeAccent", DEFAULT_ACCENT, type=str)) or DEFAULT_ACCENT
        color_style = self.preferences.value("themeColorStyle", DEFAULT_COLOR_STYLE, type=str)
        self.theme_color_style = color_style if color_style in COLOR_STYLES else DEFAULT_COLOR_STYLE
        self.theme_pure_black = self.preferences.value("themePureBlack", False, type=bool)
        self.set_theme(self.preferences.value("theme", "dark", type=str))
        QApplication.styleHints().colorSchemeChanged.connect(self.sync_system_theme, Qt.ConnectionType.QueuedConnection)
        self.apply_language(self.preferences.value("language", "zh_CN", type=str), persist=False)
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
        self.bar_layout = QHBoxLayout(toolbar)
        self.bar_layout.setSpacing(8)
        self.filename = ElidedLabel()
        self.filename.setObjectName("filename")
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.open_button = OpenImageButton()
        self.open_button.clicked.connect(self.open_image)
        self.compare = CompareButton()
        self.compare.pressed.connect(self.update_comparison)
        self.compare.released.connect(self.update_comparison)
        self.split_compare = CompareButton(split=True)
        self.split_compare.toggled.connect(self.toggle_split_comparison)
        menu_bar = QMenuBar(toolbar)
        menu_bar.setNativeMenuBar(False)
        menu_bar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        file_menu = AnimatedMenuBarMenu("文件", menu_bar)
        menu_bar.addMenu(file_menu)
        self.open_action = file_menu.addAction("打开图片", self.open_image)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_shortcut = self.open_action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        file_menu.addAction("打开草稿…", self.open_draft)
        self.save_draft_action = file_menu.addAction("保存草稿", self.save_draft)
        self.save_draft_action.setShortcut(QKeySequence.StandardKey.Save)
        file_menu.addSeparator()
        self.export_action = file_menu.addAction("导出图片…", self.export_image)
        self.export_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.batch_export_action = file_menu.addAction("批量导出…", self.open_batch_export)
        file_menu.addSeparator()
        self.enqueue_action = file_menu.addAction("加入导出队列", self.enqueue_current_image)
        self.enqueue_action.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.export_queue_action = file_menu.addAction("导出队列…", self.open_export_queue)
        edit_menu = AnimatedMenuBarMenu("编辑", menu_bar)
        menu_bar.addMenu(edit_menu)
        self.undo_action = edit_menu.addAction("撤销", self.undo)
        self.undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self.redo_action = edit_menu.addAction("重做", self.redo)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        edit_menu.addSeparator()
        self.copy_parameters_action = edit_menu.addAction("复制编辑参数…", self.copy_parameters)
        self.paste_parameters_action = edit_menu.addAction("粘贴编辑参数", self.paste_parameters)
        edit_menu.addSeparator()
        self.reset_action = edit_menu.addAction("重置编辑", self.reset_edits)
        self.theme_button = ThemeButton()
        self.theme_button.clicked.connect(self.toggle_theme)
        self.export_button = QPushButton("导出")
        self.export_button.setObjectName("primary")
        self.export_button.clicked.connect(self.export_image)
        self.bar_layout.addWidget(menu_bar)
        self.bar_layout.addWidget(self.filename, 1)
        for button in (self.open_button, self.compare, self.split_compare, self.export_button, self.theme_button):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.bar_layout.addWidget(self.open_button)
        self.bar_layout.addWidget(self.compare)
        self.bar_layout.addWidget(self.split_compare)
        self.bar_layout.addSpacing(4)
        self.bar_layout.addWidget(self.export_button)
        self.bar_layout.addSpacing(14)
        self.bar_layout.addWidget(self.theme_button)
        layout.addWidget(toolbar)

        self.workspace = WorkspaceRoutes()
        self.body = QWidget()
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        self.canvas = PreviewCanvas("")
        self.canvas.setAccessibleName("图像画布")
        self.canvas.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.canvas.resolution_changed.connect(self.change_preview_resolution)
        self.canvas.zoom_changed.connect(self.update_zoom_controls)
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
        body_layout.addWidget(self.canvas, 1)

        self.tabs = QStackedWidget()
        self.tabs.setObjectName("toolPages")
        self.tabs.setFixedWidth(320)
        self.tool_navigation = ToolNavigation()
        self.add_panel(self.build_geometry_panel(), "构图")

        self.tone = TonePanel(self.preferences)
        self.auto_button = QPushButton("自动调色")
        self.auto_button.clicked.connect(self.apply_auto)
        self.styles_button = AnimatedDropdownButton("一键调色风格")
        self.styles_menu = self.styles_button.menu()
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
        self.styles_menu.preparing.connect(self.build_style_menu)
        self.picker = self.tone.picker
        self.picker.toggled.connect(self.toggle_picker)
        tone_tools = QHBoxLayout()
        tone_tools.addWidget(self.auto_button, 1)
        tone_tools.addWidget(self.styles_button, 1)
        self.tone.layout().insertLayout(0, tone_tools)
        self.tone.changed.connect(self.schedule_preview)
        self.add_panel(self.tone, "调色")
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.addWidget(panel_heading("图像增强"))
        self.denoise = SliderRow("降噪", 0, 100)
        self.denoise.slider.setToolTip("减少颗粒噪点，尽量保留图像边缘")
        self.smooth = SliderRow("平滑", 0, 100)
        self.sharpen = SliderRow("锐化", 0, 100)
        self.dehaze = SliderRow("去雾", 0, 100)
        self.beauty = SliderRow("人脸磨皮", 0, 100)
        self.face_info = QLabel()
        self.face_info.setWordWrap(True)
        self.detail_controls = (self.denoise, self.smooth, self.sharpen, self.dehaze, self.beauty)
        for row in self.detail_controls[:-1]:
            detail_layout.addWidget(row)
        detail_layout.addSpacing(8)
        detail_layout.addWidget(panel_heading("人像"))
        detail_layout.addWidget(self.beauty)
        for row in self.detail_controls:
            row.slider.valueChanged.connect(self.schedule_preview)
        detail_layout.addWidget(self.face_info)
        detail_layout.addStretch()
        self.add_panel(detail, "细节")

        self.filters = FilterPanel(self.preferences, self.pool)
        self.filters.changed.connect(self.schedule_preview)
        self.add_panel(self.filters, "滤镜", scroll=False)

        self.default_text = TextSettings(position="居中", size=5)
        self.text = OverlayPanel(self.default_text, "双击编辑文字")
        self.text.changed.connect(self.schedule_preview)
        self.text.selection_requested.connect(self.select_panel_text)
        self.text.add_requested.connect(self.add_text_layer)
        self.text.template_requested.connect(self.add_template_layer)
        self.text.text_required.connect(self.show_text_required_notice)
        self.text.layer_requested.connect(self.select_layer_from_panel)
        self.text.layer_visibility_changed.connect(self.set_text_layer_visibility)
        self.text.layer_move_requested.connect(self.move_text_layer)
        self.text.style_edit_started.connect(self.start_history_group)
        self.text.style_edit_finished.connect(self.end_history_group)
        self.add_panel(self.text, "文字")
        self.overlay_scroll = self.tabs.widget(self.tabs.count() - 1)
        self.local_tone = LocalTonePanel()
        self.add_panel(self.local_tone, "局部调色")
        self.local_tone_page = self.tabs.widget(self.tabs.count() - 1)
        self.local_tone.changed.connect(self.schedule_preview)
        self.local_tone.view_changed.connect(self.sync_local_mask)
        self.canvas.mask_drag_started.connect(self.start_history_group)
        self.canvas.mask_moved.connect(self.local_tone.replace_active)
        self.canvas.mask_drag_finished.connect(self.end_history_group)
        self.canvas.repair_completed.connect(self.add_repair_stroke)
        repair = QWidget()
        repair_layout = QVBoxLayout(repair)
        self.repair_help = QLabel(REPAIR_HELP)
        self.repair_help.setObjectName("fileInfo")
        self.repair_help.setWordWrap(True)
        repair_layout.addWidget(self.repair_help)
        self.repair_diameter = SliderRow("笔刷直径", 1, MAX_BRUSH_DIAMETER, DEFAULT_BRUSH_DIAMETER, suffix=" px")
        self.repair_diameter.slider.setToolTip("按原图像素计量，随画布缩放显示。")
        self.repair_diameter.slider.valueChanged.connect(self.canvas.set_repair_diameter)
        repair_layout.addWidget(self.repair_diameter)
        repair_layout.addStretch()
        self.add_panel(repair, "污点修复")
        self.repair_page = self.tabs.widget(self.tabs.count() - 1)
        self.cutout = CutoutPanel()
        self.cutout.requested.connect(self.start_cutout)
        self.cutout.changed.connect(self.schedule_preview)
        self.add_panel(self.cutout, "抠图换底")
        self.tools_index = self.tool_navigation.count()
        self.tool_navigation.add_tool("工具")
        self.tools = SettingsPage()
        self.tools.back_requested.connect(self.return_to_editor)
        self.tools.language_requested.connect(self.apply_language)
        self.tools.theme_requested.connect(self.open_theme_settings)
        self.workspace.addWidget(self.body)
        self.workspace.addWidget(self.tools)
        self.text_required_notice = QLabel("请先添加文本", self.canvas)
        self.text_required_notice.setObjectName("textRequiredNotice")
        self.text_required_notice.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text_required_notice.hide()
        self.text_required_timer = QTimer(self, singleShot=True, interval=1800)
        self.text_required_timer.timeout.connect(self.text_required_notice.hide)
        self.tool_panel = ToolPanelViewport(self.tabs)
        self.tool_panel_open = True
        body_layout.addWidget(self.tool_panel)
        content = QHBoxLayout()
        content.setSpacing(0)
        content.addWidget(self.workspace, 1)
        content.addWidget(self.tool_navigation)
        self.sidebar_toggle = SidebarToggle()
        self.sidebar_toggle.toggled.connect(self.set_sidebar_expanded)
        sidebar_header = QHBoxLayout()
        sidebar_header.setContentsMargins(0, 8, NAVIGATION_ICON_INSET - self.sidebar_toggle.width() // 2, 0)
        sidebar_header.addStretch()
        sidebar_header.addWidget(self.sidebar_toggle, alignment=Qt.AlignmentFlag.AlignTop)
        main = QGridLayout()
        main.addLayout(content, 0, 0)
        main.addLayout(sidebar_header, 0, 0)
        layout.addLayout(main, 1)
        self.sidebar_animation = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=230)
        self.sidebar_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.sidebar_animation.valueChanged.connect(self.update_sidebar_frame)
        self.sidebar_animation.finished.connect(self.finish_sidebar_transition)
        self.status_bar = self.build_status_bar()
        layout.addWidget(self.status_bar)

        self.sliders = self.tabs.findChildren(DefaultSlider)
        for slider in self.sliders:
            if slider is self.repair_diameter.slider:
                continue
            slider.sliderPressed.connect(self.start_history_group)
            slider.sliderReleased.connect(self.end_history_group)
        self.tone.curve.editing_started.connect(self.start_history_group)
        self.tone.curve.editing_finished.connect(self.end_history_group)
        self.tab_effect_widget = None
        self.tab_animation = QPropertyAnimation(parent=self, propertyName=b"opacity", duration=50)
        self.tab_animation.setStartValue(0.72)
        self.tab_animation.setEndValue(1.0)
        self.tab_animation.finished.connect(self.clear_tab_effect)
        self.tool_navigation.set_active_tool(self.tabs.currentIndex(), True)
        self.tool_navigation.tool_requested.connect(self.toggle_tool_panel)
        self.tabs.currentChanged.connect(lambda _: self.set_tool_panel_visible(True))
        self.tabs.currentChanged.connect(self.animate_tab)
        self.update_availability()
        self.update_zoom_controls()
        self.update_status()

    def build_geometry_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.crop_button = QPushButton("裁剪")
        self.crop_button.clicked.connect(self.edit_crop)
        layout.addWidget(self.crop_button)
        layout.addSpacing(10)

        actions = QGridLayout()
        actions.addWidget(panel_heading("旋转"), 0, 0, 1, 2)
        actions.addWidget(panel_heading("镜像"), 0, 2, 1, 2)
        clockwise = GeometryButton("顺时针旋转 90°", mirror=False)
        counterclockwise = GeometryButton("逆时针旋转 90°", mirror=False, reversed=True)
        clockwise.clicked.connect(lambda: self.rotate(1))
        counterclockwise.clicked.connect(lambda: self.rotate(-1))
        self.flip_x = GeometryButton("水平镜像", mirror=True)
        self.flip_y = GeometryButton("垂直镜像", mirror=True, reversed=True)
        self.geometry_buttons = (clockwise, counterclockwise, self.flip_x, self.flip_y)
        for column, button in enumerate(self.geometry_buttons):
            actions.addWidget(button, 1, column)
            actions.setColumnStretch(column, 1)
        self.flip_x.toggled.connect(self.schedule_preview)
        self.flip_y.toggled.connect(self.schedule_preview)
        layout.addLayout(actions)

        self.rotation_adjust = SliderRow("微调角度", -FINE_ROTATION_LIMIT, FINE_ROTATION_LIMIT, decimals=1, suffix="°")
        self.rotation_adjust.slider.setToolTip("顺时针为正，可用来拉直画面")
        self.rotation_adjust.slider.valueChanged.connect(self.schedule_preview)
        layout.addWidget(self.rotation_adjust)
        self.crop_rotation_corners = CheckBox("裁去旋转空角")
        self.crop_rotation_corners.setToolTip("居中裁剪旋转后的画面，保留当前宽高比并去掉空角")
        self.crop_rotation_corners.toggled.connect(self.schedule_preview)
        layout.addWidget(self.crop_rotation_corners)

        layout.addSpacing(10)
        layout.addWidget(panel_heading("透视"))
        self.horizontal = SliderRow("水平透视", -100, 100)
        self.vertical = SliderRow("垂直透视", -100, 100)
        for row in (self.horizontal, self.vertical):
            layout.addWidget(row)
            row.slider.valueChanged.connect(self.schedule_preview)

        layout.addSpacing(10)
        self.grid = CheckBox("显示构图参考线")
        self.grid.toggled.connect(self.update_grid)
        layout.addWidget(self.grid)
        layout.addStretch()
        return panel

    def build_status_bar(self) -> QWidget:
        status_bar = QWidget()
        status_bar.setObjectName("bottomBar")
        self.status_layout = QHBoxLayout(status_bar)
        self.status_layout.setSpacing(8)
        self.file_info = QLabel()
        self.status_layout.addWidget(self.file_info)
        self.status_layout.addStretch(1)

        self.status_progress = QProgressBar()
        self.status_progress.setAccessibleName("处理进度")
        self.status_progress.setRange(0, 0)
        self.status_progress.setTextVisible(False)
        self.status_progress.setFixedSize(30, 4)
        self.status_layout.addWidget(self.status_progress)
        self.status_label = ElidedLabel()
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_layout.addWidget(self.status_label)

        self.fit_button = QPushButton("适应窗口")
        self.fit_button.clicked.connect(lambda: self.canvas.set_zoom(None))
        self.status_layout.addWidget(self.fit_button)
        zoom_divider = QWidget()
        zoom_divider.setObjectName("zoomDivider")
        zoom_divider.setFixedSize(1, 14)
        self.status_layout.addWidget(zoom_divider, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.zoom_out = QPushButton("−")
        self.zoom_out.clicked.connect(lambda: self.canvas.step_zoom(-1))
        self.pixel_button = QPushButton()
        self.pixel_button.clicked.connect(lambda: self.canvas.set_zoom(1.0))
        self.zoom_in = QPushButton("+")
        self.zoom_in.clicked.connect(lambda: self.canvas.step_zoom(1))

        zoom_controls = QHBoxLayout()
        zoom_controls.setSpacing(2)
        for button, hint in (
            (self.fit_button, "适应窗口"), (self.zoom_out, "缩小"),
            (self.pixel_button, "恢复到 100%"), (self.zoom_in, "放大"),
        ):
            button.setToolTip(hint)
            button.setAccessibleName(hint)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        for button in (self.zoom_out, self.pixel_button, self.zoom_in):
            zoom_controls.addWidget(button)
        self.status_layout.addLayout(zoom_controls)
        return status_bar

    def add_panel(self, widget: QWidget, label: str, *, scroll: bool = True) -> None:
        if scroll:
            widget.layout().setContentsMargins(16, 16, 16, 16)
            page = DragScrollArea(widget)
        else:
            page = widget
        self.tabs.addWidget(page)
        self.tool_navigation.add_tool(label)

    def toggle_tool_panel(self, index: int) -> None:
        if index == self.tools_index:
            if self.workspace.currentWidget() is self.body:
                self.show_settings_page(self.tools)
            else:
                self.return_to_editor()
            return
        if self.original is None:
            return
        if self.workspace.currentWidget() is not self.body:
            self.return_to_editor()
            if index == self.tabs.currentIndex():
                self.set_tool_panel_visible(True)
                return
        if index == self.tabs.currentIndex():
            self.set_tool_panel_visible(not self.tool_panel_open)
        else:
            self.tabs.setCurrentIndex(index)

    def set_tool_panel_visible(self, visible: bool, *, animate=False) -> None:
        self.tool_panel_open = visible
        if visible or not animate:
            self.tabs.setVisible(visible)
        if not animate:
            self.sidebar_panel_start = self.tabs.width() if visible else 0
            self.tool_panel.setFixedWidth(self.sidebar_panel_start)
        if self.workspace.currentWidget() is self.body:
            self.update_editor_tool_selection()
        if visible and self.tabs.currentWidget() is self.repair_page:
            self.split_compare.setChecked(False)
        self.update_grid()

    def update_editor_tool_selection(self):
        self.tool_navigation.set_active_tool(
            self.tabs.currentIndex(), self.tool_panel_open, keep_selected=not self.sidebar_toggle.isChecked(),
        )

    def set_sidebar_expanded(self, expanded: bool) -> None:
        self.sidebar_toggle.update_hint()
        if not expanded and self.tabs.isAncestorOf(QApplication.focusWidget()):
            self.sidebar_toggle.setFocus()
        self.sidebar_animation.stop()
        self.sidebar_rail_start = self.tool_navigation.expansion
        self.sidebar_panel_start = self.tool_panel.width()
        animate = self.isVisible() and motion_enabled(self)
        self.tool_panel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, animate)
        self.set_tool_panel_visible(expanded, animate=animate)
        if animate:
            with QSignalBlocker(self.sidebar_animation):
                self.sidebar_animation.setCurrentTime(0)
            self.sidebar_animation.start()
        else:
            self.update_sidebar_frame(1.0)
            self.finish_sidebar_transition()

    def update_sidebar_frame(self, progress):
        rail_target = int(self.sidebar_toggle.isChecked())
        panel_target = self.tabs.width() if self.tool_panel_open else 0
        self.tool_navigation.set_expansion(self.sidebar_rail_start + (rail_target - self.sidebar_rail_start) * progress)
        self.tool_panel.setFixedWidth(round(self.sidebar_panel_start + (panel_target - self.sidebar_panel_start) * progress))

    def finish_sidebar_transition(self):
        self.tabs.setVisible(self.tool_panel_open)
        self.tool_panel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

    def show_settings_page(self, page):
        self.theme_fade.clear()
        self.workspace.navigate(page)

    def return_to_editor(self):
        self.theme_fade.clear()
        self.workspace.navigate(self.body)

    def activate_workspace_page(self):
        page = self.workspace.currentWidget()
        editing = page is self.body
        self.status_bar.setVisible(editing)
        if editing:
            self.update_editor_tool_selection()
            target = self.tool_navigation if self.sidebar_toggle.isChecked() else self.sidebar_toggle
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.tool_navigation.set_active_tool(self.tools_index, True)
            page.header.back.setFocus(Qt.FocusReason.OtherFocusReason)

    def open_theme_settings(self):
        self.theme_page.preview.set_image(self.edited_preview)
        self.show_settings_page(self.theme_page)

    def apply_language(self, code, *, persist=True):
        self.language = code if code in LANGUAGES else "zh_CN"
        set_language(self.language)
        self.ui_text.refresh()
        if persist:
            self.preferences.setValue("language", self.language)
        self.tool_navigation.refresh(self.colors)
        self.sidebar_toggle.update_hint()
        self.update_theme_controls()
        self.open_button.setToolTip(tr("打开图片（{shortcut}）", shortcut=self.open_shortcut))
        self.canvas.placeholder = tr("拖入一张图片，或按 {shortcut} 打开", shortcut=self.open_shortcut)
        self.canvas.retranslate()
        self.canvas.update()
        self.tone.hue_name.setText(self.tone.hue_group.checkedButton().accessibleName())
        for header, _ in self.tone.sections:
            header.toggle.retranslate()
        self.filters.retranslate()
        self.local_tone.retranslate()
        self.cutout.sync_controls()
        self.text.retranslate()
        self.text.set_layers(self.text_layers, self.active_text_index)
        self.update_repair_help()
        self.update_file_info()
        self.set_beauty_face_count(self.beauty_face_count)
        self.update_availability()
        self.update_status()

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
        self.apply_theme("light" if self.theme_name == "dark" else "dark")

    @staticmethod
    def effective_theme(mode: str) -> str:
        if mode == "auto":
            return "light" if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"
        return mode

    def sync_system_theme(self):
        if self.theme_mode == "auto":
            self.apply_theme("auto")

    def apply_theme(self, mode, accent=None, *, color_style=None, pure_black=None):
        accent = self.theme_accent if accent is None else normalize_accent(accent)
        color_style = self.theme_color_style if color_style is None else color_style
        pure_black = self.theme_pure_black if pure_black is None else pure_black
        if mode not in THEME_MODES or accent is None or color_style not in COLOR_STYLES:
            return
        settings_changed = (mode, accent, color_style, pure_black) != (
            self.theme_mode, self.theme_accent, self.theme_color_style, self.theme_pure_black,
        )
        colors_changed = theme_colors(self.effective_theme(mode), accent, color_style, pure_black) != self.colors
        if not settings_changed and not colors_changed:
            return
        animate = colors_changed and self.isVisible() and motion_enabled(self)
        frame = self.grab() if animate else QPixmap()
        self.theme_mode, self.theme_accent = mode, accent
        self.theme_color_style, self.theme_pure_black = color_style, pure_black
        if colors_changed:
            self.theme_fade.clear()
            self.set_theme(mode)
        else:
            self.update_theme_controls()
        if settings_changed:
            self.preferences.setValue("theme", mode)
            self.preferences.setValue("themeAccent", accent)
            self.preferences.setValue("themeColorStyle", color_style)
            self.preferences.setValue("themePureBlack", pure_black)
        if animate and not frame.isNull():
            self.theme_fade.start(frame)

    def resizeEvent(self, event) -> None:
        if hasattr(self, "theme_fade"):
            self.theme_fade.clear()
        super().resizeEvent(event)
        self.tool_navigation.set_compact(event.size().width() < COMPACT_NAVIGATION_WIDTH)
        if hasattr(self, "text_required_notice") and self.text_required_notice.isVisible():
            self.position_text_required_notice()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_window_caption(self, self.colors, dark=self.theme_name == "dark")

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

    def update_theme_controls(self):
        self.theme_button.set_appearance(self.theme_name, self.colors["text"], automatic=self.theme_mode == "auto")
        self.tools.set_appearance(self.language, self.colors)
        self.theme_page.set_appearance(
            self.theme_mode, self.theme_accent, self.colors, self.theme_color_style, self.theme_pure_black,
        )

    def set_theme(self, mode: str) -> None:
        self.theme_mode = mode if mode in THEME_MODES else "dark"
        self.theme_name = name = self.effective_theme(self.theme_mode)
        self.colors = theme_colors(name, self.theme_accent, self.theme_color_style, self.theme_pure_black)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Accent, QColor(self.colors["accent"]))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(self.colors["text_selected"]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(self.colors["text_selected_label"]))
        self.setPalette(palette)
        self.setStyleSheet(STYLESHEET.substitute(self.colors))
        apply_window_caption(self, self.colors, dark=name == "dark")
        for button in (self.open_button, self.compare, self.split_compare, self.picker, *self.geometry_buttons):
            button.colors = self.colors
            button.update()
        self.crop_button.setIcon(tool_icon(0, self.colors["text"], self.crop_button.devicePixelRatioF()))
        self.text.set_theme(self.colors, light=name == "light")
        self.tool_navigation.refresh(self.colors)
        self.sidebar_toggle.colors = self.colors
        self.sidebar_toggle.update_hint()
        self.sidebar_toggle.update()
        self.update_theme_controls()
        self.canvas.set_theme_colors(self.colors)
        for widget in (self.tone.curve, self.tone.histogram, *self.sliders):
            widget.colors = self.colors
            widget.update()
        if not self.canvas.minimumWidth():
            unit = self.canvas.fontMetrics().height()
            self.canvas.setMinimumSize(unit * 14, unit * 11)
            self.bar_layout.setContentsMargins(unit, 4, unit, 4)
            self.status_layout.setContentsMargins(unit, 4, unit, 4)
            self.filename.setMinimumWidth(self.filename.fontMetrics().horizontalAdvance("….jpg •"))
            self.pixel_button.setFixedWidth(self.pixel_button.fontMetrics().horizontalAdvance("1600%") + 16)
        self.filename.update_text()
        self.status_label.update_text()

    def update_availability(self) -> None:
        loaded = self.original is not None
        has_edits = loaded and self.current_edits != EditSettings()
        if self.draft_path is not None:
            self.setWindowTitle(f"{self.draft_path.stem}[*] — ShowPicture")
        else:
            self.setWindowTitle("ShowPicture[*]")
        draft_unsaved = self.has_unsaved_draft()
        self.setWindowModified(draft_unsaved)
        if loaded:
            name = self.source_path.name
            unexported = has_edits and self.current_edits != self.last_exported_edits
            self.filename.set_full_text(name, suffix=" •" if unexported else "")
            details = [name]
            if unexported:
                details.append(tr("有未导出的修改"))
            if draft_unsaved:
                details.append(tr("有未保存到草稿的修改"))
            if self.export_queue.get(self.queue_source()) == self.current_edits:
                details.append(tr("当前编辑已加入导出队列"))
            self.filename.setToolTip("\n".join(details))
        self.tabs.setEnabled(loaded)
        self.tool_navigation.set_editing_available(loaded)
        self.compare.setEnabled(loaded)
        self.split_compare.setEnabled(loaded)
        self.reset_action.setEnabled(has_edits)
        self.undo_action.setEnabled(loaded and bool(self.history))
        self.redo_action.setEnabled(loaded and bool(self.redo_history))
        self.copy_parameters_action.setEnabled(loaded)
        self.paste_parameters_action.setEnabled(loaded and bool(self.copied_parameters))
        self.batch_export_action.setEnabled(self.export_task is None)
        self.enqueue_action.setEnabled(loaded)
        self.export_queue_action.setText(tr("导出队列（{count}）…", count=len(self.export_queue)))
        self.export_queue_action.setEnabled(bool(self.export_queue) and self.export_task is None)
        self.save_draft_action.setEnabled(loaded)
        can_export = loaded and self.export_task is None
        self.export_button.setEnabled(can_export)
        self.export_action.setEnabled(can_export)

    def update_zoom_controls(self) -> None:
        zoom = self.canvas.zoom_factor()
        loaded = zoom is not None
        self.fit_button.setEnabled(loaded)
        self.pixel_button.setEnabled(loaded)
        self.zoom_out.setEnabled(loaded and zoom > self.canvas.MIN_ZOOM)
        self.zoom_in.setEnabled(loaded and zoom < self.canvas.MAX_ZOOM)
        if not loaded:
            self.pixel_button.setText("—")
        else:
            self.pixel_button.setText("<1%" if zoom < 0.01 else f"{zoom:.0%}")

    def change_preview_resolution(self) -> None:
        if self.compare.comparing:
            self.show_image()
        self.schedule_preview()

    def open_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("打开图片"), "", tr(IMAGE_FILTER))
        if path:
            self.load_path(path)

    def open_draft(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("打开草稿"), "", tr(DRAFT_FILTER))
        if path:
            self.load_path(path)

    def has_unsaved_draft(self) -> bool:
        return self.original is not None and (
            self.draft_source_changed or self.current_edits != self.saved_draft_edits
        )

    def save_draft(self) -> bool:
        if self.source_path is None:
            return False
        path = self.draft_path
        if path is None:
            suggestion = self.source_path.with_suffix(DRAFT_SUFFIX)
            picker = QFileDialog(self, tr("保存草稿"), str(suggestion.parent), tr(DRAFT_FILTER))
            picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            picker.setDefaultSuffix(DRAFT_SUFFIX[1:])
            picker.selectFile(suggestion.name)
            accepted = picker.exec() == QDialog.DialogCode.Accepted
            filenames = picker.selectedFiles() if accepted else []
            picker.deleteLater()
            if not filenames:
                return False
            path = Path(filenames[0]).absolute()
        try:
            save_draft(path, self.source_path, self.current_edits)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("保存草稿失败"), tr(str(error)))
            return False
        self.draft_path = path
        self.saved_draft_edits = self.current_edits
        self.draft_source_changed = False
        self.update_availability()
        self.file_message = partial(tr, "已保存草稿 {file}", file=path.name)
        self.file_message_timer.start()
        self.update_status()
        return True

    def confirm_choice(self, title, message, labels, *, default):
        buttons = QDialogButtonBox.StandardButton
        if self.confirmation is not None:
            self.confirmation.raise_()
            return buttons.Cancel
        prompt = ConfirmationDialog(self, title, message, labels, default=default)
        self.confirmation = prompt
        try:
            return buttons(prompt.exec())
        finally:
            self.confirmation = None
            prompt.deleteLater()

    def confirm_leave_draft(self) -> bool:
        if not self.has_unsaved_draft():
            return True
        buttons = QDialogButtonBox.StandardButton
        choice = self.confirm_choice(
            tr("保存草稿"), tr("当前编辑有尚未保存到草稿的修改。是否保存？"),
            {buttons.Save: tr("保存草稿"), buttons.Discard: tr("放弃修改"), buttons.Cancel: tr("取消")},
            default=buttons.Save,
        )
        if choice == buttons.Save:
            return self.save_draft()
        return choice == buttons.Discard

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
        event_type = event.type()
        if event_type == QEvent.Type.ShortcutOverride and watched is self.text.content:
            key = QKeySequence(event.keyCombination())
            if key in (self.undo_action.shortcut(), self.redo_action.shortcut()):
                event.ignore()
                return True
        if event_type == QEvent.Type.WindowDeactivate and watched is self:
            self.compare_key_held = False
            self.compare.setDown(False)
            self.update_comparison()
        if event_type in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and event.key() == Qt.Key.Key_Space:
            if self.compare_key_held:
                if event_type == QEvent.Type.KeyRelease and not event.isAutoRepeat():
                    self.compare_key_held = False
                    self.update_comparison()
                return True
            if (event_type == QEvent.Type.KeyPress and not event.isAutoRepeat()
                    and event.modifiers() == Qt.KeyboardModifier.NoModifier and self.compare.isEnabled()
                    and isinstance(watched, QWidget) and watched.window() is self
                    and self.workspace.currentWidget() is self.body
                    and QApplication.activePopupWidget() is None):
                focus = QApplication.focusWidget()
                if (focus is not self.text.layer_list
                        and not isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox))
                        and (not isinstance(focus, QAbstractButton) or focus is self.compare)):
                    self.compare_key_held = True
                    self.update_comparison()
                    return True
        return super().eventFilter(watched, event)

    def load_path(self, path: str) -> None:
        queued = self.export_queue.get(self.queue_source())
        queued_current_edits = queued is not None and queued == self.settings() and not self.draft_source_changed
        if not queued_current_edits and not self.confirm_leave_draft():
            return
        requested = Path(path).absolute()
        draft_path = None
        source_changed = False
        source_path = requested
        edits = EditSettings()
        try:
            if requested.suffix.lower() == DRAFT_SUFFIX:
                draft_path = requested
                source_path, edits = load_draft(draft_path)
                if not source_path.is_file():
                    located, _ = QFileDialog.getOpenFileName(
                        self, tr("重新定位原图 · {file}", file=source_path.name), str(draft_path.parent), tr(IMAGE_FILTER),
                    )
                    if not located:
                        return
                    source_path = Path(located).absolute()
                    source_changed = True
            original = load_image(str(source_path))
            thumbnail = to_qimage(resize_for_preview(original))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("打开失败"), tr(str(error)))
            return
        self.canvas.finish_inline()
        self.canvas.end_mask_drag()
        self.canvas.cancel_repair()
        if self.cutout.error:
            self.cutout.set_activity()
        self.original = original
        self.face_analysis = FaceAnalysis(original)
        self.preview_caches = {preview: PreviewCache(original, preview=preview) for preview in (True, False)}
        self.canvas.select_annotation(None)
        self.canvas.zoom = None
        self.picker.setChecked(False)
        self.source_path = source_path
        self.draft_path = draft_path
        self.saved_draft_edits = edits
        self.draft_source_changed = source_changed
        self.last_exported_edits = None
        self.original_preview = thumbnail
        self.edited_preview = self.original_preview
        self.edited_composition = None
        self.split_frames.clear()
        self.split_before = None
        self.canvas.split_position = 0.5
        try:
            self.source_bytes = self.source_path.stat().st_size
        except OSError:
            self.source_bytes = None
        self.update_file_info()
        self.history.clear()
        self.redo_history.clear()
        self.gesture_start = None
        self.active_text_index = 0
        self.current_edits = edits
        self.apply_settings(edits)
        self.filters.set_source(original, self.face_analysis)
        self.tone.set_histogram(brightness_histogram(to_array(thumbnail)))
        self.set_beauty_face_count(None)
        self.update_availability()
        self.show_image()
        if self.workspace.currentWidget() is not self.body:
            self.return_to_editor()
        self.canvas.setFocus()

    def update_file_info(self):
        if self.original is None:
            return
        height, width = self.original.shape[:2]
        dimensions = tr("原图 {width} × {height}", width=width, height=height)
        size = self.source_bytes
        self.file_info.setText(dimensions if size is None else f"{dimensions}  ·  {format_file_size(size)}")
        self.file_info.setToolTip("" if size is None else tr("原图文件大小：{size:,} 字节", size=size))

    def reset_edits(self) -> None:
        self.canvas.finish_inline()
        self.canvas.end_mask_drag()
        self.canvas.cancel_repair()
        if self.cutout_task is not None and self.cutout_task.original is self.original:
            self.discard_cutout_result = True
        elif self.cutout.error:
            self.cutout.set_activity()
            self.clear_file_message()
        self.apply_settings(EditSettings())

    def apply_settings(self, edits: EditSettings) -> None:
        selection = self.canvas.selected_annotation
        selected_text = selection is not None and selection < len(self.text_layers)
        self.restoring = True
        try:
            self.rotation, self.crop = edits.rotation, edits.crop
            self.crop_ratio = edits.crop_ratio
            # Keep older arbitrary-angle edits exact when they fall outside the fine range.
            rotation_scale = self.rotation_adjust.scale
            minimum = min(-FINE_ROTATION_LIMIT, edits.rotation_angle)
            maximum = max(FINE_ROTATION_LIMIT, edits.rotation_angle)
            self.rotation_adjust.slider.setRange(round(minimum * rotation_scale), round(maximum * rotation_scale))
            self.rotation_adjust.value.setRange(minimum, maximum)
            self.rotation_adjust.slider.setValue(round(edits.rotation_angle * rotation_scale))
            self.crop_rotation_corners.setChecked(edits.crop_rotation_corners)
            self.straighten_angle = edits.geometry.angle
            self.horizontal.slider.setValue(edits.geometry.horizontal)
            self.vertical.slider.setValue(edits.geometry.vertical)
            self.flip_x.setChecked(edits.geometry.mirror_x)
            self.flip_y.setChecked(edits.geometry.mirror_y)
            self.tone.set_settings(edits.tone)
            for row, value in zip(self.detail_controls, (edits.denoise, edits.smooth, edits.sharpen, edits.dehaze, edits.beauty)):
                row.slider.setValue(value)
            self.filters.set_settings(edits.image_filter, edits.face_filter)
            self.local_tone.set_masks(edits.local_masks)
            self.repair_strokes = edits.repair_strokes
            self.cutout.set_settings(edits.cutout, source_has_alpha=self.original is not None and self.original.shape[2] == 4)
            self.text_layers = edits.texts
            self.active_text_index = min(self.active_text_index, max(0, len(edits.texts) - 1))
            self.text.set_settings(edits.texts[self.active_text_index] if edits.texts else self.default_text)
        finally:
            self.restoring = False
        self.schedule_preview()
        if selected_text:
            self.select_panel_text()

    def start_history_group(self) -> None:
        self.gesture_start = self.current_edits

    def end_history_group(self) -> None:
        previous = self.gesture_start
        self.gesture_start = None
        if previous is not None and previous != self.current_edits:
            self.record_edit(previous)
            self.update_availability()
        if (previous is not None and self.canvas.zoom is not None and not self.preview_pending
                and not self.edited_preview_is_full_size()):
            self.start_preview(full=True)

    def record_edit(self, previous: EditSettings) -> None:
        self.history.append(previous)
        self.redo_history.clear()

    def undo(self) -> None:
        self.canvas.finish_inline()
        self.canvas.end_mask_drag()
        self.canvas.cancel_repair()
        self.end_history_group()
        self.restore_history(self.history, self.redo_history)

    def redo(self) -> None:
        self.canvas.finish_inline()
        self.canvas.end_mask_drag()
        self.canvas.cancel_repair()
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
                                    geometry=rotated_geometry,
                                    crop_ratio=self.crop_ratio[::-1] if self.crop_ratio else None))

    def edit_crop(self) -> None:
        rotated = rotate_right_angles(self.original, self.rotation)
        height, width = rotated.shape[:2]
        dialog = CropDialog(to_qimage(resize_for_preview(rotated)), self.crop, self,
                            source_size=QSize(width, height), crop_ratio=self.crop_ratio)
        if self.current_edits.geometry != Corrections() or self.current_edits.rotation_angle:
            dialog.setWindowTitle(tr("裁剪原始画幅（裁剪后应用构图调整）"))
        dialog.canvas.colors = self.colors
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.crop = dialog.canvas.box
            self.crop_ratio = dialog.locked_ratio()
            self.schedule_preview()
        dialog.deleteLater()

    def settings(self) -> EditSettings:
        layers = list(self.text_layers)
        if layers:
            visible = layers[self.active_text_index].visible
            layers[self.active_text_index] = replace(self.text.settings(), visible=visible)
        image_filter, face_filter = self.filters.settings()
        return EditSettings(
            rotation=self.rotation, crop=self.crop, tone=self.tone.settings(),
            denoise=self.denoise.slider.value(), smooth=self.smooth.slider.value(), sharpen=self.sharpen.slider.value(),
            dehaze=self.dehaze.slider.value(), beauty=self.beauty.slider.value(),
            texts=tuple(layers),
            geometry=Corrections(self.straighten_angle, self.horizontal.slider.value(), self.vertical.slider.value(),
                                 self.flip_x.isChecked(), self.flip_y.isChecked()),
            rotation_angle=self.rotation_adjust.slider.value() / self.rotation_adjust.scale,
            crop_rotation_corners=self.crop_rotation_corners.isChecked(),
            image_filter=image_filter, face_filter=face_filter,
            local_masks=self.local_tone.masks,
            repair_strokes=self.repair_strokes,
            cutout=self.cutout.settings,
            crop_ratio=self.crop_ratio,
        )

    def update_grid(self):
        panel_open = self.tool_panel_open
        self.canvas.grid = panel_open and self.grid.isChecked() and self.tabs.currentIndex() == 0
        if not panel_open or self.tabs.currentIndex() != 1:
            self.picker.setChecked(False)
        if not panel_open or self.tabs.currentWidget() is not self.overlay_scroll:
            self.canvas.finish_inline()
            self.canvas.select_annotation(None)
        self.sync_local_mask()
        self.sync_repair_tool()
        self.canvas.update()

    def sync_local_mask(self):
        active = self.tool_panel_open and self.tabs.currentWidget() is self.local_tone_page
        mask = self.local_tone.active_mask() if active else None
        self.canvas.set_local_mask(mask, self.local_tone.coverage.isChecked())

    def sync_repair_tool(self):
        active = (self.original is not None and self.tool_panel_open and self.tabs.currentWidget() is self.repair_page
                  and not self.compare.comparing and not self.split_compare.isChecked())
        size = QSize()
        projection = None
        if active and self.edited_composition == self.current_edits.composition_key():
            height, width = self.original.shape[:2]
            size = QSize(width, height)
            projection = source_projection(width, height, self.current_edits, preview=not self.edited_full_preview)
        self.canvas.set_repair_frame(active, size, projection)

    def add_repair_stroke(self, stroke: RepairStroke):
        self.repair_strokes = (*self.repair_strokes, stroke)
        self.schedule_preview()

    def start_cutout(self):
        if self.original is None or self.cutout_task is not None:
            return
        self.discard_cutout_result = False
        self.cutout_task = CutoutTask(self.original)
        self.cutout_task.signals.stage_changed.connect(self.update_cutout_stage)
        self.cutout_task.signals.finished.connect(self.finish_cutout)
        self.cutout.set_activity(CutoutStage.PREPARE_MODEL)
        self.clear_file_message()
        self.pool.start(self.cutout_task)

    def update_cutout_stage(self, stage: CutoutStage) -> None:
        if self.cutout.stage is not stage:
            self.cutout.set_activity(stage)
            self.update_status()

    def finish_cutout(self, matte, error):
        task = self.cutout_task
        self.cutout_task = None
        current = task.original is self.original and not self.discard_cutout_result
        if current and error:
            self.cutout.set_activity(self.cutout.stage, error=error)
            self.file_message = lambda: tr("{message} · 可重试", message=self.cutout.activity_text)
            self.file_message_timer.start()
        else:
            self.cutout.set_activity()
            if current:
                edits = self.settings()
                self.apply_settings(replace(edits, cutout=replace(edits.cutout, matte_png=matte)))
        self.update_status()

    def toggle_picker(self, enabled):
        self.canvas.picking = enabled
        self.canvas.sync_text_actions()
        self.canvas.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update_status()

    def analysis_image(self):
        return color_analysis_image(self.original, self.current_edits)

    def apply_auto(self):
        tone = auto_tone(self.analysis_image(), self.current_edits.tone)
        self.apply_settings(replace(self.current_edits, tone=tone))

    def build_style_menu(self):
        self.styles_menu.clear()
        for group in (LOOKS, self.saved_styles):
            for name, features in group.items():
                action = self.styles_menu.addAction(tr(name) if group is LOOKS else name)
                action.triggered.connect(lambda checked=False, target=features: self.apply_style(target))
            if group:
                self.styles_menu.addSeparator()
        self.styles_menu.addAction(tr("记录当前调色特征…"), self.save_style)
        self.styles_menu.addAction(self.delete_style_action)

    def delete_style(self):
        if not self.saved_styles:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("删除自定义调色风格"))
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(tr("选择要删除的风格")))
        choice = DropdownBox()
        choice.setAccessibleName(tr("选择要删除的风格"))
        choice.addItems(list(self.saved_styles))
        layout.addWidget(choice)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("删除"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("取消"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        name = choice.currentText()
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
        tone = fit_style(self.analysis_image(), target)
        self.apply_settings(replace(self.current_edits, tone=tone))

    def save_style(self):
        name, accepted = QInputDialog.getText(self, tr("记录当前调色特征"), tr("风格名称"))
        name = name.strip()
        if not accepted or not name:
            return
        if name in LOOKS or name in self.saved_styles:
            QMessageBox.information(self, tr("名称已使用"), tr("请使用不同的风格名称。"))
            return
        record = record_style(self.analysis_image(), self.current_edits.tone)
        self.saved_styles[name] = self.feature_records[name] = record
        self.delete_style_action.setEnabled(True)
        self.preferences.setValue("colorFeatures/v2", json.dumps(self.feature_records, ensure_ascii=False))

    def sample_white_balance(self, u, v):
        if self.preview_pending or self.preview_error or self.compare.comparing:
            return
        image = self.analysis_image()
        h, w = image.shape[:2]
        edits = self.current_edits
        matrix, (out_w, out_h) = rotation_matrix(w, h, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
        point = np.array([u * out_w - 0.5, v * out_h - 0.5])
        source_x, source_y = matrix[:, :2].T @ (point - matrix[:, 2])
        x, y = round(source_x), round(source_y)
        if not (0 <= x < w and 0 <= y < h):
            self.set_status_text(tr("请在照片区域内取样"))
            self.status_hint_timer.start()
            return
        r, g, b = image[max(0,y-2):y+3, max(0,x-2):x+3].mean(axis=(0,1)) / 255
        tone = self.current_edits.tone
        gain = 2 ** (tone.exposure / 50 + tone.contrast / 75)
        temperature = int(np.clip(round((b-r)*200*gain), -100, 100))
        tint = int(np.clip(round((g-(r+b)/2)*250*gain), -100, 100))
        self.picker.setChecked(False)
        self.apply_settings(replace(self.current_edits, tone=replace(tone, temperature=temperature, tint=tint)))

    def select_panel_text(self) -> None:
        if self.restoring:
            return
        selected = None
        if self.text_layers and self.text_layers[self.active_text_index].visible:
            selected = self.active_text_index
        self.canvas.select_annotation(selected)

    def select_layer_from_panel(self, index: int) -> None:
        self.canvas.finish_inline()
        self.select_text_layer(index)
        self.select_panel_text()

    def select_text_layer(self, index: int) -> None:
        if not 0 <= index < len(self.text_layers) or index == self.active_text_index:
            return
        self.active_text_index = index
        self.restoring = True
        try:
            self.text.set_settings(self.text_layers[index])
        finally:
            self.restoring = False
        self.text.set_layers(self.text_layers, index)

    def set_text_layer_visibility(self, index: int, visible: bool) -> None:
        self.canvas.finish_inline()
        edits = self.settings()
        if 0 <= index < len(edits.texts):
            layers = list(edits.texts)
            layers[index] = replace(layers[index], visible=visible)
            self.apply_settings(replace(edits, texts=tuple(layers)))
            if index == self.active_text_index:
                self.select_panel_text()

    def move_text_layer(self, steps: int) -> None:
        self.canvas.finish_inline()
        edits = self.settings()
        index = self.active_text_index
        destination = index + steps
        if 0 <= destination < len(edits.texts):
            layers = list(edits.texts)
            layers[index], layers[destination] = layers[destination], layers[index]
            self.active_text_index = destination
            self.apply_settings(replace(edits, texts=tuple(layers)))
            self.select_panel_text()

    def add_text_layer(self) -> None:
        self.add_template_layer(replace(self.default_text, content=tr("双击编辑文字")))
        self.edit_annotation(self.active_text_index)
        self.canvas.inline_editor.selectAll()

    def add_template_layer(self, settings: TextSettings) -> None:
        if self.original is None:
            return
        self.canvas.finish_inline()
        edits = self.settings()
        height, width = self.original.shape[:2]
        settings = place_new_annotation(settings, edits.texts, *output_size(width, height, edits))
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
        if not 0 <= index < len(self.text_layers) or not self.text_layers[index].visible:
            return
        self.split_compare.setChecked(False)
        self.tabs.setCurrentWidget(self.overlay_scroll)
        if not self.tool_panel_open:
            self.set_tool_panel_visible(True)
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
        self.text.set_layers(edits.texts, self.active_text_index)
        if edits.texts:
            self.text_required_timer.stop()
            self.text_required_notice.hide()
        self.canvas.set_annotations(*edits.texts)
        self.sync_local_mask()
        if edits != self.current_edits:
            previous = self.current_edits
            if self.gesture_start is None:
                self.record_edit(previous)
            self.current_edits = edits
            self.update_availability()
            if replace(edits, texts=previous.texts) == previous:
                return
        self.sync_repair_tool()
        self.revision += 1
        self.preview_pending = True
        self.preview_error = ""
        self.clear_file_message()
        if self.preview_task is None and not self.preview_timer.isActive():
            self.preview_timer.start()

    def start_preview(self, full=False) -> None:
        if self.original is not None and self.preview_task is None and not self.closing:
            if not self.preview_pending:
                self.preview_pending = True
                self.update_status()
            split = self.split_compare.isChecked()
            cached = self.split_frames.get(full) if split else None
            before = cached[1] if cached and cached[0] == self.current_edits.composition_key() else None
            self.preview_task = RenderTask(self.revision, self.original, self.current_edits,
                                           full_preview=full, face_analysis=self.face_analysis,
                                           preview_cache=self.preview_caches[not full], split_comparison=split,
                                           before=before)
            self.preview_task.signals.finished.connect(self.finish_preview)
            self.pool.start(self.preview_task)

    def finish_preview(self, revision, output, faces, error) -> None:
        task = self.preview_task
        self.preview_task = None
        if self.closing:
            return
        composition = task.settings.composition_key()
        same_frame = task.original is self.original and composition == self.current_edits.composition_key()
        if same_frame and not error:
            self.edited_preview, histogram, before = output
            if self.workspace.currentWidget() is self.theme_page:
                self.theme_page.preview.set_image(self.edited_preview)
            self.edited_composition = composition
            self.edited_full_preview = task.full_preview
            self.split_before = before if self.split_compare.isChecked() else None
            if self.split_before is not None:
                self.split_frames[task.full_preview] = (composition, before)
            self.tone.set_histogram(histogram)
            if not self.compare.comparing:
                self.show_image()
            self.set_beauty_face_count(faces if task.settings.beauty else None)
            if task.settings.face_filter == self.current_edits.face_filter:
                self.filters.set_face_count(faces if task.settings.uses_face_filter() else None)
        if revision != self.revision:
            self.start_preview()
        elif (not error and not task.full_preview and self.canvas.zoom is not None and self.gesture_start is None
              and not self.edited_preview_is_full_size()):
            self.start_preview(full=True)
        else:
            self.preview_pending = False
            self.preview_error = error
            if error:
                self.set_beauty_face_count(None)
                self.filters.set_face_count(None)
            self.update_status()

    def set_beauty_face_count(self, count):
        self.beauty_face_count = count
        self.face_info.setText("" if count is None else
                               tr("检测到 {count} 张人脸", count=count) if count else tr("未检测到人脸"))

    def edited_preview_is_full_size(self) -> bool:
        height, width = self.original.shape[:2]
        return self.edited_preview.size() == QSize(*output_size(width, height, self.current_edits))

    def update_comparison(self) -> None:
        comparing = self.compare.isEnabled() and (self.compare_key_held or self.compare.isDown())
        if comparing == self.compare.comparing:
            return
        self.compare.comparing = comparing
        self.compare.update()
        if comparing:
            self.canvas.finish_inline()
            self.canvas.end_mask_drag()
        self.show_image()
        self.update_status()

    def toggle_split_comparison(self, active: bool) -> None:
        self.picker.setEnabled(not active)
        self.repair_diameter.setEnabled(not active)
        self.update_repair_help()
        if active:
            self.picker.setChecked(False)
            self.canvas.finish_inline()
            self.canvas.end_annotation_drag()
            self.canvas.end_mask_drag()
            self.canvas.select_annotation(None)
            self.schedule_preview()
        else:
            self.split_before = None
            self.split_frames.clear()
        self.show_image()
        self.update_status()

    def update_repair_help(self):
        self.repair_help.setText(tr("分割对比已开启。点击顶部「分割对比」退出后即可使用笔刷。"
                                    if self.split_compare.isChecked() else REPAIR_HELP))

    def show_image(self) -> None:
        compare = self.compare.comparing
        split = self.split_compare.isChecked() and not compare
        self.canvas.set_split_preview(split, self.split_before if split else None)
        self.canvas.show_annotations = not compare
        image = self.original_preview if compare else self.edited_preview
        if self.original is not None:
            height, width = self.original.shape[:2]
            w, h = (width, height) if compare else output_size(width, height, self.current_edits)
            self.canvas.source_size = QSize(w, h)
            if compare and self.canvas.zoom is not None:
                image = to_qimage(self.original)
        self.canvas.set_image(image)
        self.sync_repair_tool()
        self.canvas.sync_inline()
        self.update_zoom_controls()
        if self.text_required_notice.isVisible():
            self.position_text_required_notice()

    def export_image(self) -> None:
        if self.original is None or self.export_task is not None:
            return
        edits = self.current_edits
        dialog = ExportDialog(self.original, edits, self.pool, self,
                              face_analysis=self.face_analysis)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        image_format, _, _ = dialog.options()
        data = dialog.data
        dialog.deleteLater()
        if not accepted or data is None:
            return

        extensions = (".jpg", ".jpeg") if image_format == b"jpeg" else (".png",)
        file_type = "JPEG (*.jpg *.jpeg)" if image_format == b"jpeg" else "PNG (*.png)"
        suggestion = self.source_path.with_name(f"{self.source_path.stem}-edited{extensions[0]}")
        picker = QFileDialog(self, tr("保存图片"), str(suggestion.parent), file_type)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setDefaultSuffix(extensions[0][1:])
        picker.selectFile(suggestion.name)
        while picker.exec() == QDialog.DialogCode.Accepted:
            filenames = picker.selectedFiles()
            if not filenames:
                break
            path = Path(filenames[0])
            if path.suffix.lower() not in extensions:
                QMessageBox.warning(self, tr("文件扩展名不匹配"),
                                    tr("请选择 {extensions} 文件名。", extensions=tr(" 或 ").join(extensions)))
            elif path.resolve() == self.source_path.resolve():
                QMessageBox.warning(self, tr("请选择其他文件名"), tr("导出文件需与当前打开的原图使用不同路径。"))
            else:
                self.export_to(str(path), data, edits=edits)
                break
        picker.deleteLater()

    def copy_parameters(self) -> None:
        if self.original is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("复制编辑参数"))
        groups = ParameterGroups()
        buttons = QDialogButtonBox()
        copy = buttons.addButton(tr("复制"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("取消"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        groups.changed.connect(lambda: copy.setEnabled(groups.has_selection()))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(QLabel(tr("选择要复制的工具组")))
        layout.addWidget(groups)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.copied_parameters = groups.capture(self.settings())
            self.update_availability()
            self.file_message = lambda: tr("已复制参数 · {groups}", groups=group_names(self.copied_parameters))
            self.file_message_timer.start()
            self.update_status()
        dialog.deleteLater()

    def paste_parameters(self) -> None:
        if self.original is not None and self.copied_parameters:
            self.canvas.finish_inline()
            self.canvas.end_annotation_drag()
            self.canvas.end_mask_drag()
            self.end_history_group()
            self.apply_settings(replace(self.settings(), **self.copied_parameters))

    def open_batch_export(self) -> None:
        current = self.settings() if self.original is not None else None
        styles = [(tr(name), features) for name, features in LOOKS.items()]
        styles.extend(self.saved_styles.items())
        dialog = BatchExportDialog(self.pool, current, self.copied_parameters, styles, self.source_path, self)
        dialog.exec()
        dialog.deleteLater()

    def queue_source(self) -> Path | None:
        return Path(abspath(self.source_path)) if self.source_path is not None else None

    def enqueue_current_image(self) -> None:
        source = self.queue_source()
        if source is None:
            return
        self.canvas.finish_inline()
        updated = source in self.export_queue
        self.export_queue[source] = self.settings()
        self.update_availability()
        action = "已更新队列中的参数" if updated else "已加入导出队列"
        count = len(self.export_queue)
        self.file_message = lambda: tr("{action} · {count} 张待导出", action=tr(action), count=count)
        self.file_message_timer.start()
        self.update_status()

    def open_export_queue(self) -> None:
        dialog = BatchExportDialog(self.pool, None, {}, (), self.source_path, self, queue=self.export_queue)
        dialog.exec()
        exported = dialog.exported.get(self.queue_source())
        if exported is not None:
            self.last_exported_edits = exported
        self.update_availability()
        remaining = len(self.export_queue)
        exported_count, failed_count = len(dialog.exported), len(dialog.failed)
        self.file_message = partial(self.queue_summary, remaining, exported_count, failed_count)
        self.file_message_timer.start()
        self.update_status()
        dialog.deleteLater()

    @staticmethod
    def queue_summary(remaining, exported, failed):
        if not remaining:
            return tr("导出队列已完成 · 成功 {count} 张", count=exported) if exported else tr("导出队列已清空")
        results = [tr("待处理 {count} 张", count=remaining)]
        if exported:
            results.append(tr("成功 {count}", count=exported))
        if failed:
            results.append(tr("失败 {count}", count=failed))
        return " · ".join(results)

    def confirm_close_queue(self) -> bool:
        if not self.export_queue:
            return True
        buttons = QDialogButtonBox.StandardButton
        choice = self.confirm_choice(
            tr("退出 ShowPicture"),
            tr("导出队列还有 {count} 张图片，退出后队列将清空。是否退出？", count=len(self.export_queue)),
            {buttons.Discard: tr("退出"), buttons.Cancel: tr("取消")},
            default=buttons.Cancel,
        )
        return choice == buttons.Discard

    def export_to(self, path: str, data=None, *, edits=None) -> None:
        edits = self.settings() if edits is None else edits
        self.export_task = RenderTask(self.revision, self.original, edits, path, encoded=data,
                                      face_analysis=self.face_analysis)
        self.export_task.signals.finished.connect(self.finish_export)
        self.update_availability()
        self.clear_file_message()
        self.pool.start(self.export_task)

    def finish_export(self, revision, path, faces, error) -> None:
        task = self.export_task
        self.export_task = None
        if not error and task.original is self.original:
            self.last_exported_edits = task.settings
        self.update_availability()
        if error:
            self.file_message = partial(tr, "导出失败")
            QMessageBox.warning(self, tr("导出失败"), tr(error))
        else:
            self.file_message = partial(tr, "已导出 {file}", file=path)
            self.file_message_timer.start()
        self.update_status()

    def clear_file_message(self) -> None:
        self.file_message_timer.stop()
        self.file_message = None
        self.update_status()

    def update_status(self) -> None:
        busy = self.export_task is not None or self.preview_pending or self.cutout_task is not None
        if self.compare.comparing:
            message = tr("正在查看完整原图")
        elif self.export_task is not None:
            message = tr("正在导出图片…")
        elif self.cutout_task is not None:
            message = self.cutout.activity_text
        elif self.preview_pending:
            message = tr("正在更新预览…")
        elif self.preview_error:
            message = tr("预览失败：{error}", error=tr(self.preview_error))
        elif self.canvas.picking:
            message = tr("点击图片中的中性灰区域取样")
        else:
            message = self.file_message() if self.file_message else (
                tr("拖动分割线做同构图对比") if self.split_compare.isChecked() else "")
        self.status_hint_timer.stop()
        self.set_status_text(message, busy=busy)

    def set_status_text(self, message: str, *, busy: bool = False) -> None:
        metrics = self.status_label.fontMetrics()
        self.status_label.setFixedWidth(min(metrics.horizontalAdvance(message) + 1, metrics.height() * 11))
        self.status_label.set_full_text(message)
        self.status_label.setToolTip(message)
        self.status_label.setVisible(bool(message))
        self.status_progress.setVisible(busy)

    def closeEvent(self, event) -> None:
        if self.export_task is not None or self.cutout_task is not None:
            self.update_status()
            event.ignore()
            return
        if not self.confirm_close_queue() or not self.confirm_leave_draft():
            event.ignore()
            return
        self.closing = True
        self.preview_timer.stop()
        self.pool.waitForDone()
        self.preview_caches.clear()
        super().closeEvent(event)
