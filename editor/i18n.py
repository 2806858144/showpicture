import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QSignalBlocker, QTranslator
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QMenu, QPlainTextEdit, QTabBar, QWidget


LANGUAGES = {"zh_CN": "简体中文", "en": "English"}
ENGLISH = json.loads(Path(__file__).with_name("en.json").read_text(encoding="utf-8"))
_language = "zh_CN"


def set_language(code):
    global _language
    _language = code
    app = QCoreApplication.instance()
    if app is None:
        return
    translator = getattr(app, "showpicture_qt_translator", None)
    if code == "zh_CN" and translator is None:
        translator = QTranslator(app)
        directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load("qtbase_zh_CN", directory):
            app.installTranslator(translator)
            app.showpicture_qt_translator = translator
        else:
            translator.deleteLater()
    elif code == "en" and translator is not None:
        app.removeTranslator(translator)
        translator.deleteLater()
        app.showpicture_qt_translator = None


def tr(source, **fields):
    text = ENGLISH.get(source, source) if _language == "en" else source
    return text.format(**fields) if fields else text


def describe(widget, name, source, **fields):
    if not hasattr(widget, "localized_descriptions"):
        widget.localized_descriptions = []
    widget.localized_descriptions.append((name, source, fields))
    widget.setProperty(name, tr(source, **{key: tr(value) for key, value in fields.items()}))


class UiText:
    """Remember the fixed captions so the same controls can be translated in place."""

    def __init__(self, root):
        self.properties = []
        self.items = []
        for widget in (root, *root.findChildren(QWidget)):
            self.properties.extend((widget, name, source, fields)
                                   for name, source, fields in getattr(widget, "localized_descriptions", ()))
            for name in ("toolTip", "accessibleName", "accessibleDescription", "windowTitle"):
                self.capture(widget, name)
            if isinstance(widget, (QLabel, QAbstractButton)):
                self.capture(widget, "text")
            if isinstance(widget, (QLineEdit, QPlainTextEdit)):
                self.capture(widget, "placeholderText")
            if isinstance(widget, QMenu):
                self.capture(widget, "title")
            if isinstance(widget, (QComboBox, QTabBar)):
                getter, setter = ("itemText", "setItemText") if isinstance(widget, QComboBox) else ("tabText", "setTabText")
                for index in range(widget.count()):
                    source = getattr(widget, getter)(index)
                    if source in ENGLISH:
                        self.items.append((widget, setter, index, source))
        for action in root.findChildren(QAction):
            if not isinstance(action.parent(), QMenu) or action.parent().menuAction() is not action:
                self.capture(action, "text")

    def capture(self, widget, name):
        source = widget.property(name)
        if isinstance(source, str) and source in ENGLISH:
            self.properties.append((widget, name, source, {}))

    def refresh(self):
        for widget, name, source, fields in self.properties:
            widget.setProperty(name, tr(source, **{key: tr(value) for key, value in fields.items()}))
        for widget, setter, index, source in self.items:
            with QSignalBlocker(widget):
                getattr(widget, setter)(index, tr(source))
