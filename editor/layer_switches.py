from PySide6.QtCore import QObject, QPoint, Property, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QListWidget

from .squish_switch import SWITCH_WIDTH, SwitchView


class LayerSwitchState(QObject):
    stateChanged = Signal()

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        view = self.parent()
        return {
            **view.appearance(),
            "revision": view.layers.switch_revision,
            "rows": view.layers.visible_switches(),
        }

    @Slot(int, int, bool)
    def requestRowChecked(self, revision, row, checked):
        layers = self.parent().layers
        if revision != layers.switch_revision:
            return
        item = layers.item(row)
        if item is not None and layers.isEnabled() and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


class LayerSwitchRail(SwitchView):
    def __init__(self, layers):
        super().__init__(layers.viewport())
        self.layers = layers
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.load_component(LayerSwitchState(self))


class LayerSwitchList(QListWidget):
    """Keep Qt's layer rows and keyboard behavior, with React visibility switches."""

    def __init__(self):
        super().__init__()
        self.switch_revision = 0
        self.rail = LayerSwitchRail(self)
        self.refresh_switches = QTimer(self, singleShot=True, interval=0)
        self.refresh_switches.timeout.connect(self.update_switches)
        model = self.model()
        model.rowsInserted.connect(self.layer_rows_changed)
        model.rowsRemoved.connect(self.layer_rows_changed)
        model.dataChanged.connect(self.layer_data_changed)
        self.verticalScrollBar().valueChanged.connect(self.queue_switch_update)

    def layer_rows_changed(self, *args):
        self.switch_revision += 1
        self.queue_switch_update()

    def layer_data_changed(self, first, last, roles):
        if not roles or Qt.ItemDataRole.DisplayRole.value in roles:
            self.switch_revision += 1
        self.queue_switch_update()

    def queue_switch_update(self):
        self.refresh_switches.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.queue_switch_update()

    def update_switches(self):
        self.rail.setGeometry(0, 0, SWITCH_WIDTH, self.viewport().height())
        self.rail.setVisible(self.count() > 0)
        self.rail.bridge.stateChanged.emit()

    def visible_switches(self):
        height = self.viewport().height()
        start = max(0, self.indexAt(QPoint(0, 0)).row())
        rows = []
        for row in range(start, self.count()):
            item = self.item(row)
            rect = self.visualItemRect(item)
            if rect.top() >= height:
                break
            if rect.bottom() >= 0:
                rows.append({
                    "row": row,
                    "top": rect.top(),
                    "height": rect.height(),
                    "label": item.text(),
                    "checked": item.checkState() == Qt.CheckState.Checked,
                    "enabled": self.isEnabled() and bool(item.flags() & Qt.ItemFlag.ItemIsEnabled),
                })
        return rows
