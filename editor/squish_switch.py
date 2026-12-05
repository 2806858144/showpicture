from PySide6.QtCore import QObject, Property, QSize, Qt, Signal, Slot

from .i18n import describe
from .react_widget import ReactWidgetView
from .theme import DARK
from .theme_transition import motion_enabled


SWITCH_HEIGHT = 30
SWITCH_WIDTH = 54


class SwitchView(ReactWidgetView):
    def __init__(self, parent=None, *, colors=None):
        super().__init__(parent)
        self.colors = DARK if colors is None else colors
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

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
        self.load_component(SwitchState(self))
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
