from math import exp, hypot, sin, tau

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QStyle, QStyleOptionButton, QStylePainter
from shiboken6 import isValid

from .assistant_identity import avatar_icon, paint_avatar_face
from .theme_transition import motion_enabled
from .widgets import KeyboardFocusButton


class AvatarButton(KeyboardFocusButton):
    def __init__(self):
        super().__init__()
        self.setObjectName("assistantIdentity")
        self.setIconSize(QSize(49, 40))
        self.identity = None
        self.gaze = QPointF()
        self.target = QPointF()
        self.activity = "idle"
        self.light = 0.0
        self.phase = 0.0
        self.animated = False
        self.elapsed = QElapsedTimer()
        self.reaction = QElapsedTimer()
        self.frames = QTimer(self, interval=16, timerType=Qt.TimerType.PreciseTimer)
        self.frames.timeout.connect(self.advance)

    def set_identity(self, identity):
        self.identity = identity
        self.setIcon(avatar_icon(identity.avatar, identity.photo))
        self.update()

    def set_activity(self, activity):
        self.activity = activity
        self.reaction.start()
        if activity == "idle":
            self.light = 0.0
        if not self.isVisible() or not self.animated:
            self.light = float(activity == "thinking")
            self.update()
        else:
            self.wake()

    def wake(self):
        if not self.frames.isActive():
            self.elapsed.start()
            self.frames.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.animated = motion_enabled(self)
        handle = self.window().windowHandle()
        if self.animated and handle is not None:
            handle.installEventFilter(self)
            cursor = QCursor.pos()
            if self.window().rect().contains(self.window().mapFromGlobal(cursor)):
                self.follow_pointer(QPointF(cursor))
            self.wake()

    def hideEvent(self, event):
        handle = self.window().windowHandle()
        if handle is not None and isValid(handle):
            handle.removeEventFilter(self)
        self.frames.stop()
        self.target = self.gaze = QPointF()
        self.phase = 0.0
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.MouseMove:
            self.follow_pointer(event.globalPosition())
        elif kind in (QEvent.Type.Leave, QEvent.Type.WindowDeactivate):
            self.target = QPointF()
            self.wake()
        return super().eventFilter(watched, event)

    def follow_pointer(self, position):
        delta = self.mapFromGlobal(position) - QPointF(23, self.height() / 2)
        # Close passes move the eyes across the face; distant movement stays bounded.
        target = delta / hypot(delta.x(), delta.y(), 38)
        if (target - self.target).manhattanLength() > .008:
            self.target = target
            self.wake()

    def advance(self):
        dt = min(self.elapsed.restart(), 80)
        if self.activity == "reply" and self.reaction.elapsed() > 750:
            self.activity = "idle"
        level = float(self.activity != "idle")
        self.gaze += (self.target - self.gaze) * (1 - exp(-dt / 60))
        self.light += (level - self.light) * (1 - exp(-dt / 65))
        self.phase = (self.phase + dt / 1150) % 1.0
        if self.activity == "idle" and self.light < .01 and (self.target - self.gaze).manhattanLength() < .01:
            self.gaze = QPointF(self.target)
            self.light = 0.0
            self.frames.stop()
        self.update()

    def paintEvent(self, event):
        if self.identity is None:
            return super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        text_area = self.rect().adjusted(53, 0, -3, 0)
        text = self.fontMetrics().elidedText(self.text().replace("&&", "&"), Qt.TextElideMode.ElideRight,
                                             max(0, text_area.width()))
        option.text, option.icon = "", QIcon()
        p = QStylePainter(self)
        p.drawControl(QStyle.ControlElement.CE_PushButton, option)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pulse = sin(tau * self.phase) * self.light if self.animated else 0
        p.save()
        p.translate(23 + self.gaze.x(), self.height()/2 + self.gaze.y() - pulse)
        p.rotate(4 * self.gaze.x() + 2 * pulse)
        p.scale(.9, .9)
        p.translate(-20, -20)
        avatar = self.identity.avatar
        avatar_icon(avatar, self.identity.photo, with_face=False).paint(p, QRect(0, 0, 40, 40))
        if avatar != "photo":
            glance = self.light if self.animated else 0
            p.translate(3.2 * self.gaze.x() + glance, 2.5 * self.gaze.y() - glance)
            paint_avatar_face(p, avatar)
        p.restore()
        if self.light > .01:
            p.save()
            p.translate(42, self.height()/2 - 12 - pulse)
            p.setOpacity(self.light)
            glow = QRadialGradient(0, 0, 8)
            glow.setColorAt(0, QColor(255, 198, 80, 180))
            glow.setColorAt(1, QColor(255, 183, 60, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(), 8, 8)
            p.setBrush(QColor("#ffdc82"))
            p.drawEllipse(QRectF(-3.1, -4, 6.2, 6.8))
            p.setPen(QPen(QColor("#ffecc2"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(-1.3, 3.4), QPointF(1.3, 3.4))
            p.drawLine(QPointF(-.7, 5.3), QPointF(.7, 5.3))
            p.restore()
        p.setPen(option.palette.buttonText().color())
        p.drawText(text_area, Qt.AlignLeft | Qt.AlignVCenter, text)
        p.end()
