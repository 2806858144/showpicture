from PySide6.QtCore import (
    QEvent, QPointF, QRectF, QRegularExpression, QSignalBlocker, Qt, QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSlider,
    QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)

from .i18n import tr
from .liquid_glass import GLASS_MODES
from .settings_page import SettingsChevron, SettingsHeader, SettingsPopover, SettingsRow
from .theme import ACCENTS, COLOR_STYLES, DARK, THEME_MODES, luminance, normalize_accent, theme_colors
from .theme_preview import ThemePreview
from .theme_transition import ease_out_curve, motion_enabled, paint_moon, paint_sun, spring_position
from .tool_navigation import COMPACT_NAVIGATION_WIDTH
from .widgets import panel_heading


BLACK_MODES = {False: "标准", True: "纯黑"}


class ThemeSectionLabel(QWidget):
    def __init__(self, caption, *, icon="sun"):
        super().__init__()
        self.caption = caption
        self.icon = icon
        self.foreground = QColor(DARK["muted"])
        self.label = panel_heading("")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(25, 0, 0, 0)
        layout.addWidget(self.label)
        self.setMinimumHeight(20)

    def retranslate(self):
        self.label.setText(tr(self.caption))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(9, self.height() / 2)
        if self.icon == "sun":
            paint_sun(painter, center, self.foreground)
            return
        if self.icon == "moon":
            paint_moon(painter, center, self.foreground)
            return
        painter.translate(center)
        painter.setPen(QPen(self.foreground, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.icon == "droplet":
            outline = QPainterPath(QPointF(0, -7.8))
            outline.cubicTo(2.2, -5.2, 5.9, -1.0, 5.9, 2.0)
            outline.cubicTo(5.9, 5.5, 3.3, 8.0, 0, 8.0)
            outline.cubicTo(-3.3, 8.0, -5.9, 5.5, -5.9, 2.0)
            outline.cubicTo(-5.9, -1.0, -2.2, -5.2, 0, -7.8)
            outline.closeSubpath()
            painter.drawPath(outline)
            reflection = QPainterPath(QPointF(-3.1, 1.7))
            reflection.quadTo(-3.3, 4.2, -0.9, 5.2)
            painter.drawPath(reflection)
            return
        outline = QPainterPath(QPointF(0, -7))
        outline.cubicTo(5, -7, 8, -3, 7, 1)
        outline.cubicTo(6, 4, 2, 2, 1, 4)
        outline.cubicTo(0, 5, 2, 7, -1, 7)
        outline.cubicTo(-10, 7, -9, -7, 0, -7)
        painter.drawPath(outline)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.foreground)
        for x, y in ((-4, 0), (-2.5, -3), (1, -3.5), (4.2, -1.5)):
            painter.drawEllipse(QPointF(x, y), 0.9, 0.9)


class ThemeModePreview(QWidget):
    def __init__(self):
        super().__init__()
        self.colors = None
        self.dark_half = None
        self.setFixedSize(38, 26)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_colors(self, colors, dark_half=None):
        self.colors, self.dark_half = colors, dark_half
        self.update()

    @staticmethod
    def paint_workspace(painter, colors):
        painter.fillRect(QRectF(0, 0, 38, 26), QColor(colors["surface"]))
        painter.fillRect(QRectF(0, 0, 38, 6), QColor(colors["toolbar"]))
        painter.fillRect(QRectF(0, 6, 24, 20), QColor(colors["canvas"]))
        painter.fillRect(QRectF(6, 10, 12, 12), QColor(colors["track"]))
        painter.fillRect(QRectF(26, 11, 8, 1.5), QColor(colors["accent"]))
        painter.fillRect(QRectF(26, 17, 8, 1.5), QColor(colors["track"]))
        painter.fillRect(QRectF(28, 2, 6, 2), QColor(colors["accent"]))

    def paintEvent(self, event):
        if self.colors is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        painter.setClipPath(frame)
        self.paint_workspace(painter, self.colors)
        if self.dark_half is not None:
            dark_half = QPainterPath(QPointF(22, 0))
            dark_half.lineTo(38, 0)
            dark_half.lineTo(38, 26)
            dark_half.lineTo(16, 26)
            dark_half.closeSubpath()
            painter.setClipPath(dark_half, Qt.ClipOperation.IntersectClip)
            self.paint_workspace(painter, self.dark_half)


class AccentSwatch(QPushButton):
    def __init__(self, name, color):
        super().__init__()
        self.name, self.color = name, color
        self.colors = DARK
        self.setObjectName("accentSwatch")
        self.setFixedSize(34, 34)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sync(self, accent, colors):
        self.colors = colors
        self.setChecked(self.color == accent)
        self.setAccessibleName(tr(self.name))
        self.setToolTip(f"{tr(self.name)} · {self.color.upper()}")
        self.update()

    def nextCheckState(self):
        # The selected dot follows the applied accent.
        pass

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QRectF(self.rect()).center()
        selected = self.isChecked()
        option = QStyleOptionButton()
        self.initStyleOption(option)
        keyboard_focus = self.hasFocus() and bool(option.state & QStyle.StateFlag.State_KeyboardFocusChange)
        if selected or keyboard_focus:
            color = self.colors["text"] if keyboard_focus else self.colors["accent_label"]
            painter.setPen(QPen(QColor(color), 2 if selected else 1.3,
                                Qt.PenStyle.SolidLine if selected else Qt.PenStyle.DashLine))
            painter.drawEllipse(center, 14.5, 14.5)
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors["hover"]))
            painter.drawEllipse(center, 14.5, 14.5)
        painter.setBrush(QColor(self.color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(center, 11, 11)
        if selected:
            ink = "#171a1c" if luminance(self.color) > 0.22 else "#ffffff"
            painter.setPen(QPen(QColor(ink), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(center + QPointF(-4, 0), center + QPointF(-1, 3))
            painter.drawLine(center + QPointF(-1, 3), center + QPointF(5, -3))


class ColorField(QWidget):
    changed = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(122)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.hue = self.saturation = self.value = 0.0

    def area(self):
        return QRectF(self.rect()).adjusted(5, 5, -5, -5)

    def set_hsv(self, hue, saturation, value):
        self.hue, self.saturation, self.value = hue, saturation, value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.area()
        saturation = QLinearGradient(area.topLeft(), area.topRight())
        saturation.setColorAt(0, QColor("#ffffff"))
        saturation.setColorAt(1, QColor.fromHsvF(self.hue, 1, 1))
        brightness = QLinearGradient(area.topLeft(), area.bottomLeft())
        brightness.setColorAt(0, QColor(0, 0, 0, 0))
        brightness.setColorAt(1, QColor("#000000"))
        painter.fillRect(area, saturation)
        painter.fillRect(area, brightness)
        center = area.topLeft() + QPointF(self.saturation * area.width(), (1 - self.value) * area.height())
        radius = 5.5 if self.hasFocus() else 4.5
        painter.setPen(QPen(QColor("#202326"), 3))
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.drawEllipse(center, radius, radius)

    def update_point(self, position):
        area = self.area()
        saturation = (position.x() - area.left()) / area.width()
        value = 1 - (position.y() - area.top()) / area.height()
        self.change(saturation, value)

    def change(self, saturation, value):
        self.changed.emit(max(0.0, min(1.0, saturation)), max(0.0, min(1.0, value)))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.update_point(event.position())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.update_point(event.position())

    def keyPressEvent(self, event):
        direction = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                     Qt.Key.Key_Up: (0, 1), Qt.Key.Key_Down: (0, -1)}.get(event.key())
        if direction is None:
            super().keyPressEvent(event)
            return
        step = 0.10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.02
        self.change(self.saturation + direction[0] * step, self.value + direction[1] * step)


class ColorDrawer(QWidget):
    applied = Signal(str)
    DETENTS = (0.64, 0.92)

    def __init__(self, parent):
        super().__init__(parent)
        self.progress = 0.0
        self.extent = 0.0
        self.bottom = False
        self.detent = self.DETENTS[0]
        self.drag = None
        self.side_curve = ease_out_curve()
        self.closing = False
        self.pending = None
        self.color = None
        self.hsv = (0.0, 0.0, 0.0)
        self.shell = QFrame(self)
        self.shell.setObjectName("colorDrawer")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.handle = QPushButton("━━━━")
        self.handle.setObjectName("sheetHandle")
        self.handle.setFixedHeight(24)
        self.handle.setCursor(Qt.CursorShape.SizeVerCursor)
        self.handle.clicked.connect(self.cycle_detent)
        self.handle.hide()
        shell_layout.addWidget(self.handle)
        scroll = QScrollArea()
        scroll.setObjectName("colorDrawerScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        shell_layout.addWidget(scroll)
        panel = QWidget()
        panel.setObjectName("colorDrawerBody")
        scroll.setWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 20, 18, 20)
        layout.setSpacing(10)

        self.title = QLabel()
        self.title.setObjectName("settingsTitle")
        layout.addWidget(self.title)
        layout.addSpacing(5)
        self.previews = {mode: ThemePreview(small=True) for mode in ("light", "dark")}
        self.preview_labels = {}
        samples = QHBoxLayout()
        for mode, preview in self.previews.items():
            column = QVBoxLayout()
            caption = panel_heading("")
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.preview_labels[mode] = caption
            column.addWidget(preview)
            column.addWidget(caption)
            samples.addLayout(column, 1)
        layout.addLayout(samples)
        layout.addSpacing(8)

        self.field = ColorField()
        self.field.changed.connect(self.change_sv)
        layout.addWidget(self.field)
        self.hue = QSlider(Qt.Orientation.Horizontal)
        self.hue.setObjectName("themeHue")
        self.hue.setRange(0, 359)
        self.hue.setFixedHeight(28)
        self.hue.valueChanged.connect(self.change_hue)
        layout.addWidget(self.hue)

        self.hex = QLineEdit()
        self.hex.setObjectName("themeHex")
        self.hex.setValidator(QRegularExpressionValidator(QRegularExpression("#?[0-9a-fA-F]{6}"), self.hex))
        self.hex.setAccessibleName("HEX")
        self.hex.setPlaceholderText("#RRGGBB")
        self.hex.textEdited.connect(self.change_hex)
        self.hex.editingFinished.connect(self.format_hex)
        hex_row = QHBoxLayout()
        hex_row.addWidget(QLabel("HEX"))
        hex_row.addWidget(self.hex, 1)
        layout.addLayout(hex_row)
        layout.addSpacing(6)

        self.cancel = QPushButton()
        self.cancel.clicked.connect(self.dismiss)
        self.apply = QPushButton()
        self.apply.setObjectName("primary")
        self.apply.clicked.connect(self.accept_color)
        self.hex.returnPressed.connect(self.apply.click)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(self.cancel)
        actions.addWidget(self.apply)
        layout.addLayout(actions)
        layout.addStretch(1)
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self.animation.valueChanged.connect(self.render_motion)
        self.animation.finished.connect(self.finish_animation)
        self.focus_order = (self.hex, self.cancel, self.apply, self.handle, self.field, self.hue)
        self.hide()

    def retranslate(self):
        self.title.setText(tr("自定义主题色"))
        self.handle.setAccessibleName(tr("调整面板高度"))
        self.field.setAccessibleName(tr("饱和度与明度"))
        self.hue.setAccessibleName(tr("色相"))
        self.cancel.setText(tr("取消"))
        self.apply.setText(tr("应用"))
        for mode, preview in self.previews.items():
            self.preview_labels[mode].setText(tr("浅色" if mode == "light" else "深色"))
            preview.retranslate()

    def open(self, accent, image, color_style, pure_black):
        if self.isVisible():
            self.reopen()
            return
        self.bottom = self.window().width() < COMPACT_NAVIGATION_WIDTH
        self.handle.setVisible(self.bottom)
        self.detent = self.DETENTS[0]
        self.setGeometry(self.parentWidget().rect())
        self.pending = None
        self.closing = False
        self.color = None
        self.color_style, self.pure_black = color_style, pure_black
        self.hsv = (0.0, 0.0, 0.0)
        self.change_hex(accent)
        self.hex.setText(accent.upper())
        for preview in self.previews.values():
            preview.set_image(image)
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)
        self.play(opening=True)
        self.hex.setFocus(Qt.FocusReason.PopupFocusReason)
        self.hex.selectAll()

    def reopen(self):
        if self.closing and self.pending is None:
            self.closing = False
            self.play(opening=True)
            self.hex.setFocus(Qt.FocusReason.PopupFocusReason)

    def play(self, *, opening, duration=None):
        self.animation.stop()
        self.start_extent = self.extent
        self.end_extent = (self.detent if self.bottom else 1.0) if opening else 0.0
        self.animation.setDuration(duration or (500 if self.bottom else (300 if opening else 200)))
        if not motion_enabled(self):
            self.place_shell(self.end_extent)
            self.finish_animation()
            return
        self.place_shell(self.extent)
        self.animation.start()

    def render_motion(self, time):
        duration = self.animation.duration()
        if self.bottom:
            amount = spring_position(time * duration, duration, stiffness=196 if duration == 500 else 400,
                                     damping=0.84 if not self.closing else 1)
        else:
            amount = self.side_curve.valueForProgress(time)
        self.place_shell(self.start_extent + (self.end_extent - self.start_extent) * amount)

    def place_shell(self, extent):
        self.extent = extent
        self.progress = min(1.0, max(0.0, extent / (self.detent if self.bottom else 1.0)))
        if self.bottom:
            visible = round(self.height() * extent)
            panel_height = max(visible, round(self.height() * self.detent))
            self.shell.setGeometry(0, self.height() - visible, self.width(), panel_height)
        else:
            width = min(350, self.width())
            self.shell.setGeometry(round(self.width() - width * extent), 0, width, self.height())
        self.update()

    def resizeEvent(self, event):
        bottom = self.window().width() < COMPACT_NAVIGATION_WIDTH
        if self.bottom != bottom:
            self.bottom = bottom
            self.handle.setVisible(bottom)
            self.end_drag()
            self.place_shell(self.progress * (self.detent if bottom else 1.0))
            if self.isVisible() and self.animation.state() == QVariantAnimation.State.Running:
                self.play(opening=not self.closing)
        else:
            self.place_shell(self.extent)
        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        reveal = self.extent / self.DETENTS[0] if self.bottom else self.extent
        painter.fillRect(self.rect(), QColor(0, 0, 0, round(88 * min(1, max(0, reveal)))))

    def dismiss(self):
        if not self.closing and self.isVisible():
            self.closing = True
            self.end_drag()
            self.play(opening=False)

    def accept_color(self):
        if self.closing:
            return
        self.pending = normalize_accent(self.hex.text())
        if self.pending:
            self.dismiss()

    def finish_animation(self):
        if self.closing:
            self.hide()
            if self.parentWidget().isVisible():
                self.parentWidget().add_color.setFocus(Qt.FocusReason.PopupFocusReason)

    def hideEvent(self, event):
        self.animation.stop()
        self.end_drag()
        self.place_shell(0.0)
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        chosen, self.pending = self.pending, None
        if chosen is not None:
            self.applied.emit(chosen)

    def cycle_detent(self):
        low, high = self.DETENTS
        self.detent = high if self.detent == low else low
        self.play(opening=True, duration=300)

    def end_drag(self):
        self.drag = None
        if self.handle.mouseGrabber() is self.handle:
            self.handle.releaseMouse()

    def handle_drag_event(self, watched, event):
        kind = event.type()
        if watched is self.handle and kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.animation.stop()
            self.drag = event.globalPosition().y(), self.extent
            self.handle.setFocus(Qt.FocusReason.MouseFocusReason)
            self.handle.grabMouse()
            return True
        if self.drag is None:
            return False
        start_y, start_extent = self.drag
        if kind == QEvent.Type.MouseMove:
            delta = (start_y - event.globalPosition().y()) / max(1, self.height())
            self.place_shell(max(0, min(self.DETENTS[-1], start_extent + delta)))
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.end_drag()
            if abs(start_y - event.globalPosition().y()) < QApplication.startDragDistance():
                self.cycle_detent()
            elif self.extent < self.DETENTS[0] - 0.14:
                self.dismiss()
            else:
                self.detent = min(self.DETENTS, key=lambda stop: abs(stop - self.extent))
                self.play(opening=True, duration=300)
            return True
        return False

    def eventFilter(self, watched, event):
        if not isinstance(watched, QWidget) or watched.window() is not self.window():
            return False
        if self.bottom and not self.closing and self.handle_drag_event(watched, event):
            return True
        if event.type() == QEvent.Type.MouseButtonPress:
            point = event.globalPosition().toPoint()
            if self.closing:
                trigger = self.parentWidget().add_color
                if trigger.rect().contains(trigger.mapFromGlobal(point)):
                    self.reopen()
                return True
            if not self.shell.rect().contains(self.shell.mapFromGlobal(point)):
                self.dismiss()
                return True
        if event.type() != QEvent.Type.KeyPress:
            return False
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return True
        if self.closing:
            return True
        if watched is self.handle and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.cycle_detent()
            return True
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            focus = QApplication.focusWidget()
            choices = [widget for widget in self.focus_order if widget.isEnabled() and widget.isVisible()]
            step = -1 if event.key() == Qt.Key.Key_Backtab else 1
            current = choices.index(focus) if focus in choices else -1
            choices[(current + step) % len(choices)].setFocus(Qt.FocusReason.TabFocusReason)
            return True
        return False

    def change_hex(self, text):
        accent = normalize_accent(text)
        self.apply.setEnabled(accent is not None)
        if accent is not None:
            hue, saturation, value, _ = QColor(accent).getHsvF()
            self.update_previews(hue if hue >= 0 else self.hsv[0], saturation, value, accent)

    def format_hex(self):
        accent = normalize_accent(self.hex.text())
        if accent:
            self.hex.setText(accent.upper())

    def change_hue(self, degrees):
        self.choose_hsv(degrees / 360, *self.hsv[1:])

    def change_sv(self, saturation, value):
        self.choose_hsv(self.hsv[0], saturation, value)

    def choose_hsv(self, hue, saturation, value):
        accent = QColor.fromHsvF(hue, saturation, value).name()
        self.hex.setText(accent.upper())
        self.apply.setEnabled(True)
        self.update_previews(hue, saturation, value, accent)

    def update_previews(self, hue, saturation, value, accent):
        self.hsv = hue, saturation, value
        self.field.set_hsv(*self.hsv)
        with QSignalBlocker(self.hue):
            self.hue.setValue(min(359, round(hue * 360)))
        if accent != self.color:
            self.color = accent
            for mode, preview in self.previews.items():
                preview.set_colors(theme_colors(mode, accent, self.color_style, self.pure_black))


class ThemePage(QWidget):
    back_requested = Signal()
    mode_requested = Signal(str)
    accent_requested = Signal(str)
    style_requested = Signal(str)
    pure_black_requested = Signal(bool)
    glass_requested = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        page = QVBoxLayout(content)
        page.setContentsMargins(24, 24, 24, 24)
        column = QWidget()
        column.setMaximumWidth(620)
        column_layout = QVBoxLayout(column)
        column_layout.setContentsMargins(0, 0, 0, 0)
        column_layout.setSpacing(8)
        self.header = SettingsHeader()
        self.header.back_requested.connect(self.back_requested)
        column_layout.addWidget(self.header)
        column_layout.addSpacing(6)
        self.preview = ThemePreview()
        column_layout.addWidget(self.preview)
        column_layout.addSpacing(8)
        self.modes_title = ThemeSectionLabel("主题模式")
        column_layout.addWidget(self.modes_title)
        modes_card, self.modes, self.mode_previews = self.preview_choices(THEME_MODES, self.mode_requested)
        column_layout.addWidget(modes_card)

        column_layout.addSpacing(8)
        self.accents_title = ThemeSectionLabel("主题色彩", icon="palette")
        column_layout.addWidget(self.accents_title)
        card = QFrame()
        card.setObjectName("themeSettingsCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)
        colors = QHBoxLayout()
        colors.setContentsMargins(8, 4, 8, 4)
        colors.setSpacing(4)
        self.swatches = {color: AccentSwatch(name, color) for name, color in ACCENTS}
        self.custom_swatch = AccentSwatch("自定义主题色", DARK["accent"])
        for swatch in (*self.swatches.values(), self.custom_swatch):
            swatch.clicked.connect(lambda _, swatch=swatch: self.accent_requested.emit(swatch.color))
            colors.addWidget(swatch)
        self.add_color = QPushButton("+")
        self.add_color.setObjectName("addThemeColor")
        self.add_color.setFixedSize(32, 32)
        self.add_color.clicked.connect(
            lambda: self.drawer.open(self.accent, self.preview.canvas.image, self.color_style, self.pure_black)
        )
        colors.addWidget(self.add_color)
        colors.addStretch(1)
        card_layout.addLayout(colors)
        divider = QFrame()
        divider.setObjectName("settingsDivider")
        divider.setFixedHeight(1)
        card_layout.addWidget(divider)
        self.style_row = SettingsRow(marker=SettingsChevron(dropdown=True))
        card_layout.addWidget(self.style_row)
        self.style_menu = SettingsPopover(self, self.style_row, COLOR_STYLES, backdrop=scroll)
        self.style_row.clicked.connect(self.style_menu.open)
        self.style_menu.chosen.connect(self.style_requested)
        scroll.verticalScrollBar().valueChanged.connect(self.style_menu.hide)
        column_layout.addWidget(card)

        column_layout.addSpacing(8)
        self.black_title = ThemeSectionLabel("纯黑模式", icon="moon")
        column_layout.addWidget(self.black_title)
        black_card, self.black_modes, self.black_previews = self.preview_choices(BLACK_MODES, self.pure_black_requested)
        column_layout.addWidget(black_card)

        column_layout.addSpacing(8)
        self.glass_title = ThemeSectionLabel("液态玻璃", icon="droplet")
        column_layout.addWidget(self.glass_title)
        glass_card, self.glass_modes, _ = self.preview_choices(GLASS_MODES, self.glass_requested, previews=False)
        column_layout.addWidget(glass_card)

        centered = QHBoxLayout()
        centered.addStretch(1)
        centered.addWidget(column, 100)
        centered.addStretch(1)
        page.addLayout(centered)
        page.addStretch(1)
        self.drawer = ColorDrawer(self)
        self.drawer.applied.connect(self.accent_requested)

    @staticmethod
    def preview_choices(labels, requested, *, previews=True):
        card = QFrame()
        card.setObjectName("themeSettingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        rows, badges = {}, {}
        for key in labels:
            preview = ThemeModePreview() if previews else None
            row = SettingsRow(role="themeModeRow", leading=preview)
            row.setProperty("lastMode", key == next(reversed(labels)))
            row.setCheckable(True)
            row.clicked.connect(lambda _, key=key: requested.emit(key))
            layout.addWidget(row)
            rows[key], badges[key] = row, preview
        return card, rows, badges

    def set_appearance(self, mode, accent, colors, color_style, pure_black, glass_mode):
        self.mode, self.accent = mode, accent
        self.color_style, self.pure_black = color_style, pure_black
        self.glass_mode = glass_mode
        self.preview.set_colors(colors)
        self.custom_swatch.setVisible(accent not in self.swatches)
        self.custom_swatch.color = accent
        self.colors = colors
        for heading in (self.modes_title, self.accents_title, self.black_title, self.glass_title):
            heading.foreground = QColor(colors["muted"])
            heading.update()
        light = theme_colors("light", accent, color_style)
        dark = theme_colors("dark", accent, color_style, pure_black)
        self.mode_previews["light"].set_colors(light)
        self.mode_previews["dark"].set_colors(dark)
        self.mode_previews["auto"].set_colors(light, dark)
        for pure, badge in self.black_previews.items():
            badge.set_colors(theme_colors("dark", accent, color_style, pure))
        self.retranslate()

    def retranslate(self):
        self.header.set_appearance("主题", self.colors)
        self.preview.retranslate()
        self.modes_title.retranslate()
        self.accents_title.retranslate()
        self.black_title.retranslate()
        self.glass_title.retranslate()
        for rows, labels, current in ((self.modes, THEME_MODES, self.mode),
                                      (self.black_modes, BLACK_MODES, self.pure_black)):
            for key, row in rows.items():
                row.set_labels(tr(labels[key]))
                row.setChecked(key == current)
                row.mark.setText("✓" if key == current else "")
        self.set_glass_mode(self.glass_mode)
        self.style_row.set_labels(tr("配色风格"), tr(COLOR_STYLES[self.color_style]))
        self.style_row.mark.color = QColor(self.colors["muted"])
        self.style_row.mark.update()
        self.style_menu.set_appearance(self.color_style, self.colors)
        self.add_color.setAccessibleName(tr("自定义主题色"))
        self.add_color.setToolTip(tr("自定义主题色"))
        for swatch in (*self.swatches.values(), self.custom_swatch):
            swatch.sync(self.accent, self.colors)
        self.drawer.retranslate()

    def set_glass_mode(self, mode):
        self.glass_mode = mode
        for key, row in self.glass_modes.items():
            row.set_labels(tr(GLASS_MODES[key]))
            row.setChecked(key == mode)
            row.mark.setText("✓" if key == mode else "")

    def resizeEvent(self, event):
        self.style_menu.hide()
        self.preview.setFixedHeight(max(126, min(224, event.size().height() - 520)))
        self.drawer.setGeometry(self.rect())
        super().resizeEvent(event)

    def hideEvent(self, event):
        self.style_menu.hide()
        self.drawer.hide()
        super().hideEvent(event)
