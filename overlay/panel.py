from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QColorDialog, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QStackedWidget, QStyle, QStyleOptionComboBox, QTabBar, QVBoxLayout, QWidget,
)

from editor.widgets import SliderRow
from .annotations import TEXT_MAX_SIZE, WATERMARK_MAX_SIZE, TextSettings, TextStyle


FONT_CHOICES = (
    ("黑体", ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei")),
    ("宋体", ("SimSun", "Noto Serif CJK SC")),
    ("楷体", ("KaiTi", "STKaiti", "AR PL UKai CN")),
    ("衬线", ("Georgia", "DejaVu Serif", "Times New Roman")),
    ("等宽", ("Consolas", "DejaVu Sans Mono", "Courier New")),
)

TEXT_TEMPLATES = (
    ("醒目标题", "黑体", "#ffffff", TextStyle(bold=True, outline="#18212a")),
    ("暖色题签", "宋体", "#352414", TextStyle(shadow=False, background="#f4d6a0")),
    ("杂志引语", "衬线", "#ffe9cf", TextStyle(italic=True)),
    ("照片注释", "等宽", "#ffffff", TextStyle(shadow=False, background="#284255")),
    ("素雅手书", "楷体", "#ffffff", TextStyle(shadow=False)),
)


def alignment_icon(mode):
    pixmap = QPixmap(20, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#e4ebee"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y, length in ((3, 14), (8, 9), (13, 14)):
        start = {"left": 3, "center": (20 - length) // 2, "right": 17 - length}[mode]
        painter.drawLine(start, y, start + length, y)
    painter.end()
    return QIcon(pixmap)


class CanvasPositionCombo(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        arrow = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self
        )
        center = QRectF(arrow).center()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = option.palette.color(QPalette.ColorRole.ButtonText)
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF([
            center + QPointF(-4, -2), center + QPointF(0, 2), center + QPointF(4, -2),
        ]))


class OverlayPanel(QWidget):
    changed = Signal()
    selection_requested = Signal()
    style_edit_started = Signal()
    style_edit_finished = Signal()
    add_requested = Signal()

    def __init__(self, defaults: TextSettings, placeholder: str, *, typography: bool = False):
        super().__init__()
        self.color = defaults.color
        self.style_settings = defaults.style
        self.typography = typography
        self.custom_position = defaults.custom_position
        self.content = QPlainTextEdit() if typography else QLineEdit()
        self.content.setPlaceholderText(placeholder)
        self.position = CanvasPositionCombo() if typography else QComboBox()
        if typography:
            self.position.setObjectName("textCanvasPosition")
            self.position.setAccessibleName("画布位置")
        self.position.addItems(["左上", "右上", "居中", "左下", "右下"])
        self.position.setCurrentText(defaults.position)
        self.color_button = QPushButton()
        if typography:
            self.color_button.setObjectName("textColorSwatch")
            self.color_button.setAccessibleName("文字颜色")
        self.update_color_button()
        self.color_button.clicked.connect(self.select_color)
        self.content.textChanged.connect(self.change_content)
        self.position.currentTextChanged.connect(self.change_position)
        layout = QVBoxLayout(self)
        if typography:
            self.build_text_editor(layout, defaults)
        else:
            self.content.setMaxLength(120)
            size = SliderRow("字号（短边百分比）", 1, WATERMARK_MAX_SIZE, defaults.size)
            opacity = SliderRow("不透明度（%）", 1, 100, defaults.opacity)
            self.size_input, self.opacity_input = size.slider, opacity.slider
            for widget in (QLabel("内容"), self.content, QLabel("位置"), self.position, size, opacity, self.color_button):
                layout.addWidget(widget)
        self.size_input.valueChanged.connect(self.changed)
        self.opacity_input.valueChanged.connect(self.changed)
        layout.addStretch()

    def build_text_editor(self, layout, defaults):
        self.setObjectName("textEditor")
        layout.setContentsMargins(10, 10, 10, 12)
        layout.setSpacing(10)
        title = QLabel("文字")
        title.setObjectName("textEditorTitle")
        layout.addWidget(title)
        add_text = QPushButton("＋ 添加文本")
        add_text.setObjectName("textAdd")
        add_text.clicked.connect(self.add_requested)
        layout.addWidget(add_text)

        self.text_tabs = QTabBar()
        self.text_tabs.setObjectName("textTabs")
        for label in ("模板", "字体", "样式"):
            self.text_tabs.addTab(label)
        layout.addWidget(self.text_tabs)

        content_card = self.card(layout, "文本内容")
        self.content.setAccessibleName("文本内容")
        self.content.setFixedHeight(63)
        self.content.setTabChangesFocus(True)
        content_card.addWidget(self.content)

        pages = QStackedWidget()
        pages.setObjectName("textEditorPages")
        for _ in range(3):
            page = QWidget()
            page.setObjectName("textEditorPage")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(10)
            pages.addWidget(page)
        self.build_fonts_and_templates(pages.widget(0).layout(), pages.widget(1).layout())
        self.build_text_style(pages.widget(2).layout(), defaults)
        for index in range(pages.count()):
            pages.widget(index).layout().addStretch()
        def switch_page(index):
            pages.setCurrentIndex(index)
            for row in range(pages.count()):
                vertical = QSizePolicy.Policy.Preferred if row == index else QSizePolicy.Policy.Ignored
                pages.widget(row).setSizePolicy(QSizePolicy.Policy.Preferred, vertical)
            pages.updateGeometry()

        self.text_tabs.currentChanged.connect(switch_page)
        self.text_tabs.setCurrentIndex(2)
        layout.addWidget(pages)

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

    def build_fonts_and_templates(self, templates, fonts):
        self.font_choice = QComboBox()
        self.font_choice.setAccessibleName("字体")
        self.font_choice.addItem("系统默认", "")
        installed = set(QFontDatabase.families())
        self.font_families = {}
        for label, options in FONT_CHOICES:
            family = next((name for name in options if name in installed), "")
            self.font_families[label] = family
            if family:
                self.font_choice.addItem(f"{label} · {family}", family)
        self.font_choice.activated.connect(self.choose_font)
        self.card(fonts, "字体").addWidget(self.font_choice)
        choices = self.card(templates, "文字模板")
        self.template_buttons = []
        for name, family, color, style in TEXT_TEMPLATES:
            selected = replace(style, family=self.font_families[family])
            button = QPushButton(name)
            button.setCheckable(True)
            button.clicked.connect(lambda _, selected=selected, color=color: self.apply_template(selected, color))
            self.template_buttons.append((button, selected, color))
            choices.addWidget(button)

    @staticmethod
    def number(value, minimum, maximum, label, suffix="%"):
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setKeyboardTracking(False)
        spin.setAccessibleName(label)
        spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        return spin

    @staticmethod
    def stepper(spin, label):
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
            button.setAccessibleName(prompt + label)
            button.setToolTip(prompt + label)
            button.setFixedWidth(20)
            button.setAutoRepeat(True)
            button.clicked.connect(step)
            layout.addWidget(button)
            if glyph == "−":
                layout.addWidget(spin, 1)
        return frame

    def build_text_style(self, layout, defaults):
        style = self.card(layout, "样式")
        self.size_input = self.number(defaults.size, 1, TEXT_MAX_SIZE, "字号", suffix="")
        self.size_input.setToolTip("字号以图片短边的百分比计算")
        self.opacity_input = self.number(defaults.opacity, 1, 100, "不透明度")
        self.opacity_input.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.opacity_input.setMinimumWidth(self.opacity_input.fontMetrics().horizontalAdvance("100%") + 17)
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
            button.setIcon(alignment_icon(mode))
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
        self.focus_content()

    def apply_template(self, style, color):
        current = self.style_settings
        self.style_settings = replace(style, alignment=current.alignment, letter_spacing=current.letter_spacing,
                                      line_spacing=current.line_spacing)
        self.color = color
        self.sync_typography()
        self.update_color_button()
        self.changed.emit()
        self.focus_content()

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
        return self.content.toPlainText() if self.typography else self.content.text()

    def change_content(self):
        if self.typography:
            text = self.content.toPlainText()
            if len(text) > 120:
                position = min(self.content.textCursor().position(), 120)
                with QSignalBlocker(self.content):
                    self.content.setPlainText(text[:120])
                    cursor = self.content.textCursor()
                    cursor.setPosition(min(position, self.content.document().characterCount() - 1))
                    self.content.setTextCursor(cursor)
            self.selection_requested.emit()
        self.changed.emit()

    def sync_typography(self):
        if self.typography:
            self.font_choice.setCurrentIndex(max(0, self.font_choice.findData(self.style_settings.family)))
            for name, checkbox in self.style_controls.items():
                with QSignalBlocker(checkbox):
                    checkbox.setChecked(bool(getattr(self.style_settings, name)))
            for name, control in self.spacing_inputs.items():
                with QSignalBlocker(control):
                    control.setValue(getattr(self.style_settings, name))
            self.alignment_buttons[self.style_settings.alignment].setChecked(True)
            appearance = replace(self.style_settings, alignment="center", letter_spacing=0, line_spacing=0)
            for button, style, color in self.template_buttons:
                button.setChecked(appearance == style and self.color == color)
            self.update_background_button()

    def update_color_button(self) -> None:
        self.update_swatch(self.color_button, "文字颜色", QColor(self.color))
        if self.typography:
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
        button.setText(f"{label}  {color.name().upper()}{opacity}")

    def select_background(self) -> None:
        before = self.style_settings.background
        if not before:
            return
        self.selection_requested.emit()
        self.style_edit_started.emit()
        dialog = QColorDialog(QColor(before), self)
        dialog.setWindowTitle("选择文字背景颜色")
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
        color = QColorDialog.getColor(QColor(self.color), self, "选择文字颜色")
        if color.isValid():
            self.color = color.name()
            self.update_color_button()
            self.changed.emit()

    def settings(self) -> TextSettings:
        return TextSettings(
            self.content_text(), self.position.currentText(), self.size_input.value(),
            self.opacity_input.value(), self.color, self.custom_position, self.style_settings,
        )

    def change_position(self, position):
        if position != "自定义":
            self.set_position(position, None)
        self.changed.emit()

    def set_position(self, position, coordinates):
        self.custom_position = coordinates
        with QSignalBlocker(self.position):
            custom_index = self.position.findText("自定义")
            if coordinates is not None:
                if custom_index < 0:
                    self.position.addItem("自定义")
                self.position.setCurrentText("自定义")
            else:
                self.position.setCurrentText(position)
                if custom_index >= 0:
                    self.position.removeItem(custom_index)

    def set_settings(self, settings: TextSettings) -> None:
        if self.content_text() != settings.content:
            with QSignalBlocker(self.content):
                if self.typography:
                    self.content.setPlainText(settings.content)
                else:
                    self.content.setText(settings.content)
        self.set_position(settings.position, settings.custom_position)
        self.size_input.setValue(settings.size)
        self.opacity_input.setValue(settings.opacity)
        self.color = settings.color
        self.style_settings = settings.style
        self.sync_typography()
        self.update_color_button()
