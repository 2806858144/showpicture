from math import ceil, pi, sin
from random import sample

from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRect, QTime, QTimer, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QTextOption
from PySide6.QtWidgets import (
    QFrame, QGraphicsEffect, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
    QApplication, QStackedWidget, QStyle, QTextEdit, QVBoxLayout, QWidget,
)

from tone.local import MASK_NAMES
from .assistant_client import FIELDS, LOCAL_FIELDS, NONNEGATIVE_FIELDS, slider_values
from .i18n import tr
from .theme_transition import ease_out_curve, motion_enabled, spring_position
from .widgets import KeyboardFocusButton, KeyboardFocusToolButton, paint_check_mark


# Each row pairs a learning prompt with one for an open photo.
EXAMPLE_PROMPTS = (
    ("怎样提亮偏暗的照片？", "分析这张照片"),
    ("色温和饱和度怎么调？", "提亮暗部，保留高光"),
    ("风景照发灰，先调什么？", "给我一组低饱和胶片参数"),
    ("逆光人像怎么保留天空细节？", "帮我把色温调暖一点"),
    ("怎样只提亮画面的一部分？", "帮我提亮选中的区域"),
)


def message_label(text, name):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setObjectName(name)
    return label


class MessageText(QTextEdit):
    """Expose the entire wrapped document to the outer conversation scrollbar."""

    def __init__(self, text, user):
        super().__init__()
        self.setObjectName("assistantUser" if user else "assistantReply")
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self.fit_document)
        self.setPlainText(text)

    def fit_bubble(self, viewport_width):
        metrics = self.fontMetrics()
        natural = max((metrics.horizontalAdvance(line) for line in self.toPlainText().splitlines()), default=0)
        self.setFixedWidth(min(max(32, round(viewport_width * .82) - 20), natural + 10))

    def fit_document(self):
        margins = self.contentsMargins()
        height = ceil(self.document().size().height()) + margins.top() + margins.bottom()
        if self.height() != height:
            self.setFixedHeight(max(1, height))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_document()

    def wheelEvent(self, event):
        event.ignore()


class MessageAction(KeyboardFocusToolButton):
    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        self.setObjectName("assistantMessageAction")
        self.setFixedSize(23, 23)
        self.feedback = QTimer(self, singleShot=True, interval=1400)
        self.feedback.timeout.connect(self.refresh)
        self.refresh()

    def refresh(self):
        caption = tr("已复制" if self.feedback.isActive() else self.caption)
        self.setAccessibleName(caption)
        self.setToolTip(caption)
        self.update()

    def copy_text(self, text):
        QApplication.clipboard().setText(text)
        self.feedback.start()
        self.refresh()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        state = self.style_option().state
        colors = self.window().colors
        active = state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus)
        ink = colors["text" if active else "muted"] if self.isEnabled() else colors["disabled_text"]
        if self.feedback.isActive():
            paint_check_mark(painter, self.rect(), QColor(colors["accent_label"]))
            painter.end()
            return
        painter.translate(3, 3)
        painter.setPen(QPen(QColor(ink), 1.3, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if self.caption == "复制消息":
            painter.drawRoundedRect(2, 5, 9, 10, 2, 2)
            painter.drawLine(6, 2, 13, 2)
            painter.drawLine(14, 3, 14, 11)
        else:
            painter.drawPolygon([QPoint(2, 14), QPoint(3, 10), QPoint(11, 2),
                                 QPoint(14, 5), QPoint(6, 13)])
            painter.drawLine(10, 4, 12, 6)
        painter.end()


class WaitingIndicator(QWidget):
    def __init__(self, icon):
        super().__init__()
        self.icon = icon
        self.phase = 0.0
        self.opacity = 1.0
        self.setFixedSize(76, 30)
        self.setAccessibleName(tr("等待回复…"))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.beat = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1080)
        self.beat.setLoopCount(-1)
        self.beat.valueChanged.connect(self.set_phase)

    def set_phase(self, phase):
        self.phase = phase
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.opacity == 1.0 and motion_enabled(self):
            self.beat.start()

    def hideEvent(self, event):
        self.beat.stop()
        super().hideEvent(event)

    def fade_out(self):
        self.beat.stop()
        self.raise_()
        fade = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=100)
        fade.valueChanged.connect(self.set_opacity)
        fade.finished.connect(self.deleteLater)
        fade.start()

    def set_opacity(self, opacity):
        self.opacity = opacity
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.opacity)
        self.icon.paint(painter, QRect(0, 2, 26, 26))
        painter.setBrush(self.palette().windowText())
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(3):
            step = (self.phase - index * 0.13) / 0.34
            lift = sin(pi * step) ** 2 if 0 < step < 1 else 0
            painter.setOpacity(self.opacity * (0.52 + 0.40 * lift))
            painter.drawEllipse(QPointF(37 + index * 11, 17 - 4 * lift), 2.6, 2.6)
        painter.end()


class MessageEntrance(QGraphicsEffect):
    """Paint a new item in motion while its layout keeps the final geometry."""

    def __init__(self, widget, duration, *, bubble=False, rise=0, delay=0):
        super().__init__(widget)
        self.target = widget
        self.bubble = bubble
        self.rise = rise
        self.progress = self.opacity = 0.0
        self.scale = 0.95 if bubble else 1.0
        curve = ease_out_curve()
        self.clock = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=delay + duration)

        def advance(_):
            elapsed = max(0, self.clock.currentTime() - delay)
            self.progress = curve.valueForProgress(elapsed / duration)
            self.opacity = 1 - (1 - elapsed / duration) ** 2
            if bubble:
                spring = spring_position(elapsed, duration, stiffness=1000, damping=0.64)
                self.scale = 0.95 + 0.05 * spring
            self.update()

        self.clock.valueChanged.connect(advance)
        self.clock.finished.connect(self.finish)
        widget.setGraphicsEffect(self)
        self.clock.start()

    def boundingRectFor(self, rect):
        return rect.adjusted(-ceil(rect.width() * 0.012) if self.bubble else 0,
                             -ceil(rect.height() * 0.012) if self.bubble else 0, 5 if self.bubble else 0, self.rise)

    def draw(self, painter):
        if self.opacity <= 0:
            return
        painter.save()
        painter.setOpacity(painter.opacity() * self.opacity)
        remaining = 1 - self.progress
        painter.translate(5 * remaining if self.bubble else 0, self.rise * remaining)
        if self.bubble:
            origin = self.sourceBoundingRect().bottomRight()
            painter.translate(origin)
            painter.scale(self.scale, self.scale)
            painter.translate(-origin)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        offset = QPoint()
        frame = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, offset,
                                  QGraphicsEffect.PixmapPadMode.NoPad)
        painter.drawPixmap(offset, frame)
        painter.restore()

    def finish(self):
        self.target.setGraphicsEffect(None)


class AdjustmentCard(QFrame):
    requested = Signal()

    def __init__(self, changes, edits, *, mask=None, mask_index=None, face_frame=None, background=None):
        super().__init__()
        self.setObjectName("assistantCard")
        self.changes = changes
        self.face_frame = face_frame
        self.background = background
        self.mask_index = mask_index
        self.mask_kind = mask.kind if mask is not None else None
        self.names = {}
        self.old_values = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(10)
        grid.setColumnStretch(0, 1)
        self.target_label = QLabel()
        grid.addWidget(self.target_label, 0, 0, 1, 4)
        for row, (key, value) in enumerate(changes.items(), 1):
            self.names[key] = QLabel()
            self.old_values[key] = QLabel()
            self.old_values[key].setObjectName("assistantMuted")
            grid.addWidget(self.names[key], row, 0)
            grid.addWidget(self.old_values[key], row, 1, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(QLabel("→"), row, 2)
            grid.addWidget(QLabel(format_value(value, key)), row, 3, Qt.AlignmentFlag.AlignRight)
        self.set_before(edits, mask)
        self.status = QLabel()
        self.status.setObjectName("assistantMuted")
        self.button = KeyboardFocusButton()
        self.button.setObjectName("assistantAction")
        self.button.clicked.connect(self.requested)
        row = len(changes) + 1
        grid.addWidget(self.status, row, 0)
        grid.addWidget(self.button, row, 1, 1, 3)
        self.set_state("pending")

    def set_before(self, edits, mask=None):
        for key, value in slider_values(self.changes, edits, mask).items():
            self.old_values[key].setText(format_value(value, key))

    def set_state(self, state):
        self.state = state
        self.refresh()

    def refresh(self):
        fields = FIELDS
        if self.background is not None:
            self.target_label.setText(tr("背景：{color}", color=tr(self.background)))
        elif self.mask_index is None:
            self.target_label.setText(tr("检测到的人脸" if self.changes.keys() == {"beauty"} else "整张图片"))
        else:
            fields = LOCAL_FIELDS
            self.target_label.setText(tr("区域 {number} · {kind}", number=self.mask_index + 1,
                                         kind=tr(MASK_NAMES[self.mask_kind])))
        for key, label in self.names.items():
            label.setText(tr(fields[key]))
        status = {"pending": "待应用", "expired": "未应用", "applied": "已应用", "undone": "已撤销"}
        self.status.setText(tr(status[self.state]))
        actions = {"pending": "应用参数", "applied": "撤销", "undone": "再次应用"}
        action = actions.get(self.state)
        self.button.setVisible(bool(action) and self.button.isEnabled())
        if action:
            self.button.setText(tr(action))


def format_value(value, key):
    return f"{value:+d}" if value and key not in NONNEGATIVE_FIELDS else str(value)


class Conversation(QStackedWidget):
    example_selected = Signal(str)
    edit_requested = Signal(QWidget, str)

    def __init__(self):
        super().__init__()
        welcome = QWidget()
        empty = QVBoxLayout(welcome)
        empty.setContentsMargins(5, 0, 5, 0)
        empty.setSpacing(8)
        empty.addStretch(2)
        self.mark = QLabel()
        empty.addWidget(self.mark)
        self.question = message_label("", "assistantQuestion")
        empty.addWidget(self.question)
        empty.addSpacing(7)
        self.has_document = False
        self.selected_examples = sample(EXAMPLE_PROMPTS, 2)
        self.examples = []
        for _ in self.selected_examples:
            button = KeyboardFocusButton()
            button.setObjectName("assistantExample")
            row = QHBoxLayout(button)
            row.setContentsMargins(0, 0, 4, 0)
            row.addStretch()
            arrow = QLabel("↗")
            arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(arrow)
            button.clicked.connect(lambda checked=False, b=button: self.example_selected.emit(b.property("prompt")))
            empty.addWidget(button)
            self.examples.append(button)
        empty.addStretch(3)
        self.addWidget(welcome)

        self.waiting = None
        self.wait_stage = None
        self.editing_enabled = True
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.feed = QVBoxLayout(body)
        self.feed.setContentsMargins(0, 10, 4, 8)
        self.feed.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.feed.setSpacing(12)
        self.scroll.setWidget(body)
        self.scroll.viewport().installEventFilter(self)
        self.addWidget(self.scroll)
        self.follow = True
        self.arrival = QElapsedTimer()
        self.scrolling = False
        self.scroll_motion = QVariantAnimation(self, duration=200)
        self.scroll_motion.setEasingCurve(ease_out_curve())
        self.scroll_motion.valueChanged.connect(self.scroll_frame)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self.follow_bottom)
        bar.valueChanged.connect(self.scroll_changed)
        bar.sliderPressed.connect(self.scroll_motion.stop)

    def scroll_frame(self, value):
        self.scrolling = True
        self.scroll.verticalScrollBar().setValue(round(value))
        self.scrolling = False

    def scroll_changed(self, value):
        if not self.scrolling:
            self.scroll_motion.stop()
            self.follow = value >= self.scroll.verticalScrollBar().maximum() - 2

    def follow_bottom(self, _, high):
        if not self.follow:
            return
        bar = self.scroll.verticalScrollBar()
        self.scroll_motion.stop()
        if (not self.arrival.isValid() or self.arrival.elapsed() > 240 or high <= bar.value()
                or not self.isVisible()):
            self.scroll_frame(high)
            return
        # A long reply may span many screens. Only animate its last short stretch.
        start = max(bar.value(), high - min(100, self.scroll.viewport().height() // 3))
        self.scroll_frame(start)
        self.scroll_motion.setStartValue(float(start))
        self.scroll_motion.setEndValue(float(high))
        self.scroll_motion.start()

    def refresh(self, loaded):
        self.finish_entrances()
        self.has_document = loaded
        self.question.setText(tr("想怎么调整这张图？" if loaded else "想了解哪种修图方法？"))
        self.update_examples()
        for card in self.findChildren(AdjustmentCard):
            card.refresh()

        for action in self.findChildren(MessageAction):
            action.refresh()
        self.refresh_wait_stage()

    def set_editing_enabled(self, enabled):
        if self.editing_enabled == enabled:
            return
        self.editing_enabled = enabled
        for action in self.findChildren(MessageAction):
            if action.caption == "编辑消息":
                action.setEnabled(enabled)

    def update_examples(self):
        for button, (learning, editing) in zip(self.examples, self.selected_examples):
            prompt = tr(editing if self.has_document else learning)
            button.setProperty("prompt", prompt)
            button.setText(prompt)

    def shuffle_examples(self):
        self.selected_examples = sample(EXAMPLE_PROMPTS, len(self.examples))
        self.update_examples()

    def showEvent(self, event):
        super().showEvent(event)
        if self.currentIndex() == 0:
            self.shuffle_examples()

    def begin_wait(self, icon):
        self.begin_arrival()
        slot = QWidget()
        layout = QVBoxLayout(slot)
        layout.setContentsMargins(0, 0, 0, 0)
        self.waiting = WaitingIndicator(icon)
        layout.addWidget(self.waiting)
        self.feed.addWidget(slot)

    def set_wait_stage(self, source, **fields):
        self.wait_stage = source, fields
        self.refresh_wait_stage()

    def refresh_wait_stage(self):
        if self.wait_stage is not None and self.waiting is not None:
            source, fields = self.wait_stage
            text = tr(source, **{name: tr(value) for name, value in fields.items()})
            layout = self.waiting.parentWidget().layout()
            if layout.count() == 1:
                layout.addWidget(message_label(text, "assistantMuted"))
            else:
                layout.itemAt(1).widget().setText(text)

    def end_wait(self):
        if self.waiting is not None:
            slot = self.waiting.parentWidget()
            self.waiting = self.wait_stage = None
            self.remove_message(slot)

    def append_message(self, text, user=False, *, completes_request=False):
        wrapper = QWidget()
        wrapper.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        block = QVBoxLayout(wrapper)
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(2)
        message = MessageText(text, user)
        if user:
            message.fit_bubble(self.scroll.viewport().width())
            bubble = QFrame()
            bubble.setObjectName("assistantUserBubble")
            content = QVBoxLayout(bubble)
            content.setContentsMargins(10, 6, 10, 6)
            content.addWidget(message)
            block.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignRight)
        else:
            block.addWidget(message)
        row = QHBoxLayout()
        row.setSpacing(2)
        if user:
            row.addStretch()
        stamp = QLabel(QTime.currentTime().toString("H:mm"))
        stamp.setObjectName("assistantMuted")
        row.addWidget(stamp)
        copy = MessageAction("复制消息")
        copy.clicked.connect(lambda: copy.copy_text(text))
        row.addWidget(copy)
        if user:
            edit = MessageAction("编辑消息")
            edit.setEnabled(self.editing_enabled)
            edit.clicked.connect(lambda: self.edit_requested.emit(wrapper, text))
            row.addWidget(edit)
        else:
            row.addStretch()
        footer = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        footer.setLayout(row)
        block.addWidget(footer)
        self.setCurrentIndex(1)
        animate = self.begin_arrival()
        if completes_request and self.waiting is not None:
            indicator, self.waiting = self.waiting, None
            self.wait_stage = None
            slot = indicator.parentWidget().layout()
            if slot.count() > 1:
                stage = slot.takeAt(1).widget()
                stage.hide()
                stage.deleteLater()
            slot.removeWidget(indicator)
            slot.addWidget(wrapper)
            if animate:
                indicator.fade_out()
            else:
                indicator.hide()
                indicator.deleteLater()
        else:
            self.feed.addWidget(wrapper)
        if animate:
            if user:
                MessageEntrance(bubble, 230, bubble=True, rise=12)
                MessageEntrance(footer, 120, delay=90)
            else:
                MessageEntrance(wrapper, 220, rise=9)
        return wrapper

    def remove_message(self, widget):
        self.feed.removeWidget(widget)
        widget.hide()
        widget.deleteLater()

    def remove_from(self, widget, *, keep):
        index = self.feed.indexOf(widget)
        if index < 0:
            return
        for _ in range(index, self.feed.indexOf(keep)):
            old = self.feed.takeAt(index).widget()
            old.hide()
            old.deleteLater()

    def begin_arrival(self):
        animate = self.follow and self.isVisible() and motion_enabled(self)
        if animate:
            self.arrival.start()
        else:
            self.arrival.invalidate()
        return animate

    def append_card(self, card):
        self.feed.addWidget(card)
        if self.begin_arrival():
            MessageEntrance(card, 180, rise=6, delay=55)

    def finish_entrances(self):
        self.arrival.invalidate()
        self.scroll_motion.stop()
        if self.follow:
            self.scroll_frame(self.scroll.verticalScrollBar().maximum())
        for effect in self.findChildren(MessageEntrance):
            effect.finish()

    def hideEvent(self, event):
        self.finish_entrances()
        super().hideEvent(event)

    def resizeEvent(self, event):
        if event.oldSize().isValid() and event.oldSize().width() != event.size().width():
            self.finish_entrances()
        super().resizeEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Resize:
            for message in self.scroll.widget().findChildren(MessageText, "assistantUser"):
                message.fit_bubble(event.size().width())
        return super().eventFilter(watched, event)

    def clear(self):
        self.finish_entrances()
        self.waiting = self.wait_stage = None
        while self.feed.count():
            widget = self.feed.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.follow = True
        self.setCurrentIndex(0)
        self.shuffle_examples()
