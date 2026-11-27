from dataclasses import replace
from math import ceil

from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFontDatabase, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QColorDialog, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QStackedWidget, QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

from editor.i18n import describe, tr
from editor.theme import DARK
from editor.widgets import CheckableItemDelegate, DropdownBox, PanelTabBar, panel_heading
from .annotations import TEXT_MAX_SIZE, TextSettings, TextStyle, annotation_layout, paint_annotation


FONT_CHOICES = (
    ("黑体", ("Microsoft YaHei", "Microsoft YaHei UI", "DengXian", "Noto Sans CJK SC", "SimHei",
             "Source Han Sans SC", "PingFang SC", "Microsoft JhengHei")),
    ("宋体", ("SimSun", "Noto Serif CJK SC")),
    ("楷体", ("KaiTi", "STKaiti", "AR PL UKai CN")),
    ("书写", ("FangSong", "华文行楷", "STXingkai", "STFangsong", "STLiti", "华文隶书")),
    ("无衬线", ("Segoe UI", "Calibri", "Arial", "Tahoma", "Verdana", "Inter")),
    ("衬线", ("Georgia", "DejaVu Serif", "Times New Roman", "Cambria", "Garamond", "Palatino Linotype")),
    ("手写", ("Segoe Print", "Segoe Script", "Gabriola", "Brush Script MT")),
    ("等宽", ("Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Courier New")),
)

STYLE_PRESETS = (
    ("醒目标题", "黑体", "#ffffff", TextStyle(bold=True, outline="#18212a")),
    ("暖色题签", "宋体", "#352414", TextStyle(shadow=False, background="#f4d6a0")),
    ("杂志引语", "衬线", "#ffe9cf", TextStyle(italic=True)),
    ("照片注释", "等宽", "#ffffff", TextStyle(shadow=False, background="#284255")),
    ("素雅手书", "楷体", "#ffffff", TextStyle(shadow=False)),
    ("玻璃蓝", "黑体", "#ebf8ff", TextStyle(background="#a02d5068", shadow=False)),
    ("金色小标", "衬线", "#f6cf75", TextStyle(bold=True)),
    ("纸页批注", "书写", "#49372e", TextStyle(background="#f7ead7", shadow=False)),
    ("极简留白", "无衬线", "#23262a", TextStyle(background="#f4f5f6", shadow=False)),
    ("夜景描边", "黑体", "#c8f6ff", TextStyle(bold=True, outline="#162530", shadow=False)),
    ("复古胶片", "等宽", "#ffe5a8", TextStyle(background="#51362e", shadow=False)),
    ("粉色信笺", "宋体", "#652f49", TextStyle(italic=True, background="#ffdee8", shadow=False)),
)

TEXT_THEMES = (
    ("旅行", (
        ("一路向南", "楷体", "#352a22", TextStyle(background="#f4e3bf", shadow=False)),
        ("山海之间", "黑体", "#ffffff", TextStyle(bold=True, outline="#263c3d")),
        ("在路上", "无衬线", "#ffffff", TextStyle(bold=True, background="#285e71", shadow=False)),
        ("风从远方来", "书写", "#fff1d3", TextStyle(outline="#483e31", shadow=False)),
    )),
    ("日常", (
        ("今日小记", "宋体", "#fff1d5", TextStyle(italic=True)),
        ("平凡的一天", "黑体", "#f0ffff", TextStyle(background="#345e58", shadow=False)),
        ("日常切片", "黑体", "#263d39", TextStyle(background="#d7eadf", shadow=False)),
        ("慢一点", "楷体", "#fbe3d7", TextStyle(italic=True, outline="#43334e")),
    )),
    ("节日", (
        ("生日快乐", "黑体", "#ffe7ac", TextStyle(bold=True, outline="#714031")),
        ("新年顺意", "楷体", "#fff2d0", TextStyle(background="#a12c37", shadow=False)),
        ("节日快乐", "黑体", "#ffffff", TextStyle(bold=True, background="#7a3064", shadow=False)),
        ("良辰共赏", "宋体", "#f4d386", TextStyle(outline="#58371c", shadow=False)),
    )),
    ("胶片", (
        ("旧时光", "等宽", "#ffe4b9", TextStyle(background="#503328", shadow=False)),
        ("ON FILM", "等宽", "#fff3c9", TextStyle(bold=True, outline="#493a26", letter_spacing=12)),
        ("未冲洗", "黑体", "#e8dec3", TextStyle(background="#35312b", shadow=False, letter_spacing=12)),
        ("FRAME 01", "等宽", "#263044", TextStyle(background="#dce5ed", shadow=False, letter_spacing=5)),
    )),
    ("情绪", (
        ("把风留住", "楷体", "#e9f4ff", TextStyle(italic=True, outline="#27455a")),
        ("愿你晴朗", "宋体", "#582643", TextStyle(background="#f9d7e1", shadow=False)),
        ("雨后有光", "衬线", "#203d46", TextStyle(italic=True, background="#d0e7e8", shadow=False)),
        ("把心放慢", "书写", "#e6e9d4", TextStyle(outline="#363e29", shadow=False)),
    )),
    ("海报", (
        ("今日焦点", "黑体", "#171e25", TextStyle(bold=True, background="#faea78", shadow=False)),
        ("限时展映", "黑体", "#fff5ee", TextStyle(bold=True, background="#b43b33", shadow=False)),
        ("IN FRAME", "衬线", "#e6ffdf", TextStyle(italic=True, letter_spacing=8)),
        ("视觉笔记", "宋体", "#e8f1ff", TextStyle(background="#344467", shadow=False)),
    )),
    ("城市", (
        ("街角灯火", "黑体", "#ffc87c", TextStyle(bold=True, outline="#3d292e", shadow=False)),
        ("城市漫游", "无衬线", "#f1f6ff", TextStyle(background="#33445e", shadow=False, letter_spacing=10)),
        ("末班地铁", "等宽", "#21362f", TextStyle(bold=True, background="#bfe7ce", shadow=False)),
        ("天台日落", "宋体", "#682d34", TextStyle(italic=True, background="#ffd1b1", shadow=False)),
    )),
    ("餐桌", (
        ("今日菜单", "宋体", "#413023", TextStyle(bold=True, background="#f8e6c6", shadow=False)),
        ("COFFEE BREAK", "等宽", "#f7e5ca", TextStyle(background="#52382d", shadow=False)),
        ("饭桌小记", "楷体", "#f4ecce", TextStyle(background="#4d5e3a", shadow=False)),
        ("甜点时刻", "无衬线", "#782e52", TextStyle(bold=True, background="#ffd7e6", shadow=False)),
    )),
    ("纪念", (
        ("值得纪念", "宋体", "#753f39", TextStyle(background="#ffe5dc", shadow=False, letter_spacing=8)),
        ("周年快乐", "衬线", "#ffe3a0", TextStyle(bold=True, outline="#65283a", shadow=False)),
        ("此刻收藏", "黑体", "#e7f1ff", TextStyle(background="#313652", shadow=False)),
        ("一起长大", "书写", "#29395a", TextStyle(background="#d9e6ff", shadow=False)),
    )),
)


def template_icon(settings: TextSettings, ratio: float, light_theme: bool) -> QIcon:
    width, height = 90, 38
    pixmap = QPixmap(round(width * ratio), round(height * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    preview = replace(settings, size=39)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    if light_theme and not settings.style.background and QColor(settings.color).lightness() > 155:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#46535e"))
        painter.drawRoundedRect(QRectF(0, 3, width, height - 6), 5, 5)
    paint_annotation(painter, preview, annotation_layout(preview, width, height))
    painter.end()
    return QIcon(pixmap)


def alignment_icon(mode, color):
    pixmap = QPixmap(20, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y, length in ((3, 14), (8, 9), (13, 14)):
        start = {"left": 3, "center": (20 - length) // 2, "right": 17 - length}[mode]
        painter.drawLine(start, y, start + length, y)
    painter.end()
    return QIcon(pixmap)


class FontChoiceDelegate(QStyledItemDelegate):
    colors = DARK

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.row() == self.parent().currentIndex():
            background = QColor(self.colors["text_selected"])
            foreground = QColor(self.colors["text_selected_label"])
            option.backgroundBrush = QBrush(background)
            option.palette.setColor(QPalette.ColorRole.Highlight, background)
            option.palette.setColor(QPalette.ColorRole.HighlightedText, foreground)
            option.palette.setColor(QPalette.ColorRole.Text, foreground)
            option.font.setBold(True)


class TextContentEdit(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.document().documentLayout().documentSizeChanged.connect(self.update_height)
        self.update_height()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.update_height()

    def update_height(self):
        lines = max(1, min(6, self.document().lineCount()))
        padding = ceil(self.document().documentMargin() * 2) + 2 * self.frameWidth() + 4
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + padding)


class OverlayPanel(QWidget):
    changed = Signal()
    content_edited = Signal()
    selection_requested = Signal()
    style_edit_started = Signal()
    style_edit_finished = Signal()
    step_released = Signal(object)
    add_requested = Signal()
    template_requested = Signal(object)
    text_required = Signal()
    layer_requested = Signal(int)
    layer_visibility_changed = Signal(int, bool)
    layer_move_requested = Signal(int)

    def __init__(self, defaults: TextSettings, placeholder: str):
        super().__init__()
        self.color = defaults.color
        self.style_settings = defaults.style
        self.custom_position = defaults.custom_position
        self.has_text_layers = False
        self.stepping_button = None
        self.content = TextContentEdit()
        self.content.setObjectName("textContentEditor")
        self.content.setPlaceholderText(placeholder)
        self.position = DropdownBox()
        self.position.setAccessibleName("画布位置")
        for position in ("左上", "右上", "居中", "左下", "右下"):
            self.position.addItem(tr(position), position)
        self.position.setCurrentIndex(max(0, self.position.findData(defaults.position)))
        self.color_button = QPushButton()
        self.color_button.setObjectName("textColorSwatch")
        self.color_button.setAccessibleName("文字颜色")
        self.update_color_button()
        self.color_button.clicked.connect(self.select_color)
        self.content.textChanged.connect(self.change_content)
        self.position.currentIndexChanged.connect(self.change_position)
        layout = QVBoxLayout(self)
        self.build_text_editor(layout, defaults)
        self.size_input.valueChanged.connect(self.changed)
        self.opacity_input.valueChanged.connect(self.changed)
        layout.addStretch()

    def build_text_editor(self, layout, defaults):
        self.setObjectName("textEditor")
        layout.setContentsMargins(10, 10, 10, 12)
        layout.setSpacing(10)
        add_text = QPushButton("＋ 添加文本")
        add_text.setObjectName("textAdd")
        add_text.clicked.connect(self.add_requested)
        layout.addWidget(add_text)
        self.build_layer_list(layout)

        self.text_tabs = PanelTabBar()
        self.text_tabs.setMouseTracking(True)
        self.text_tabs.installEventFilter(self)
        for label in ("模板", "字体", "样式"):
            self.text_tabs.addTab(label)
        layout.addWidget(self.text_tabs)

        content_card = self.card(layout, "文本内容")
        self.content_card = content_card.parentWidget()
        self.content_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.content.setAccessibleName("文本内容")
        self.content.setTabChangesFocus(True)
        content_field = QWidget()
        content_field.setObjectName("textContentField")
        field_layout = QVBoxLayout(content_field)
        field_layout.setContentsMargins(7, 3, 7, 3)
        field_layout.addWidget(self.content)
        content_card.addWidget(content_field)

        pages = self.pages = QStackedWidget()
        pages.setObjectName("textEditorPages")
        for _ in range(3):
            page = QWidget()
            page.setObjectName("textEditorPage")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(10)
            pages.addWidget(page)
        templates, fonts, styles = (pages.widget(index).layout() for index in range(3))
        self.build_fonts(fonts)
        self.build_templates(templates, defaults)
        self.build_text_style(styles, defaults)
        self.build_style_presets(styles)
        for index in range(pages.count()):
            pages.widget(index).layout().addStretch()
        layout.addWidget(pages)
        self.text_tabs.currentChanged.connect(self.show_page)
        self.text_tabs.setTabEnabled(1, False)
        self.text_tabs.setTabEnabled(2, False)
        self.show_page(self.text_tabs.currentIndex())

    def build_layer_list(self, layout):
        layers = self.card(layout, "文字层")
        self.layers_card = layers.parentWidget()
        self.layers_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.layer_list = QListWidget()
        self.layer_list.setObjectName("textLayerList")
        self.layer_list.setItemDelegate(CheckableItemDelegate(self.layer_list))
        self.layer_list.setAccessibleName("文字层（勾选以显示）")
        self.layer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.layer_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.layer_list.currentRowChanged.connect(self.request_layer)
        self.layer_list.itemClicked.connect(lambda _: self.show_layer_editor())
        self.layer_list.itemChanged.connect(self.request_layer_visibility)
        layers.addWidget(self.layer_list)
        order = QHBoxLayout()
        self.raise_layer = QPushButton("上移")
        self.raise_layer.setObjectName("textLayerOrder")
        self.raise_layer.setToolTip("上移一层，显示在前面")
        self.raise_layer.clicked.connect(lambda: self.layer_move_requested.emit(1))
        self.lower_layer = QPushButton("下移")
        self.lower_layer.setObjectName("textLayerOrder")
        self.lower_layer.setToolTip("下移一层，显示在后面")
        self.lower_layer.clicked.connect(lambda: self.layer_move_requested.emit(-1))
        order.addWidget(self.raise_layer)
        order.addWidget(self.lower_layer)
        layers.addLayout(order)
        self.layers_card.hide()

    def show_layer_editor(self):
        if self.text_tabs.currentIndex() == 0:
            self.text_tabs.setCurrentIndex(2)

    def request_layer(self, row):
        if row >= 0:
            self.show_layer_editor()
            self.layer_requested.emit(self.layer_list.count() - 1 - row)

    def request_layer_visibility(self, item):
        index = self.layer_list.count() - 1 - self.layer_list.row(item)
        self.layer_visibility_changed.emit(index, item.checkState() == Qt.CheckState.Checked)

    def set_layers(self, layers, active_index):
        self.set_has_text_layers(bool(layers))
        self.layers_card.setVisible(bool(layers))
        with QSignalBlocker(self.layer_list):
            while self.layer_list.count() > len(layers):
                self.layer_list.takeItem(self.layer_list.count() - 1)
            for row, layer in enumerate(reversed(layers)):
                item = self.layer_list.item(row)
                if item is None:
                    item = QListWidgetItem()
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    self.layer_list.addItem(item)
                label = " ".join(layer.content.split()) or tr("空白文字")
                item.setText(label)
                item.setToolTip(layer.content.strip() or label)
                item.setCheckState(Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
            if layers:
                row = len(layers) - 1 - active_index
                current = self.layer_list.currentRow()
                self.layer_list.setCurrentRow(row)
                rows = min(3, len(layers))
                height = sum(self.layer_list.sizeHintForRow(i) for i in range(rows))
                self.layer_list.setFixedHeight(height + 2 * self.layer_list.frameWidth() + 2)
                if current != row:
                    self.layer_list.scrollToItem(self.layer_list.currentItem())
        self.raise_layer.setEnabled(active_index < len(layers) - 1)
        self.lower_layer.setEnabled(active_index > 0)

    def set_has_text_layers(self, available: bool) -> None:
        if available != self.has_text_layers:
            self.has_text_layers = available
            if not available:
                self.text_tabs.setCurrentIndex(0)
            self.text_tabs.setTabEnabled(1, available)
            self.text_tabs.setTabEnabled(2, available)
            self.text_tabs.unsetCursor()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.text_tabs:
            if event.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
                index = self.text_tabs.tabAt(event.position().toPoint())
                blocked = index > 0 and not self.has_text_layers
                if blocked:
                    self.text_tabs.setCursor(Qt.CursorShape.ForbiddenCursor)
                else:
                    self.text_tabs.unsetCursor()
                if blocked and event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    self.text_required.emit()
                    return True
            elif event.type() == QEvent.Type.Leave:
                self.text_tabs.unsetCursor()
        return super().eventFilter(watched, event)

    def show_page(self, index: int) -> None:
        self.content_card.setVisible(index == 2)
        self.pages.setCurrentIndex(index)
        for row in range(self.pages.count()):
            vertical = QSizePolicy.Policy.Preferred if row == index else QSizePolicy.Policy.Ignored
            self.pages.widget(row).setSizePolicy(QSizePolicy.Policy.Preferred, vertical)
        self.pages.updateGeometry()

    @staticmethod
    def card(parent_layout, title=None):
        widget = QWidget()
        widget.setObjectName("textCard")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 10, 12, 11)
        layout.setSpacing(8)
        if title:
            label = QLabel(title)
            label.setObjectName("textCardTitle")
            layout.addWidget(label)
        parent_layout.addWidget(widget)
        return layout

    def build_fonts(self, fonts):
        self.font_choice = DropdownBox()
        self.font_choice.setItemDelegate(FontChoiceDelegate(self.font_choice))
        self.font_choice.setAccessibleName("字体")
        self.font_choice.addItem("系统默认", "")
        installed = {family.casefold(): family for family in QFontDatabase.families()}
        listed = set()
        self.font_families = {}
        for label, options in FONT_CHOICES:
            matches = [installed[name.casefold()] for name in options if name.casefold() in installed]
            self.font_families[label] = matches[0] if matches else ""
            for family in matches:
                if family in listed:
                    continue
                self.font_choice.addItem(f"{label} · {family}", family)
                self.font_choice.setItemData(self.font_choice.count() - 1, label, Qt.ItemDataRole.UserRole + 1)
                listed.add(family)
        self.font_choice.activated.connect(self.choose_font)
        self.card(fonts, "字体").addWidget(self.font_choice)

    def build_templates(self, layout, defaults):
        self.template_tiles = []
        for title, presets in TEXT_THEMES:
            if self.template_tiles:
                layout.addSpacing(6)
            layout.addWidget(panel_heading(title))
            grid = QGridLayout()
            grid.setSpacing(6)
            layout.addLayout(grid)
            for index, (content, family, color, style) in enumerate(presets):
                settings = replace(defaults, content=content, size=8, color=color,
                                   style=replace(style, family=self.font_families[family]))
                button = QPushButton()
                button.setObjectName("textTemplateTile")
                describe(button, "accessibleName", "添加{content}", content=content)
                button.setToolTip(content)
                self.template_tiles.append((button, settings))
                button.setIconSize(QSize(90, 38))
                button.clicked.connect(lambda _, settings=settings: self.template_requested.emit(settings))
                grid.addWidget(button, index // 2, index % 2)

    def build_style_presets(self, layout):
        choices = QGridLayout()
        choices.setSpacing(6)
        self.card(layout, "样式预设").addLayout(choices)
        self.preset_buttons = []
        for index, (name, family, color, style) in enumerate(STYLE_PRESETS):
            selected = replace(style, family=self.font_families[family])
            button = QPushButton(name)
            button.setCheckable(True)
            button.clicked.connect(lambda _, selected=selected, color=color: self.apply_preset(selected, color))
            self.preset_buttons.append((button, selected, color))
            choices.addWidget(button, index // 2, index % 2)

    @staticmethod
    def number(value, minimum, maximum, label, suffix="%"):
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setKeyboardTracking(False)
        spin.setAccessibleName(label)
        spin.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        return spin

    def stepper(self, spin, label):
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        frame = QWidget()
        frame.setObjectName("textStepper")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(3, 1, 3, 1)
        layout.setSpacing(0)
        for glyph, prompt, step in (("−", "减小", spin.stepDown), ("+", "增大", spin.stepUp)):
            button = QPushButton(glyph)
            button.setObjectName("textStepButton")
            describe(button, "accessibleName", prompt + "{label}", label=label)
            describe(button, "toolTip", prompt + "{label}", label=label)
            button.setFixedWidth(20)
            button.setAutoRepeat(True)
            button.clicked.connect(lambda _, button=button, step=step: self.step_value(button, step))
            layout.addWidget(button)
            if glyph == "−":
                layout.addWidget(spin, 1)
        return frame

    def step_value(self, button, step):
        self.stepping_button = button
        try:
            step()
        finally:
            self.stepping_button = None
        # Qt emits clicks during auto-repeat while the button is still down.
        if not button.isDown():
            self.step_released.emit(button)

    def build_text_style(self, layout, defaults):
        style = self.card(layout, "样式")
        self.size_input = self.number(defaults.size, 1, TEXT_MAX_SIZE, "字号", suffix="")
        self.size_input.setToolTip("字号以图片短边的百分比计算")
        self.opacity_input = self.number(defaults.opacity, 1, 100, "不透明度")
        self.opacity_input.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.opacity_input.setToolTip("输入不透明度，或用方向键微调")
        controls = QHBoxLayout()
        columns = (("字号", (self.stepper(self.size_input, "字号"),)),
                   ("颜色与不透明度", (self.color_button, self.opacity_input)))
        for title, widgets in columns:
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            row = QHBoxLayout()
            for widget in widgets:
                row.addWidget(widget, 0 if widget is self.color_button else 1)
            column.addLayout(row)
            controls.addLayout(column, 1)
        style.addLayout(controls)

        formats = QHBoxLayout()
        formats.setSpacing(3)
        self.style_controls = {}
        for field, glyph, label in (("bold", "B", "加粗"), ("italic", "I", "斜体"), ("underline", "U", "下划线")):
            button = self.style_button(field, glyph, label)
            button.setObjectName(f"textFormat_{field}")
            formats.addWidget(button, 1)
        style.addLayout(formats)
        style.addWidget(QLabel("对齐方式"))
        alignment = QHBoxLayout()
        alignment.setSpacing(3)
        self.alignment_group = QButtonGroup(self)
        self.alignment_buttons = {}
        for mode, label in (("left", "左对齐"), ("center", "居中对齐"), ("right", "右对齐")):
            button = QPushButton()
            button.setCheckable(True)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.clicked.connect(lambda _, mode=mode: self.change_style(alignment=mode))
            self.alignment_group.addButton(button)
            self.alignment_buttons[mode] = button
            alignment.addWidget(button, 1)
        self.alignment_buttons[defaults.style.alignment].setChecked(True)
        style.addLayout(alignment)

        spacings = QHBoxLayout()
        self.spacing_inputs = {}
        for field, title, low, high in (("letter_spacing", "字间距", -40, 100), ("line_spacing", "行间距", 0, 100)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            spin = self.number(getattr(defaults.style, field), low, high, title)
            spin.valueChanged.connect(lambda value, key=field: self.change_style(**{key: value}))
            self.spacing_inputs[field] = spin
            column.addWidget(self.stepper(spin, title))
            spacings.addLayout(column, 1)
        style.addLayout(spacings)

        effects = self.card(layout, "文字效果")
        for field, label in (("outline", "描边"), ("shadow", "阴影"), ("background", "背景")):
            effects.addWidget(self.style_button(field, label, label))
        self.background_button = QPushButton()
        self.background_button.clicked.connect(self.select_background)
        effects.addWidget(self.background_button)
        self.update_background_button()
        self.card(layout, "画布位置").addWidget(self.position)

    def set_theme(self, colors, *, light: bool) -> None:
        self.font_choice.itemDelegate().colors = colors
        self.font_choice.view().viewport().update()
        self.layer_list.itemDelegate().check_ink = QColor(colors["accent_text"])
        for mode, button in self.alignment_buttons.items():
            button.setIcon(alignment_icon(mode, colors["text"]))
        for button, settings in self.template_tiles:
            button.setIcon(template_icon(settings, self.devicePixelRatioF(), light))

    def style_button(self, field, text, label):
        button = QPushButton(text)
        button.setCheckable(True)
        button.setChecked(bool(getattr(self.style_settings, field)))
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.toggled.connect(lambda checked: self.toggle_style(field, checked))
        self.style_controls[field] = button
        return button

    def choose_font(self, index):
        self.change_style(family=self.font_choice.itemData(index))

    def apply_preset(self, style, color):
        current = self.style_settings
        self.style_settings = replace(style, alignment=current.alignment, letter_spacing=current.letter_spacing,
                                      line_spacing=current.line_spacing)
        self.color = color
        self.sync_typography()
        self.update_color_button()
        self.focus_content()
        self.changed.emit()

    def toggle_style(self, name, enabled):
        colors = {"outline": "#18212a", "background": "#253341"}
        value = enabled
        if name in colors:
            value = colors[name] if enabled else ""
        self.change_style(**{name: value})

    def change_style(self, **changes):
        self.style_settings = replace(self.style_settings, **changes)
        self.sync_typography()
        self.selection_requested.emit()
        self.changed.emit()

    def focus_content(self):
        self.selection_requested.emit()
        self.content.setFocus()

    def content_text(self):
        return self.content.toPlainText()

    def change_content(self):
        text = self.content.toPlainText()
        if len(text) > 120:
            position = min(self.content.textCursor().position(), 120)
            with QSignalBlocker(self.content):
                self.content.setPlainText(text[:120])
                cursor = self.content.textCursor()
                cursor.setPosition(min(position, self.content.document().characterCount() - 1))
                self.content.setTextCursor(cursor)
        self.selection_requested.emit()
        self.content_edited.emit()

    def sync_typography(self):
        self.font_choice.setCurrentIndex(max(0, self.font_choice.findData(self.style_settings.family)))
        for name, checkbox in self.style_controls.items():
            with QSignalBlocker(checkbox):
                checkbox.setChecked(bool(getattr(self.style_settings, name)))
        for name, control in self.spacing_inputs.items():
            with QSignalBlocker(control):
                control.setValue(getattr(self.style_settings, name))
        self.alignment_buttons[self.style_settings.alignment].setChecked(True)
        appearance = replace(self.style_settings, alignment="center", letter_spacing=0, line_spacing=0)
        for button, style, color in self.preset_buttons:
            button.setChecked(appearance == style and self.color == color)
        self.update_background_button()

    def update_color_button(self) -> None:
        self.update_swatch(self.color_button, "文字颜色", QColor(self.color))
        self.color_button.setToolTip(self.color_button.text())
        self.color_button.setText("")

    def update_background_button(self) -> None:
        background = self.style_settings.background
        self.background_button.setVisible(bool(background))
        if background:
            self.update_swatch(self.background_button, "背景颜色", QColor(background))

    def update_swatch(self, button, label, color):
        ratio = self.devicePixelRatioF()
        size = self.fontMetrics().height()
        pixmap = QPixmap(round(size * ratio), round(size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#87939e"), 1))
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 3, 3)
        painter.end()
        button.setIcon(QIcon(pixmap))
        button.setIconSize(QSize(size, size))
        opacity = f"  {round(color.alphaF() * 100)}%" if color.alpha() < 255 else ""
        button.setText(f"{tr(label)}  {color.name().upper()}{opacity}")

    def retranslate(self):
        for index in range(1, self.font_choice.count()):
            label = self.font_choice.itemData(index, Qt.ItemDataRole.UserRole + 1)
            self.font_choice.setItemText(index, f"{tr(label)} · {self.font_choice.itemData(index)}")
        custom = self.position.findData("自定义")
        if custom >= 0:
            self.position.setItemText(custom, tr("自定义"))
        self.update_color_button()
        self.update_background_button()

    def select_background(self) -> None:
        before = self.style_settings.background
        if not before:
            return
        self.selection_requested.emit()
        self.style_edit_started.emit()
        dialog = QColorDialog(QColor(before), self)
        dialog.setWindowTitle(tr("选择文字背景颜色"))
        dialog.setOptions(QColorDialog.ColorDialogOption.ShowAlphaChannel |
                          QColorDialog.ColorDialogOption.DontUseNativeDialog)
        dialog.currentColorChanged.connect(self.preview_background)
        if dialog.exec() != QColorDialog.DialogCode.Accepted:
            self.set_background(before)
        dialog.deleteLater()
        self.style_edit_finished.emit()

    def preview_background(self, color: QColor) -> None:
        if color.isValid():
            format = QColor.NameFormat.HexArgb if color.alpha() < 255 else QColor.NameFormat.HexRgb
            self.set_background(color.name(format))

    def set_background(self, value: str) -> None:
        self.style_settings = replace(self.style_settings, background=value)
        self.update_background_button()
        self.changed.emit()

    def select_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.color), self, tr("选择文字颜色"))
        if color.isValid():
            self.color = color.name()
            self.update_color_button()
            self.changed.emit()

    def settings(self) -> TextSettings:
        return TextSettings(
            self.content_text(), self.position.currentData(), self.size_input.value(),
            self.opacity_input.value(), self.color, self.custom_position, self.style_settings,
        )

    def change_position(self, index):
        position = self.position.itemData(index)
        if position != "自定义":
            self.set_position(position, None)
        self.changed.emit()

    def set_position(self, position, coordinates):
        self.custom_position = coordinates
        with QSignalBlocker(self.position):
            custom_index = self.position.findData("自定义")
            if coordinates is not None:
                if custom_index < 0:
                    self.position.addItem(tr("自定义"), "自定义")
                    custom_index = self.position.count() - 1
                self.position.setCurrentIndex(custom_index)
            else:
                index = self.position.findData(position)
                if index >= 0:
                    self.position.setCurrentIndex(index)
                if custom_index >= 0:
                    self.position.removeItem(custom_index)

    def set_settings(self, settings: TextSettings) -> None:
        if self.content_text() != settings.content:
            with QSignalBlocker(self.content):
                self.content.setPlainText(settings.content)
        self.set_position(settings.position, settings.custom_position)
        self.size_input.setValue(settings.size)
        self.opacity_input.setValue(settings.opacity)
        self.color = settings.color
        self.style_settings = settings.style
        self.sync_typography()
        self.update_color_button()
