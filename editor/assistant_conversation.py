import re
from math import ceil, cos, floor, radians, sin, tau
from random import sample

from PySide6.QtCore import (
    QIODevice, QSaveFile, QEasingCurve, QElapsedTimer, QEvent, QObject, QPoint, QPointF, Property, QRect, QRectF, QSize, QTime, QTimer, Qt,
    QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QRadialGradient, QTextOption
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox, QFrame, QGraphicsEffect, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
    QApplication, QStackedWidget, QStyle, QTextEdit, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from tone.local import MASK_NAMES
from .assistant_client import FIELDS, LOCAL_FIELDS, NONNEGATIVE_FIELDS, slider_values
from .i18n import tr
from .react_widget import ReactWidgetView
from .theme import DARK, mix
from .theme_transition import ease_out_curve, motion_enabled, spring_position
from .widgets import DisclosureButton, KeyboardFocusButton, KeyboardFocusToolButton, paint_check_mark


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


def user_text_menu(editor, position):
    menu = editor.createStandardContextMenu(position)
    for action in menu.actions():
        # Standard labels can include both a shortcut column and a localized mnemonic.
        label = action.text().partition("\t")[0]
        action.setText(re.sub(r"\s*\(&[A-Za-z]\)$", "", label).replace("&", ""))
        action.setShortcutVisibleInContextMenu(False)
    return menu


def show_user_text_menu(editor, event):
    position = editor.viewport().mapFromGlobal(event.globalPos())
    menu = user_text_menu(editor, position)
    menu.exec(event.globalPos())
    menu.deleteLater()
    event.accept()


class MessageText(QTextEdit):
    """Expose the entire wrapped document to the outer conversation scrollbar."""

    metrics_changed = Signal()

    def __init__(self, text, user, *, muted=False):
        super().__init__()
        self.user = user
        self.setObjectName("assistantUser" if user else "assistantStatus" if muted else "assistantReply")
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self.fit_document)
        self.setPlainText(text)

    def set_status_style(self, muted):
        if self.user:
            return
        name = "assistantStatus" if muted else "assistantReply"
        if self.objectName() != name:
            self.setObjectName(name)
            self.style().unpolish(self)
            self.style().polish(self)
            self.viewport().update()

    def fit_document(self):
        margins = self.contentsMargins()
        height = ceil(self.document().size().height()) + margins.top() + margins.bottom()
        if self.height() != height:
            self.setFixedHeight(max(1, height))

    def changeEvent(self, event):
        super().changeEvent(event)
        if self.user and event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.metrics_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_document()

    def contextMenuEvent(self, event):
        if self.user:
            show_user_text_menu(self, event)
        else:
            super().contextMenuEvent(event)

    def clear_text_selection(self):
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)

    def wheelEvent(self, event):
        event.ignore()


class UserBubble(QFrame):
    H_PADDING = 12
    V_PADDING = 6
    MAX_RADIUS = 16.0

    def __init__(self, message):
        super().__init__()
        self.setObjectName("assistantUserBubble")
        self.viewport_width = None
        self.text_clip = QWidget(self)
        self.text_clip.setObjectName("assistantUserTextClip")
        self.message = message
        message.setParent(self.text_clip)
        message.show()
        message.metrics_changed.connect(self.refit)

    def refit(self):
        if self.viewport_width is not None:
            self.fit_width(self.viewport_width)

    def fit_width(self, viewport_width):
        message = self.message
        message.ensurePolished()
        self.viewport_width = viewport_width
        doc = message.document()
        doc.setDefaultFont(message.font())
        doc.setTextWidth(-1)
        metrics = message.fontMetrics()
        advance = max((metrics.horizontalAdvance(line) for line in message.toPlainText().splitlines()), default=0)
        natural = max(ceil(doc.idealWidth()), advance)
        target = min(max(32, round(viewport_width * .82) - 2 * self.H_PADDING), natural + 3)
        message.setFixedWidth(target)
        doc.setTextWidth(target)
        message.fit_document()

        # Trim only the unused sides of the laid-out text. Keep the document's wrap width
        # and its own selection/copy behavior, including invisible whitespace.
        left, right = target, 0
        block = doc.begin()
        while block.isValid():
            layout = block.layout()
            offset = layout.position().x()
            for run in layout.glyphRuns(0, block.length() - 1):
                font = run.rawFont()
                for glyph, position in zip(run.glyphIndexes(), run.positions()):
                    bounds = font.boundingRect(glyph)
                    if not bounds.isEmpty():
                        x = offset + position.x()
                        left = min(left, x + bounds.left())
                        right = max(right, x + bounds.right())
            block = block.next()
        if right <= left:
            left, right = 0, target
        start, end = max(0, floor(left)), min(target, ceil(right))
        width, height = max(1, end - start), message.height()
        self.text_clip.setGeometry(self.H_PADDING, self.V_PADDING, width, height)
        message.move(-start, 0)
        self.setFixedSize(width + 2 * self.H_PADDING, height + 2 * self.V_PADDING)

    def corner_radius(self):
        return min(self.MAX_RADIUS, self.width() / 2, self.height() / 2)

    def contextMenuEvent(self, event):
        show_user_text_menu(self.message, event)

    def paintEvent(self, event):
        colors = getattr(self.window(), "colors", DARK)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["text_selected"]))
        radius = self.corner_radius()
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        painter.end()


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


class RetryButton(KeyboardFocusToolButton):
    DIAMETER = 24
    ICON_SIZE = 13
    STROKE_WIDTH = 1.6
    success_finished = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("assistantRetry")
        self.setFixedSize(32, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.state = "idle"
        self.hover_progress = 0.0
        self.pressed_scale = 1.0
        self.spin_angle = 0.0
        self.shake_offset = 0.0

        self.hover_anim = QVariantAnimation(self, duration=150)
        self.hover_anim.setEasingCurve(ease_out_curve())
        self.hover_anim.valueChanged.connect(self.set_hover_progress)

        self.spin_anim = QVariantAnimation(self, startValue=0.0, endValue=360.0, duration=1000)
        self.spin_anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.Linear))
        self.spin_anim.setLoopCount(-1)
        self.spin_anim.valueChanged.connect(self.set_spin_angle)

        self.shake_anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=300)
        self.shake_anim.valueChanged.connect(self.set_shake_progress)
        self.shake_anim.finished.connect(self.finish_shake)

        self.success_timer = QTimer(self, singleShot=True, interval=1200)
        self.success_timer.timeout.connect(self.finish_success)
        self.refresh()

    def circle_center(self):
        return QPointF(self.width() / 2, self.height() / 2 - 0.5)

    def hitButton(self, pos):
        delta = QPointF(pos) - self.circle_center()
        radius = self.DIAMETER / 2
        return delta.x() ** 2 + delta.y() ** 2 <= radius ** 2

    def refresh(self):
        caption = tr("重试")
        self.setAccessibleName(caption)
        self.setToolTip(caption)
        self.update()

    def set_hover_progress(self, value):
        self.hover_progress = float(value)
        self.update()

    def set_spin_angle(self, angle):
        self.spin_angle = float(angle)
        self.update()

    def set_shake_progress(self, progress):
        self.shake_offset = sin(float(progress) * 3 * tau) * (1.0 - float(progress)) * 3.5
        self.update()

    def finish_shake(self):
        self.shake_offset = 0.0
        if self.state == "error":
            self.state = "idle"
        self.update()

    def palette_colors(self):
        window = self.window()
        colors = getattr(window, "colors", DARK)
        dark = getattr(window, "theme_name", "dark") == "dark"
        if self.state == "success":
            return ("#2ea043" if dark else "#22c55e"), "#ffffff", dark
        if self.state != "loading" and not self.isEnabled():
            return ("#2A2D33" if dark else "#F1F3F5"), ("#e2e8f0" if dark else colors["muted"]), dark
        background = colors["accent"]
        if self.hover_progress > 0:
            background = mix(background, "#000000", 0.08 * self.hover_progress)
        return background, colors["accent_text"], dark

    def set_loading(self):
        self.hover_anim.stop()
        self.shake_anim.stop()
        self.success_timer.stop()
        self.state = "loading"
        self.hover_progress = 0.0
        self.pressed_scale = 1.0
        self.shake_offset = 0.0
        self.spin_angle = 0.0
        self.setEnabled(False)
        if motion_enabled(self) and self.isVisible():
            self.spin_anim.start()
        self.update()

    def set_success(self):
        self.hover_anim.stop()
        self.spin_anim.stop()
        self.shake_anim.stop()
        self.state = "success"
        self.hover_progress = 0.0
        self.pressed_scale = 1.0
        self.spin_angle = 0.0
        self.shake_offset = 0.0
        self.setEnabled(False)
        self.success_timer.start()
        self.update()

    def finish_success(self):
        if self.state != "success":
            return
        self.state = "idle"
        self.setEnabled(True)
        self.update()
        self.success_finished.emit()

    def set_failed(self):
        self.spin_anim.stop()
        self.success_timer.stop()
        self.shake_anim.stop()
        self.state = "error"
        self.spin_angle = 0.0
        self.pressed_scale = 1.0
        self.setEnabled(True)
        if motion_enabled(self) and self.isVisible():
            self.shake_anim.start()
        else:
            self.shake_offset = 0.0
            self.state = "idle"
        self.update()

    def reset_state(self):
        self.hover_anim.stop()
        self.spin_anim.stop()
        self.shake_anim.stop()
        self.success_timer.stop()
        self.state = "idle"
        self.hover_progress = 0.0
        self.pressed_scale = 1.0
        self.spin_angle = 0.0
        self.shake_offset = 0.0
        self.setEnabled(True)
        self.update()

    def animate_hover(self, target):
        self.hover_anim.stop()
        if motion_enabled(self):
            self.hover_anim.setStartValue(self.hover_progress)
            self.hover_anim.setEndValue(target)
            self.hover_anim.start()
        else:
            self.set_hover_progress(target)

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled() and self.state in ("idle", "error"):
            self.animate_hover(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.hover_progress > 0 or self.hover_anim.state() == QVariantAnimation.State.Running:
            self.animate_hover(0.0)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.hitButton(event.position().toPoint()):
            self.pressed_scale = 0.95
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.pressed_scale != 1.0:
            self.pressed_scale = 1.0
            self.update()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and self.isEnabled() and not event.isAutoRepeat()):
            self.pressed_scale = 0.95
            self.update()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if self.pressed_scale != 1.0:
            self.pressed_scale = 1.0
            self.update()
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        if self.pressed_scale != 1.0:
            self.pressed_scale = 1.0
            self.update()
        super().focusOutEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.state == "loading" and motion_enabled(self) and self.spin_anim.state() != QVariantAnimation.State.Running:
            self.spin_anim.start()

    def hideEvent(self, event):
        self.spin_anim.stop()
        self.pressed_scale = 1.0
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = self.circle_center()
        radius = self.DIAMETER / 2
        background, icon_color, _ = self.palette_colors()
        colors = getattr(self.window(), "colors", DARK)

        painter.translate(center.x() + self.shake_offset, center.y())
        painter.scale(self.pressed_scale, self.pressed_scale)

        shadow_radius = radius + 3
        shadow = QRadialGradient(0, 1, shadow_radius)
        shadow.setColorAt(0.0, QColor(0, 0, 0, 31))
        shadow.setColorAt(radius / shadow_radius, QColor(0, 0, 0, 20))
        shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QPointF(0, 1), shadow_radius, shadow_radius)

        painter.setBrush(QColor(background))
        painter.drawEllipse(QPointF(0, 0), radius, radius)

        if self.style_option().state & QStyle.StateFlag.State_HasFocus:
            ring = QColor(colors["accent_label"])
            ring.setAlpha(180)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ring, 1.6))
            painter.drawEllipse(QPointF(0, 0), radius + 2.0, radius + 2.0)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(icon_color), self.STROKE_WIDTH, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if self.state == "success":
            painter.drawPolyline([QPointF(-3.6, 0.3), QPointF(-0.8, 3.1), QPointF(3.9, -2.8)])
        else:
            painter.rotate(self.spin_angle + 90.0 * self.hover_progress)
            arc_radius = 4.5
            arc_rect = QRectF(-arc_radius, -arc_radius, arc_radius * 2, arc_radius * 2)
            # 顺时针画 290° 圆弧，头部停在右上角 35°（2 点钟方向）
            painter.drawArc(arc_rect, 325 * 16, -290 * 16)
            head = radians(35)
            tip = QPointF(arc_radius * cos(head), -arc_radius * sin(head))
            # 顺时针切线单位向量 (sin θ, cos θ)
            tx, ty = sin(head), cos(head)
            nx, ny = cos(head), -sin(head)
            wing = 2.6
            painter.drawPolyline([
                QPointF(tip.x() - tx * wing - nx * wing * 0.55, tip.y() - ty * wing - ny * wing * 0.55),
                tip,
                QPointF(tip.x() - tx * wing * 0.25 + nx * wing * 0.9, tip.y() - ty * wing * 0.25 + ny * wing * 0.9),
            ])
        painter.end()


class WaitingLatticeState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        loader = self.parent()
        return {
            "kind": "waiting",
            "visible": loader.isVisible(),
            "label": tr("等待回复…"),
            "color": loader.colors["text"],
            "surface": loader.colors["surface"],
            "reduceMotion": not motion_enabled(loader),
        }


class WaitingLattice(ReactWidgetView):
    def __init__(self, parent):
        super().__init__(parent)
        self.colors = DARK
        self.setFixedSize(22, 30)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.load_component(WaitingLatticeState(self), background=QColor(self.colors["surface"]))
        self.hide()

    def set_colors(self, colors):
        self.colors = colors
        self.page().setBackgroundColor(QColor(colors["surface"]))
        self.bridge.stateChanged.emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.bridge.stateChanged.emit()


class WaitingIndicator(QWidget):
    def __init__(self, icon, loader):
        super().__init__()
        self.icon = icon
        self.opacity = 1.0
        self.setFixedSize(56, 30)
        self.setAccessibleName(tr("等待回复…"))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        loader.setParent(self)
        loader.move(34, 0)
        loader.show()

    def fade_out(self):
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
        painter.end()


class MessageEntrance(QGraphicsEffect):
    """Paint a new item in motion while its layout keeps the final geometry."""

    def __init__(self, widget, duration, *, bubble=False, rise=0, delay=0):
        super().__init__(widget)
        self.target = widget
        self.bubble = bubble
        self.rise = rise
        self.progress = self.opacity = 0.0
        self.scale = 0.90 if bubble else 1.0
        curve = ease_out_curve()
        self.clock = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=delay + duration)

        def advance(_):
            elapsed = max(0, self.clock.currentTime() - delay)
            ratio = min(1.0, elapsed / duration)
            self.progress = curve.valueForProgress(ratio)
            self.opacity = 1 - (1 - ratio) ** 1.5
            if bubble:
                spring = spring_position(elapsed, duration, stiffness=420, damping=0.78)
                self.scale = 0.90 + 0.10 * spring
            self.update()

        self.clock.valueChanged.connect(advance)
        self.clock.finished.connect(self.finish)
        widget.setGraphicsEffect(self)
        self.clock.start()

    def boundingRectFor(self, rect):
        return rect.adjusted(-ceil(rect.width() * 0.02) if self.bubble else 0,
                             -ceil(rect.height() * 0.02) if self.bubble else 0, 8 if self.bubble else 0, self.rise)

    def draw(self, painter):
        if self.opacity <= 0:
            return
        painter.save()
        painter.setOpacity(painter.opacity() * self.opacity)
        remaining = 1 - self.progress
        painter.translate(8 * remaining if self.bubble else 0, self.rise * remaining)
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


class GeneratedImageCard(QFrame):
    def __init__(self, image):
        super().__init__()
        self.image = image
        self.setObjectName("assistantCard")
        layout = QVBoxLayout(self)
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setPixmap(QPixmap.fromImage(image.scaled(
            240, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
        layout.addWidget(preview)
        self.save = KeyboardFocusButton()
        self.save.clicked.connect(self.save_result)
        layout.addWidget(self.save)
        self.refresh()

    def refresh(self):
        self.save.setText(tr("保存生成的图片"))

    def save_result(self):
        title = tr("保存生成的图片")
        path, _ = QFileDialog.getSaveFileName(self, title, "", "PNG (*.png)")
        if not path:
            return
        output = QSaveFile(path)
        if not (output.open(QIODevice.OpenModeFlag.WriteOnly) and self.image.save(output, "PNG") and output.commit()):
            QMessageBox.warning(self, title, output.errorString())


class PreviewChoiceCard(QFrame):
    expired = Signal()
    requested = Signal(int)

    def __init__(self, choices):
        super().__init__()
        self.setObjectName("assistantCard")
        self.choices = [(choice[0], QPixmap.fromImage(choice[2])) for choice in choices]
        self.steps = [choice[3] if len(choice) > 3 else [] for choice in choices]
        self.index = 0
        layout = QVBoxLayout(self)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumWidth(1)
        self.preview.setFixedHeight(144)
        layout.addWidget(self.preview)
        row = QHBoxLayout()
        self.buttons = []
        for i in range(len(choices)):
            button = KeyboardFocusToolButton()
            button.setIcon(QIcon(self.choices[i][1]))
            button.setObjectName("filterPreset")
            button.setIconSize(QSize(54, 36))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, index=i: self.select(index))
            row.addWidget(button)
            self.buttons.append(button)
        layout.addLayout(row)
        self.details = message_label("", "assistantMuted")
        self.expand = DisclosureButton()
        self.expand.setVisible(any(self.steps))
        self.expand.toggled.connect(self.details.setVisible)
        layout.addWidget(self.expand)
        layout.addWidget(self.details)
        self.details.hide()
        self.apply = KeyboardFocusButton()
        self.apply.clicked.connect(lambda: self.requested.emit(self.index))
        layout.addWidget(self.apply)
        self.refresh()

    def refresh(self):
        for button, (name, _) in zip(self.buttons, self.choices):
            button.setText(tr(name))
        self.apply.setText(tr("应用所选方案" if self.apply.isEnabled() else "方案已关闭"))
        self.select(self.index)

    def select(self, index):
        self.index = index
        steps = self.steps[index]
        self.expand.setText(tr("执行步骤（{count}）", count=len(steps)))
        self.details.setText("\n".join(f"{i}. {label}" for i,label in enumerate(steps, 1)))
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)
        self.fit_preview()

    def fit_preview(self):
        self.preview.setPixmap(self.choices[self.index][1].scaled(
            max(1, self.width() - 24), self.preview.height(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_preview()

    def expire(self):
        self.expired.emit()
        self.requested.disconnect()
        self.apply.setEnabled(False)
        self.refresh()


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
        self.save_style = KeyboardFocusButton()
        self.save_style.setObjectName("assistantAction")
        self.can_save_style = False
        grid.addWidget(self.save_style, row + 1, 0, 1, 4)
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
        self.save_style.setText(tr("保存为调色风格"))
        self.save_style.setVisible(self.can_save_style and self.state == "applied" and self.button.isEnabled())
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
    content_changed = Signal()
    example_selected = Signal(str)
    edit_requested = Signal(QWidget, str)
    retry_requested = Signal(QWidget)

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
        self.selected_user_message = None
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
        self.wait_lattice = WaitingLattice(body)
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
        for card in self.findChildren(GeneratedImageCard):
            card.refresh()
        for card in self.findChildren(PreviewChoiceCard):
            card.refresh()

        for action in self.findChildren(MessageAction):
            action.refresh()
        for button in self.findChildren(RetryButton):
            button.refresh()
        for label in self.findChildren(QLabel, "assistantRetryError"):
            label.setText(tr("重试失败，请稍后再试"))
        self.refresh_wait_stage()

    def set_editing_enabled(self, enabled):
        if self.editing_enabled == enabled:
            return
        self.editing_enabled = enabled
        for action in self.findChildren(MessageAction):
            if action.caption == "编辑消息":
                action.setEnabled(enabled)
        for button in self.findChildren(RetryButton):
            if button.state not in ("loading", "success") and not button.isHidden():
                button.setEnabled(enabled)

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
        self.waiting = WaitingIndicator(icon, self.wait_lattice)
        layout.addWidget(self.waiting)
        stage = message_label("", "assistantMuted")
        stage.hide()
        layout.addWidget(stage)
        self.feed.addWidget(slot)
        self.refresh_wait_stage()

    def set_wait_stage(self, source, **fields):
        self.wait_stage = source, fields
        self.refresh_wait_stage()

    def clear_wait_stage(self):
        if self.wait_stage is not None:
            self.wait_stage = None
            self.refresh_wait_stage()

    def refresh_wait_stage(self):
        if self.waiting is not None:
            stage = self.waiting.parentWidget().layout().itemAt(1).widget()
            if self.wait_stage is None:
                stage.hide()
                return
            source, fields = self.wait_stage
            stage.setText(tr(source, **{name: tr(value) for name, value in fields.items()}))
            stage.show()

    def park_wait_lattice(self):
        self.wait_lattice.hide()
        self.wait_lattice.setParent(self.scroll.widget())

    def end_wait(self):
        if self.waiting is not None:
            self.park_wait_lattice()
            slot = self.waiting.parentWidget()
            self.waiting = self.wait_stage = None
            self.remove_message(slot)

    def append_message(self, text, user=False, *, completes_request=False, muted=False, copyable=True,
                       retryable=False, before=None):
        wrapper = QWidget()
        wrapper.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        wrapper.message_text = text
        block = QVBoxLayout(wrapper)
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(2)
        message = MessageText(text, user, muted=muted)
        wrapper.message_view = message
        if user:
            bubble = UserBubble(message)
            wrapper.bubble_frame = bubble
            message.selectionChanged.connect(lambda: self.track_user_selection(message))
            block.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignRight)
        else:
            wrapper.bubble_frame = None
            block.addWidget(message)
        row = QHBoxLayout()
        row.setSpacing(2)
        if user:
            row.addStretch()
        stamp = QLabel(QTime.currentTime().toString("H:mm"))
        stamp.setObjectName("assistantMuted")
        wrapper.stamp_label = stamp
        row.addWidget(stamp)
        copy = MessageAction("复制消息")
        copy.clicked.connect(lambda: copy.copy_text(wrapper.message_text))
        copy.setVisible(copyable)
        wrapper.copy_button = copy
        row.addWidget(copy)
        if user:
            edit = MessageAction("编辑消息")
            edit.setEnabled(self.editing_enabled)
            edit.clicked.connect(lambda: self.edit_requested.emit(wrapper, text))
            row.addWidget(edit)
            retry_button = retry_error = None
        else:
            if retryable:
                retry_button = RetryButton()
                retry_button.setEnabled(self.editing_enabled)
                retry_button.clicked.connect(lambda: self.retry_requested.emit(wrapper))
                retry_button.success_finished.connect(
                    lambda w=wrapper: self.hide_retry(w) if isValid(w) else None
                )
                row.addWidget(retry_button, 0, Qt.AlignmentFlag.AlignVCenter)
                retry_error = message_label(tr("重试失败，请稍后再试"), "assistantRetryError")
                retry_error.hide()
            else:
                retry_button = retry_error = None
            row.addStretch()
        footer = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        footer.setLayout(row)
        wrapper.footer_widget = footer
        block.addWidget(footer)
        if retry_error is not None:
            block.addWidget(retry_error)
        wrapper.retry_button = retry_button
        wrapper.retry_error = retry_error
        self.setCurrentIndex(1)
        animate = self.begin_arrival()
        if completes_request and self.waiting is not None:
            self.park_wait_lattice()
            indicator, self.waiting = self.waiting, None
            self.wait_stage = None
            slot = indicator.parentWidget().layout()
            if slot.count() > 1:
                stage = slot.takeAt(1).widget()
                stage.hide()
                stage.deleteLater()
            slot.removeWidget(indicator)
            slot.addWidget(wrapper)
            slot.parentWidget().reply_wrapper = wrapper
            if animate:
                indicator.fade_out()
            else:
                indicator.hide()
                indicator.deleteLater()
        else:
            anchor = self.feed_index(before) if before is not None else -1
            if anchor >= 0:
                self.feed.insertWidget(anchor, wrapper)
            else:
                self.feed.addWidget(wrapper)
        if user:
            bubble.fit_width(self.scroll.viewport().width())
        if animate:
            if user:
                MessageEntrance(bubble, 360, bubble=True, rise=18)
                MessageEntrance(footer, 200, delay=140)
            else:
                MessageEntrance(wrapper, 220, rise=9)
        self.content_changed.emit()
        return wrapper

    def track_user_selection(self, message):
        previous = self.selected_user_message
        if message.textCursor().hasSelection():
            self.selected_user_message = message
            if previous is not None and previous is not message and isValid(previous):
                previous.clear_text_selection()
        elif previous is message:
            self.selected_user_message = None

    def clear_user_selection_outside(self, widget):
        message = self.selected_user_message
        if message is not None and isValid(message) and widget is not message and not message.isAncestorOf(widget):
            message.clear_text_selection()

    @staticmethod
    def hide_retry(wrapper):
        if wrapper.retry_button is not None:
            wrapper.retry_button.reset_state()
            wrapper.retry_button.hide()
        if wrapper.retry_error is not None:
            wrapper.retry_error.hide()

    def replace_reply(self, wrapper, text, *, muted=False, copyable=True, retry_state="success"):
        self.content_changed.emit()
        wrapper.message_text = text
        wrapper.message_view.set_status_style(muted)
        wrapper.message_view.setPlainText(text)
        wrapper.stamp_label.setText(QTime.currentTime().toString("H:mm"))
        wrapper.copy_button.setVisible(copyable)
        if wrapper.retry_button is not None:
            if retry_state == "failed":
                wrapper.retry_error.setText(tr("重试失败，请稍后再试"))
                wrapper.retry_error.show()
                wrapper.retry_button.set_failed()
            elif retry_state == "canceled":
                wrapper.retry_error.hide()
                wrapper.retry_button.reset_state()
            else:
                wrapper.retry_error.hide()
                wrapper.retry_button.set_success()

    def feed_index(self, widget):
        index = self.feed.indexOf(widget)
        if index >= 0:
            return index
        parent = widget.parentWidget()
        return self.feed.indexOf(parent) if parent is not None else -1

    def remove_message(self, widget):
        index = self.feed_index(widget)
        if index < 0:
            return
        item = self.feed.takeAt(index).widget()
        item.hide()
        item.deleteLater()

    def remove_from(self, widget, *, keep):
        index = self.feed_index(widget)
        end = self.feed_index(keep)
        if index < 0 or end < index:
            return
        for _ in range(index, end):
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
        self.content_changed.emit()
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
        if (watched is self.scroll.viewport() and event.type() == QEvent.Type.Resize
                and event.oldSize().width() != event.size().width()):
            for bubble in self.scroll.widget().findChildren(UserBubble):
                bubble.fit_width(event.size().width())
        return super().eventFilter(watched, event)

    def clear(self):
        self.finish_entrances()
        self.end_wait()
        self.waiting = self.wait_stage = None
        self.selected_user_message = None
        while self.feed.count():
            widget = self.feed.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.follow = True
        self.setCurrentIndex(0)
        self.shuffle_examples()
