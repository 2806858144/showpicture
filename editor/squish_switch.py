from pathlib import Path

from PySide6.QtCore import QObject, Property, QEvent, QSize, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from .i18n import describe
from .theme import DARK
from .theme_transition import motion_enabled


SWITCH_PAGE = Path(__file__).resolve().parents[1] / "assets" / "squish-switch" / "index.html"
SWITCH_HEIGHT = 30
SWITCH_WIDTH = 54


class SwitchPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        return is_main_frame and url == QUrl.fromLocalFile(str(SWITCH_PAGE))


class SwitchView(QWebEngineView):
    def __init__(self, parent=None, *, colors=None):
        super().__init__(parent)
        self.colors = DARK if colors is None else colors
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)

    def load_switches(self, bridge):
        self.bridge = bridge
        # Initialize the render widget before Qt shows its top-level native window.
        page = SwitchPage(self)
        page.setBackgroundColor(QColor(Qt.GlobalColor.transparent))
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(page)
        self.channel.setPropertyUpdateInterval(0)
        self.channel.registerObject("switchState", bridge)
        page.setWebChannel(self.channel)
        self.setPage(page)
        self.setUrl(QUrl.fromLocalFile(str(SWITCH_PAGE)))

    def appearance(self):
        colors = self.colors
        return {
            "reduceMotion": not motion_enabled(self),
            "textColor": colors["text"],
            "trackColor": colors["track"],
            "accentColor": colors["accent"],
            "accentTextColor": colors["accent_text"],
            "focusColor": colors["accent_label"],
        }

    def set_colors(self, colors):
        self.colors = colors
        self.bridge.stateChanged.emit()

    def showEvent(self, event):
        self.bridge.stateChanged.emit()
        super().showEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and hasattr(self, "bridge"):
            self.bridge.stateChanged.emit()


class SwitchState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        switch = self.parent()
        return {
            **switch.appearance(),
            "label": switch.label,
            "checked": switch.isChecked(),
            "enabled": switch.isEnabled(),
            "wrapLabel": switch.wrap_label,
        }

    @Slot(bool)
    def requestChecked(self, checked):
        switch = self.parent()
        if switch.isEnabled():
            switch.setChecked(checked)


class SquishSwitch(SwitchView):
    """Host the React control while keeping the editor's boolean state in Qt."""

    toggled = Signal(bool)

    def __init__(self, label, *, colors=None, wrap_label=False):
        super().__init__(colors=colors)
        self._label = ""
        self._checked = False
        self.wrap_label = wrap_label
        self.setFixedHeight(44 if wrap_label else SWITCH_HEIGHT)
        self.load_switches(SwitchState(self))
        describe(self, "label", label)

    @Property(str)
    def label(self):
        return self._label

    @label.setter
    def label(self, text):
        self._label = text
        self.setAccessibleName(text)
        self.updateGeometry()
        self.bridge.stateChanged.emit()

    def sizeHint(self):
        return QSize(SWITCH_WIDTH + 9 + self.fontMetrics().horizontalAdvance(self.label), self.height())

    def minimumSizeHint(self):
        return QSize(SWITCH_WIDTH, self.height())

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        if self._checked != checked:
            self._checked = checked
            self.bridge.stateChanged.emit()
            self.toggled.emit(checked)
