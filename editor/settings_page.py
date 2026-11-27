from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QInputDevice, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QStyle, QStyleOptionButton, QStylePainter, QVBoxLayout, QWidget,
)

from .i18n import LANGUAGES, tr
from .liquid_glass import GlassPane, MENU_GLASS, glass_enabled
from .theme import DARK, mix
from .theme_transition import ease_out_curve, motion_enabled, softened_pixmap, spring_position
from .widgets import draw_chevron, draw_color_picker


class SettingsIcon(QLabel):
    def __init__(self, *, language=False, keyboard=False):
        super().__init__()
        self.language = language
        self.keyboard = keyboard
        self.color = QColor(DARK["muted"])
        self.setFixedSize(20, 20)

    def paintEvent(self, event):
        painter = QPainter(self)
        center = QRectF(self.rect()).center()
        if self.keyboard:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(center)
            painter.setPen(QPen(self.color, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawRoundedRect(QRectF(-8, -5.5, 16, 11), 2, 2)
            for x in (-4, 0, 4):
                for y in (-2, 0):
                    painter.drawPoint(x, y)
            painter.drawLine(-3, 3, 3, 3)
            return
        if not self.language:
            draw_color_picker(painter, center, self.color)
            return

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(center)
        painter.setPen(QPen(self.color, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        bubble = QPainterPath(QPointF(-5.5, -6.5))
        bubble.lineTo(5.5, -6.5)
        bubble.quadTo(7.5, -6.5, 7.5, -4.5)
        bubble.lineTo(7.5, 2.8)
        bubble.quadTo(7.5, 4.8, 5.5, 4.8)
        bubble.lineTo(-0.8, 4.8)
        bubble.lineTo(-4.6, 7.5)
        bubble.lineTo(-4.6, 4.8)
        bubble.lineTo(-5.5, 4.8)
        bubble.quadTo(-7.5, 4.8, -7.5, 2.8)
        bubble.lineTo(-7.5, -4.5)
        bubble.quadTo(-7.5, -6.5, -5.5, -6.5)
        painter.drawPath(bubble)
        painter.drawPolyline(QPolygonF([QPointF(-2.8, 2.4), QPointF(0, -3.7), QPointF(2.8, 2.4)]))
        painter.drawLine(QPointF(-1.7, 0.5), QPointF(1.7, 0.5))


class SettingsChevron(QLabel):
    def __init__(self, *, dropdown=False):
        super().__init__()
        self.dropdown = dropdown
        self.color = QColor(DARK["muted"])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.translate(QRectF(self.rect()).center())
        if self.dropdown:
            painter.scale(0.75, 0.75)
            draw_chevron(painter, QPointF(0, -4), self.color, upward=True)
            draw_chevron(painter, QPointF(0, 4), self.color)
        else:
            painter.rotate(-90)
            painter.scale(1.2, 1.2)
            draw_chevron(painter, QPointF(), self.color)


class SettingsValueLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.frames = ()
        self.progress = 1.0
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=200)
        self.animation.setEasingCurve(ease_out_curve())
        self.animation.valueChanged.connect(self.set_progress)
        self.animation.finished.connect(self.reset_width)

    def change_text(self, text, animate):
        if self.text() == text:
            return
        old = self.grab() if animate and self.text() and self.isVisible() and motion_enabled(self) else QPixmap()
        self.animation.stop()
        self.reset_width()
        self.setText(text)
        if old.isNull() or not text:
            return
        ratio = self.devicePixelRatioF()
        width = self.sizeHint().width()
        new = QPixmap(round(width * ratio), round(self.height() * ratio))
        new.setDevicePixelRatio(ratio)
        new.fill(Qt.GlobalColor.transparent)
        painter = QPainter(new)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(QRectF(0, 0, width, self.height()), int(self.alignment()), text)
        painter.end()
        self.frames = old, new
        self.set_progress(0.0)
        self.animation.start()

    def set_progress(self, progress):
        self.progress = progress
        old, new = (frame.deviceIndependentSize().width() for frame in self.frames)
        self.setFixedWidth(round(old + (new - old) * progress))
        self.update()

    def reset_width(self):
        self.frames = ()
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        self.update()

    def paintEvent(self, event):
        if not self.frames:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for frame, opacity in zip(self.frames, (1 - self.progress, self.progress)):
            size = frame.deviceIndependentSize()
            image = softened_pixmap(frame, 4 * (1 - opacity))
            painter.setOpacity(opacity)
            painter.drawPixmap(QRectF(self.width() - size.width(), 0, size.width(), size.height()),
                               image, QRectF(image.rect()))


class SettingsRow(QPushButton):
    def __init__(self, name="", value="", *, role="settingsRow", leading=None, marker=None):
        super().__init__()
        self.setObjectName(role)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name = QLabel()
        self.name.setObjectName("settingsRowTitle")
        self.value = SettingsValueLabel()
        self.animate_value = False
        self.highlight_suppressed = False
        self.keyboard_focus_only = role in ("settingsOption", "shortcutRow") or (
            isinstance(marker, SettingsChevron) and marker.dropdown
        )
        self.value.animation.finished.connect(self.update)
        self.value.setObjectName("settingsValue")
        self.mark = marker if marker is not None else QLabel()
        if marker is None:
            self.mark.setObjectName("settingsMark")
        self.mark.setFixedWidth(16)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for label in (self.name, self.value, self.mark):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setSpacing(4 if marker is not None else 8)
        if leading is not None:
            layout.setContentsMargins(16, 0, 14, 0)
            leading.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(leading)
            layout.addSpacing(8)
        else:
            layout.setContentsMargins(12, 0, 10, 0)
        layout.addWidget(self.name, 1)
        layout.addWidget(self.value)
        layout.addWidget(self.mark)
        self.set_labels(name, value)

    def set_labels(self, name, value=""):
        self.name.setText(name)
        self.value.change_text(value, self.animate_value)
        self.value.setVisible(bool(value))
        self.setAccessibleName(f"{name}, {value}" if value else name)

    def nextCheckState(self):
        # Checked rows reflect applied settings.
        pass

    def suppress_highlight(self, suppressed):
        self.highlight_suppressed = suppressed
        self.update()

    def paintEvent(self, event):
        if self.highlight_suppressed or self.value.frames:
            return
        if not self.keyboard_focus_only:
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        if not option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            option.state &= ~QStyle.StateFlag.State_HasFocus
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)


class SettingsBackButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("settingsBack")
        self.setFixedSize(self.sizeHint())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.background = QColor(DARK["control"])
        self.foreground = QColor(DARK["text"])
        self.scale = 1.0
        self.animation = QVariantAnimation(self, duration=125)
        self.animation.setEasingCurve(ease_out_curve())
        self.animation.valueChanged.connect(self.set_scale)

    def sizeHint(self) -> QSize:
        return QSize(40, 40)

    def set_scale(self, scale):
        self.scale = scale
        self.update()

    def set_hovered(self, hovered):
        self.animation.stop()
        if not motion_enabled(self):
            self.set_scale(1.0)
            return
        target = 1.1 if hovered else 1.0
        if self.scale != target:
            self.animation.setStartValue(self.scale)
            self.animation.setEndValue(target)
            self.animation.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.set_hovered(event.deviceType() in (QInputDevice.DeviceType.Mouse, QInputDevice.DeviceType.TouchPad))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.set_hovered(False)

    def hideEvent(self, event):
        self.animation.stop()
        self.set_scale(1.0)
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(QRectF(self.rect()).center())
        painter.scale(self.scale, self.scale)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.background)
        painter.drawEllipse(QPointF(), 17, 17)
        painter.setPen(QPen(self.foreground, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF([QPointF(-0.9, -5.4), QPointF(-6.3, 0), QPointF(-0.9, 5.4)]))
        painter.drawLine(QPointF(-6.3, 0), QPointF(6.3, 0))


class SettingsHeader(QWidget):
    back_requested = Signal()

    def __init__(self):
        super().__init__()
        self.back = SettingsBackButton()
        self.back.clicked.connect(self.back_requested)
        self.title = QLabel()
        self.title.setObjectName("settingsTitle")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.back)
        layout.addWidget(self.title, 1)

    def set_appearance(self, title, colors):
        self.back.setAccessibleName(tr("返回"))
        self.back.setToolTip(tr("返回"))
        self.back.background = QColor(colors["control"])
        self.back.foreground = QColor(colors["text"])
        self.back.update()
        self.title.setText(tr(title))


class SettingsPopoverEffect(QGraphicsEffect):
    def __init__(self, popover, content):
        super().__init__(content)
        self.popover = popover

    def draw(self, painter):
        popup = self.popover
        if popup.content_opacity <= 0:
            return
        if popup.progress == 1 and not popup.closing:
            self.drawSource(painter)
            return
        frame = self.sourcePixmap()
        image = frame if glass_enabled(popup) else softened_pixmap(frame, popup.content_blur)
        offset = popup.target.topLeft()
        origin = popup.rectangle.topLeft() - offset
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(popup.outline.translated(-offset.x(), -offset.y()), Qt.ClipOperation.IntersectClip)
        painter.setOpacity(popup.content_opacity)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRectF(origin, frame.deviceIndependentSize()), image, QRectF(image.rect()))
        painter.restore()


class SettingsPopover(QWidget):
    chosen = Signal(str)
    OPEN_DURATION = 450
    CLOSE_DURATION = 500

    def __init__(self, parent, trigger, labels, *, backdrop):
        super().__init__(parent)
        self.trigger = trigger
        self.labels = labels
        self.background = QColor(DARK["control"])
        self.current = next(iter(labels))
        self.pending = None
        self.closing = False
        self.restore_focus = True
        self.progress = 0.0
        self.anchor = QRectF()
        self.target = QRectF()
        self.rectangle = QRectF()
        self.roundness = 1.0
        self.shell_opacity = 0.0
        self.content_opacity = 0.0
        self.content_blur = 4.0
        self.outline = QPainterPath()
        self.radius = MENU_GLASS.radius
        self.glass = GlassPane(self, lambda: backdrop, MENU_GLASS, bounds=lambda: self.rectangle,
                               radius=lambda: self.radius)
        self.content = QWidget(self)
        self.content.setObjectName("settingsOptions")
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(2)
        self.options = {}
        for code, label in labels.items():
            option = SettingsRow(label, role="settingsOption")
            option.setCheckable(True)
            option.clicked.connect(lambda _, code=code: self.dismiss(code))
            layout.addWidget(option)
            self.options[code] = option
        self.effect = SettingsPopoverEffect(self, self.content)
        self.content.setGraphicsEffect(self.effect)
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self.animation.valueChanged.connect(self.render_motion)
        self.animation.finished.connect(self.finish_animation)
        self.hide()

    def set_appearance(self, current, colors):
        self.current = current
        self.background = QColor(mix(colors["toolbar"], colors["hover"], 0.66))
        self.setAccessibleName(self.trigger.name.text())
        for code, option in self.options.items():
            option.set_labels(tr(self.labels[code]))
            option.setChecked(code == current)
            option.mark.setText("✓" if code == current else "")
        self.update()

    def open(self):
        if self.isVisible():
            if self.closing and self.pending is None:
                self.closing = False
                self.restore_focus = True
                self.options[self.current].setFocus(Qt.FocusReason.PopupFocusReason)
                self.play()
            return
        page = self.parentWidget()
        value, marker = self.trigger.value, self.trigger.mark
        control = QRectF(value.mapTo(page, QPoint()), value.size()).united(
            QRectF(marker.mapTo(page, QPoint()), marker.size())
        )
        anchor = QRectF(0, 0, max(22, control.width() * 0.72), min(26, control.height()))
        anchor.moveCenter(control.center())
        right = self.trigger.mapTo(page, self.trigger.rect().topRight()).x() - 4
        width = max(148, self.content.sizeHint().width(), round(control.width()) + 12)
        height = self.content.sizeHint().height()
        top = max(8, min(round(control.center().y()) - height // 2, page.height() - height - 8))
        target = QRectF(right - width, top, width, height)
        bounds = anchor.united(target).adjusted(-8, -8, 8, 8).toAlignedRect().intersected(page.rect())
        self.setGeometry(bounds)
        offset = QPointF(self.pos())
        self.anchor = anchor.translated(-offset)
        self.target = target.translated(-offset)
        self.content.setGeometry(self.target.toAlignedRect())
        self.pending = None
        self.closing = False
        self.restore_focus = True
        self.rectangle = self.anchor
        self.roundness = 1.0
        self.shell_opacity = self.content_opacity = 0.0
        self.content_blur = 4.0
        self.progress = 0.0
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)
        self.options[self.current].setFocus(Qt.FocusReason.PopupFocusReason)
        self.play()

    def play(self):
        self.animation.stop()
        self.trigger.suppress_highlight(True)
        for option in self.options.values():
            option.suppress_highlight(True)
        self.start = (QRectF(self.rectangle), self.roundness, self.shell_opacity,
                      self.content_opacity, self.content_blur)
        self.animation.setDuration(self.CLOSE_DURATION if self.closing else self.OPEN_DURATION)
        if not motion_enabled(self):
            self.render_motion(1.0)
            self.finish_animation()
            return
        self.render_motion(0.0)
        self.animation.start()

    def render_motion(self, time):
        duration = self.animation.duration()
        elapsed = time * duration
        start, rounded, shell, opacity, blur = self.start
        goal = self.anchor if self.closing else self.target
        spring = spring_position(elapsed, duration, stiffness=196 if self.closing else 400,
                                 damping=1 if self.closing else 0.754)
        self.rectangle = QRectF(start.topLeft() * (1 - spring) + goal.topLeft() * spring,
                                start.bottomRight() * (1 - spring) + goal.bottomRight() * spring)
        amount = min(1.0, spring)
        if self.closing:
            self.progress = 1 - time
            self.roundness = rounded + (1 - rounded) * amount
            self.shell_opacity = shell * min(1, (1 - amount) * 12)
            content_time = min(1.0, elapsed / 100)
            self.content_opacity = opacity * (1 - content_time)
            self.content_blur = blur + (4 - blur) * content_time
        else:
            self.progress = time
            corners = spring_position(elapsed - 70, duration - 70, stiffness=324, damping=1)
            self.roundness = rounded * (1 - corners)
            self.shell_opacity = min(1, shell + amount * 5)
            self.content_opacity = opacity + (1 - opacity) * amount
            self.content_blur = blur * (1 - amount)
        half_side = min(self.rectangle.width(), self.rectangle.height()) / 2
        self.radius = 12 + (half_side - 12) * self.roundness
        self.outline = QPainterPath()
        self.outline.addRoundedRect(self.rectangle, self.radius, self.radius)
        self.glass.invalidate()
        self.effect.update()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.shell_opacity)
        if not self.glass.paint(painter):
            painter.fillPath(self.outline, self.background)

    def dismiss(self, code=None, *, restore_focus=True):
        if self.closing or not self.isVisible():
            return
        self.pending = code
        self.closing = True
        self.restore_focus = restore_focus
        self.play()

    def finish_animation(self):
        if self.closing:
            self.hide()
            if self.restore_focus and self.trigger.isVisible():
                self.trigger.setFocus(Qt.FocusReason.PopupFocusReason)
        else:
            for option in self.options.values():
                option.suppress_highlight(False)

    def hideEvent(self, event):
        self.animation.stop()
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        code, self.pending = self.pending, None
        self.trigger.animate_value = code is not None and code != self.current
        try:
            if code is not None:
                self.chosen.emit(code)
        finally:
            self.trigger.animate_value = False
            self.trigger.suppress_highlight(False)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            point = event.globalPosition().toPoint()
            local = self.mapFromGlobal(point)
            on_trigger = self.trigger.rect().contains(self.trigger.mapFromGlobal(point))
            if self.closing and on_trigger:
                self.open()
                return True
            if not self.outline.contains(QPointF(local)):
                self.dismiss(restore_focus=on_trigger)
                return on_trigger or (isinstance(watched, QWidget) and self.isAncestorOf(watched))
            if self.closing or self.progress < 0.98:
                return True
        if kind == QEvent.Type.WindowDeactivate and watched is self.window():
            self.hide()
        if kind == QEvent.Type.KeyPress and isinstance(watched, QWidget) and watched.window() is self.window():
            if self.closing:
                return True
            key = event.key()
            options = list(self.options.values())
            current = QApplication.focusWidget()
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End,
                       Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                index = options.index(current) if current in options else 0
                if key == Qt.Key.Key_Home:
                    index = 0
                elif key == Qt.Key.Key_End:
                    index = len(options) - 1
                else:
                    index += -1 if key in (Qt.Key.Key_Up, Qt.Key.Key_Backtab) else 1
                options[index % len(options)].setFocus(Qt.FocusReason.TabFocusReason)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and current in options:
                current.click()
                return True
        return False


class SettingsPage(QWidget):
    back_requested = Signal()
    theme_requested = Signal()
    shortcuts_requested = Signal()
    language_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("settingsPage")
        self.language = "zh_CN"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        column = QWidget()
        column.setMaximumWidth(620)
        content = QVBoxLayout(column)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        self.header = SettingsHeader()
        self.header.back_requested.connect(self.back_requested)
        content.addWidget(self.header)
        content.addSpacing(12)
        group = QFrame()
        group.setObjectName("settingsGroup")
        rows = QVBoxLayout(group)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        self.language_icon = SettingsIcon(language=True)
        self.language_row = SettingsRow(leading=self.language_icon, marker=SettingsChevron(dropdown=True))
        self.language_row.setProperty("firstRow", True)
        rows.addWidget(self.language_row)
        divider = QFrame()
        divider.setObjectName("settingsDivider")
        divider.setFixedHeight(1)
        rows.addWidget(divider)
        self.theme_icon = SettingsIcon()
        self.theme_row = SettingsRow(leading=self.theme_icon, marker=SettingsChevron())
        self.theme_row.setProperty("middleRow", True)
        self.theme_row.clicked.connect(self.theme_requested)
        rows.addWidget(self.theme_row)
        divider = QFrame()
        divider.setObjectName("settingsDivider")
        divider.setFixedHeight(1)
        rows.addWidget(divider)
        self.shortcuts_icon = SettingsIcon(keyboard=True)
        self.shortcuts_row = SettingsRow(leading=self.shortcuts_icon, marker=SettingsChevron())
        self.shortcuts_row.clicked.connect(self.shortcuts_requested)
        rows.addWidget(self.shortcuts_row)
        content.addWidget(group)
        centered = QHBoxLayout()
        centered.addStretch(1)
        centered.addWidget(column, 100)
        centered.addStretch(1)
        layout.addLayout(centered)
        layout.addStretch(1)
        self.popover = SettingsPopover(self, self.language_row, LANGUAGES, backdrop=column)
        self.language_row.clicked.connect(self.popover.open)
        self.popover.chosen.connect(self.language_requested)

    def set_appearance(self, language, colors):
        self.language = language
        self.header.set_appearance("工具", colors)
        self.language_row.set_labels(tr("语言"), LANGUAGES[language])
        self.theme_row.set_labels(tr("主题"))
        self.shortcuts_row.set_labels(tr("快捷键管理"))
        for icon in (self.language_icon, self.theme_icon, self.shortcuts_icon,
                     self.language_row.mark, self.theme_row.mark, self.shortcuts_row.mark):
            icon.color = QColor(colors["muted"])
            icon.update()
        self.popover.set_appearance(language, colors)

    def resizeEvent(self, event):
        self.popover.hide()
        super().resizeEvent(event)

    def hideEvent(self, event):
        self.popover.hide()
        super().hideEvent(event)
