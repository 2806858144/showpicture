from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


COMPONENT_URL = QUrl.fromLocalFile(str(
    Path(__file__).resolve().parents[1] / "assets" / "squish-switch" / "index.html"
))


class LocalComponentPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        return is_main_frame and url == COMPONENT_URL


class ReactWidgetView(QWebEngineView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)

    def load_component(self, bridge, *, background=Qt.GlobalColor.transparent):
        self.bridge = bridge
        # Prepare the renderer before Qt shows its top-level native window.
        page = LocalComponentPage(self)
        page.setBackgroundColor(QColor(background))
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(page)
        self.channel.setPropertyUpdateInterval(0)
        self.channel.registerObject("componentState", bridge)
        page.setWebChannel(self.channel)
        self.setPage(page)
        self.setUrl(COMPONENT_URL)

    def showEvent(self, event):
        self.bridge.stateChanged.emit()
        super().showEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and hasattr(self, "bridge"):
            self.bridge.stateChanged.emit()
