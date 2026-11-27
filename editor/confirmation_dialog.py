from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QGraphicsEffect, QLabel, QVBoxLayout

from .liquid_glass import ALERT_GLASS, GlassPane, glass_enabled
from .theme_transition import ease_out_curve, motion_enabled, spring_position


class ConfirmationEffect(QGraphicsEffect):
    def __init__(self, dialog, card):
        super().__init__(card)
        self.dialog = dialog

    def boundingRectFor(self, rect):
        return rect.adjusted(-rect.width() / 10, -rect.height() / 10, rect.width() / 10, rect.height() / 10)

    def draw(self, painter):
        opacity, scale = self.dialog.opacity, self.dialog.scale
        if opacity == 0:
            return
        if opacity == scale == 1:
            self.drawSource(painter)
            return
        frame = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, QPoint(), self.PixmapPadMode.NoPad)
        size = frame.deviceIndependentSize()
        bounds = QRectF(size.width() * (1 - scale) / 2, size.height() * (1 - scale) / 2,
                        size.width() * scale, size.height() * scale)
        painter.save()
        painter.setOpacity(opacity)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(bounds, frame, QRectF(frame.rect()))
        painter.restore()


class ConfirmationCard(QFrame):
    def __init__(self, dialog, backdrop):
        super().__init__(dialog)
        self.setObjectName("confirmationCard")
        self.setProperty("liquidGlass", glass_enabled(backdrop))
        self.glass = GlassPane(self, lambda: backdrop, ALERT_GLASS, bounds=self.visual_bounds)

    def visual_bounds(self):
        rect = QRectF(self.rect())
        scale = self.parentWidget().scale
        x, y = rect.width() * (scale - 1) / 2, rect.height() * (scale - 1) / 2
        return rect.adjusted(-x, -y, x, y)

    def paintEvent(self, event):
        if not self.property("liquidGlass"):
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painted = self.glass.paint(painter, self.rect())
        painter.end()
        if not painted:
            super().paintEvent(event)


class ConfirmationDialog(QDialog):
    OPEN_DURATION = 400
    CLOSE_DURATION = 200

    def __init__(self, parent, title, message, labels, *, default, content=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.opacity = 0.0
        self.scale = 1.2
        self.pending_result = None
        self.card = ConfirmationCard(self, parent)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setObjectName("settingsTitle")
        layout.addWidget(heading)
        if message:
            body = QLabel(message)
            body.setTextFormat(Qt.TextFormat.PlainText)
            body.setWordWrap(True)
            layout.addWidget(body)
        if content is not None:
            layout.addWidget(content)
        buttons = QDialogButtonBox()
        for choice, text in labels.items():
            buttons.addButton(choice).setText(text)
        buttons.clicked.connect(lambda button: self.done(buttons.standardButton(button).value))
        self.buttons = buttons
        self.default_button = buttons.button(default)
        self.default_button.setDefault(True)
        layout.addWidget(buttons)
        self.effect = ConfirmationEffect(self, self.card)
        self.card.setGraphicsEffect(self.effect)
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self.animation.valueChanged.connect(self.render_motion)
        self.animation.finished.connect(self.finish_motion)
        self.sync_geometry()

    def sync_geometry(self):
        parent = self.parentWidget()
        self.setGeometry(QRect(parent.mapToGlobal(QPoint()), parent.size()))
        self.card.setFixedWidth(min(390, max(1, self.width() - 72)))
        self.card.adjustSize()
        self.card.move(self.rect().center() - self.card.rect().center())

    def showEvent(self, event):
        super().showEvent(event)
        self.parentWidget().installEventFilter(self)
        self.sync_geometry()
        self.default_button.setFocus(Qt.FocusReason.PopupFocusReason)
        self.play(self.OPEN_DURATION)

    def play(self, duration):
        self.animation.stop()
        self.animation.setDuration(duration)
        self.render_motion(0)
        if motion_enabled(self):
            self.animation.start()
        else:
            self.render_motion(1)
            self.finish_motion()

    def render_motion(self, time):
        if self.pending_result is None:
            amount = spring_position(time * self.OPEN_DURATION, self.OPEN_DURATION, stiffness=576, damping=1)
            self.opacity = amount
            self.scale = 1.2 - 0.2 * amount
            self.card.glass.invalidate()
        else:
            self.opacity = self.close_opacity * (1 - self.close_curve.valueForProgress(time))
        self.effect.update()
        self.update()

    def finish_motion(self):
        if self.pending_result is not None:
            super().done(self.pending_result)

    def done(self, result):
        if self.pending_result is not None:
            return
        self.pending_result = result
        self.close_opacity = self.opacity
        self.close_curve = ease_out_curve()
        self.play(self.CLOSE_DURATION)

    def reject(self):
        self.done(QDialogButtonBox.StandardButton.Cancel.value)

    def closeEvent(self, event):
        event.ignore()
        self.reject()

    def hideEvent(self, event):
        self.animation.stop()
        self.parentWidget().removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget():
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
                self.sync_geometry()
            elif event.type() == QEvent.Type.Hide:
                super().done(QDialogButtonBox.StandardButton.Cancel.value)
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        card = QRectF(self.card.geometry())
        card = card.adjusted(-card.width() * (self.scale - 1) / 2, -card.height() * (self.scale - 1) / 2,
                             card.width() * (self.scale - 1) / 2, card.height() * (self.scale - 1) / 2)
        if event.button() == Qt.MouseButton.LeftButton and not card.contains(event.position()):
            self.reject()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, round(110 * self.opacity)))
