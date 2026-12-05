from PySide6.QtCore import QEvent, QObject, Property, Qt, Signal, Slot
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout

from .assistant_client import effort_levels
from .i18n import tr
from .liquid_glass import GlassPane, MENU_GLASS, glass_controller
from .react_widget import ReactWidgetView
from .theme import DARK, mix
from .theme_transition import motion_enabled
from .widgets import DropdownButton


EFFORT_LABELS = {
    "": "默认", "low": "低", "medium": "中", "high": "高", "xhigh": "极高", "max": "最大",
}

HIGHLIGHT_EFFORTS = {"xhigh", "max"}


class EffortTrigger(DropdownButton):
    show_chevron = False

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.pressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class EffortState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        popup = self.parent().parentWidget()
        panel = popup.panel
        colors = getattr(panel.editor, "colors", DARK)
        glass = glass_controller(popup)
        return {
            "kind": "effort",
            "visible": popup.isVisible(),
            "glassMode": glass.mode if glass is not None else "off",
            "levels": [{"key": key, "label": tr(EFFORT_LABELS[key]), "highlighted": key in HIGHLIGHT_EFFORTS}
                       for key in effort_levels(panel.address) if key],
            "value": panel.reasoning_effort(),
            "title": tr("思考程度"),
            "faster": tr("更快"),
            "smarter": tr("更深入"),
            "defaultLabel": tr("默认"),
            "defaultHint": tr("沿用服务端默认思考程度"),
            "hint": panel.effort_picker.toolTip(),
            "text": colors["text"],
            "muted": colors["muted"],
            "track": colors["track"],
            "fill": mix(colors["track"], colors["text"], 0.25),
            "accent": colors["accent"],
            "accentFill": mix(colors["track"], colors["accent"], 0.44),
            "reduceMotion": not motion_enabled(popup),
        }

    @Slot(str)
    def requestEffort(self, value):
        popup = self.parent().parentWidget()
        if (popup.isVisible() and value in effort_levels(popup.panel.address)
                and value != popup.panel.reasoning_effort()):
            popup.panel.set_reasoning_effort(value)

    @Slot()
    def requestClose(self):
        popup = self.parent().parentWidget()
        popup.hide()
        popup.panel.input.setFocus(Qt.FocusReason.OtherFocusReason)


class EffortPopup(QFrame):
    CORNER_RADIUS = 14

    def __init__(self, panel):
        # Keep the WebEngine texture on the editor's existing render surface.
        super().__init__(panel)
        self.panel = panel
        self.glass = GlassPane(self, lambda: panel.conversation_area, MENU_GLASS, radius=lambda: self.CORNER_RADIUS)
        self.setFixedHeight(105)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = ReactWidgetView(self)
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.load_component(EffortState(self.view))
        layout.addWidget(self.view)
        self.hide()

    def sync(self):
        self.update()
        self.view.bridge.stateChanged.emit()

    def paintEvent(self, event):
        painter = QPainter(self)
        if not self.glass.paint(painter):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.panel.editor.colors["control"]))
            painter.drawRoundedRect(self.rect(), self.CORNER_RADIUS, self.CORNER_RADIUS)

    def toggle(self):
        if self.isVisible():
            self.hide()
            return
        self.position_above_composer()
        self.sync()
        self.raise_()
        self.show()
        QApplication.instance().installEventFilter(self)
        self.panel.effort_picker.setDown(False)
        self.view.setFocus(Qt.FocusReason.PopupFocusReason)

    def position_above_composer(self):
        composer = self.panel.composer
        self.setFixedWidth(min(300, composer.width()))
        self.move(composer.x(), max(0, composer.y() - self.height() - 8))

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        self.view.bridge.stateChanged.emit()
        self.panel.effort_picker.refresh_dropdown_hover()

    def eventFilter(self, watched, event):
        if self.isVisible():
            event_type = event.type()
            if event_type == QEvent.Type.MouseButtonPress:
                point = event.globalPosition().toPoint()
                if not self.rect().contains(self.mapFromGlobal(point)):
                    trigger = self.panel.effort_picker
                    self.hide()
                    return trigger.rect().contains(trigger.mapFromGlobal(point))
            elif watched is self.panel.composer and event_type in (QEvent.Type.Move, QEvent.Type.Resize):
                self.position_above_composer()
            elif watched is self.window() and event_type == QEvent.Type.WindowDeactivate:
                self.hide()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.panel.input.setFocus(Qt.FocusReason.OtherFocusReason)
            event.accept()
            return
        super().keyPressEvent(event)
