from PySide6.QtCore import QObject, Property, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame

from .react_widget import ReactWidgetView
from .theme import DARK
from .theme_transition import motion_enabled
from .widgets import KeyboardFocusToolButton


class DictationWaveState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        view = self.parent()
        return {
            "kind": "dictation-wave",
            "visible": view.isVisible(),
            "color": view.parentWidget().wave_color,
            "reduceMotion": not motion_enabled(view),
        }


class VoiceButton(KeyboardFocusToolButton):
    def __init__(self, available):
        super().__init__()
        self.setObjectName("assistantVoice")
        self.setFixedSize(28, 30)
        self.setIconSize(QSize(18, 18))
        self.wave = None
        self.wave_color = DARK["text"]
        if available:
            self.wave = ReactWidgetView(self)
            self.wave.setObjectName("assistantDictationWave")
            self.wave.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.wave.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.wave.setGeometry(self.rect())
            self.wave.load_component(DictationWaveState(self.wave))
            self.wave.hide()
        else:
            self.hide()

    def set_appearance(self, listening, colors):
        if self.property("listening") != listening:
            self.setProperty("listening", listening)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        self.setIcon(QIcon() if listening else self.microphone_icon(colors["muted"]))
        if self.wave is not None:
            self.wave_color = colors["text"]
            self.wave.setVisible(listening)
            self.wave.bridge.stateChanged.emit()

    def microphone_icon(self, color):
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(round(18 * ratio), round(18 * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawRoundedRect(QRectF(7, 2, 4, 8), 2, 2)
        painter.drawArc(QRectF(4.5, 5, 9, 8), 180 * 16, 180 * 16)
        painter.drawLine(9, 13, 9, 16)
        painter.end()
        return QIcon(pixmap)


class ComposerSparksState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        view = self.parent()
        return {
            "kind": "composer-sparks",
            "visible": view.isVisible(),
            "color": view.accent,
            "changes": view.changes,
            "reduceMotion": not motion_enabled(view),
        }


class ComposerSparksView(ReactWidgetView):
    def __init__(self, parent):
        super().__init__(parent)
        self.accent = DARK["accent"]
        self.changes = 0
        self.setObjectName("assistantComposerSparks")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.load_component(ComposerSparksState(self))
        self.hide()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.bridge.stateChanged.emit()


class ComposerFrame(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("assistantComposer")
        self.sparks = ComposerSparksView(self)
        self.sparks.lower()

    def set_effort_highlight(self, active, color):
        self.sparks.accent = color
        self.sparks.setVisible(active)
        self.sparks.bridge.stateChanged.emit()

    def notify_text_change(self, _position, removed, added):
        if (removed or added) and self.sparks.isVisible():
            self.sparks.changes += 1
            self.sparks.bridge.stateChanged.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sparks.setGeometry(self.rect().adjusted(1, 1, -1, -1))
