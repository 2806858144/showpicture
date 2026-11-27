from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .confirmation_dialog import ConfirmationDialog
from .i18n import tr
from .settings_page import SettingsHeader, SettingsRow
from .shortcut_bindings import DRAG_SHORTCUTS, MODIFIER_KEYS, SHORTCUT_GROUPS, SHORTCUTS, key_caption, portable_key
from .widgets import panel_heading


def binding_caption(spec, key):
    if spec.code in DRAG_SHORTCUTS:
        return tr("{key} + 拖动", key=key)
    if spec.modifier:
        return key
    caption = key_caption(key)
    return tr("{key}（小键盘）", key=caption) if key.rsplit("+", 1)[-1] == "Enter" else caption


class ShortcutRecorder(QFrame):
    changed = Signal()

    def __init__(self, spec, key):
        super().__init__()
        self.spec = spec
        self.key = key
        self.setObjectName("shortcutRecorder")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(56)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.addWidget(self.label)
        self.update_label()

    def update_label(self):
        placeholder = "按下修饰键" if self.spec.modifier else "按下快捷键"
        label = binding_caption(self.spec, self.key) if self.key else tr(placeholder)
        self.label.setText(label)
        self.setAccessibleName(label)

    def set_key(self, key):
        self.key = key
        self.update_label()
        self.changed.emit()

    def event(self, event):
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            if event.key() not in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    key = event.key()
                    if self.spec.modifier:
                        if key in MODIFIER_KEYS:
                            self.set_key(MODIFIER_KEYS[key][0])
                    elif key not in (*MODIFIER_KEYS, Qt.Key.Key_unknown, Qt.Key.Key_AltGr):
                        self.set_key(portable_key(event))
                event.accept()
                return True
        return super().event(event)


class ShortcutEditDialog(ConfirmationDialog):
    def __init__(self, parent, bindings, code):
        self.bindings = bindings
        self.spec = SHORTCUTS[code]
        self.initial = bindings.keys[code]
        content = QWidget()
        content.setObjectName("shortcutDialogContent")
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.recorders = []
        for index in range(len(self.spec.defaults)):
            if len(self.spec.defaults) > 1:
                box.addWidget(panel_heading(tr("主快捷键" if index == 0 else "备用快捷键")))
            recorder = ShortcutRecorder(self.spec, self.initial[index] if index < len(self.initial) else "")
            self.recorders.append(recorder)
            row = QHBoxLayout()
            row.addWidget(recorder, 1)
            if len(self.spec.defaults) > 1:
                clear = QPushButton("×")
                clear.setObjectName("shortcutClear")
                clear.setAccessibleName(tr("清除这一键位"))
                clear.clicked.connect(lambda _, recorder=recorder: recorder.set_key(""))
                row.addWidget(clear)
            box.addLayout(row)
        self.status = QLabel()
        self.status.setObjectName("shortcutConflict")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        reset = QPushButton(tr("恢复默认"))
        box.addWidget(reset, alignment=Qt.AlignmentFlag.AlignLeft)
        button = QDialogButtonBox.StandardButton
        self.save_choice = button.Save
        super().__init__(parent, tr(self.spec.label), "",
                         {button.Cancel: tr("取消"), button.Save: tr("保存")}, default=button.Cancel, content=content)
        reset.clicked.connect(self.reset)
        self.save_button = self.buttons.button(button.Save)
        self.save_button.setObjectName("primary")
        self.save_button.style().unpolish(self.save_button)
        self.save_button.style().polish(self.save_button)
        for recorder in self.recorders:
            recorder.changed.connect(self.refresh)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.recorders[0].setFocus(Qt.FocusReason.PopupFocusReason)

    def keys(self):
        return tuple(recorder.key for recorder in self.recorders if recorder.key)

    def reset(self):
        keys = self.bindings.defaults[self.spec.code]
        for recorder, key in zip(self.recorders, keys):
            recorder.set_key(key)

    def refresh(self):
        keys = self.keys()
        conflict = self.bindings.conflict(self.spec.code, keys)
        if conflict is self.spec:
            message = tr("两个键位不能相同。")
        elif conflict is not None:
            message = tr("此键位已分配给「{action}」。", action=tr(conflict.label))
        else:
            message = ""
        self.status.setText(message)
        self.status.setVisible(bool(message))
        self.card.adjustSize()
        self.card.move(self.rect().center() - self.card.rect().center())
        self.save_button.setEnabled(keys != self.initial and conflict is None
                                    and self.bindings.canonical_keys(self.spec.code, keys) is not None)

    def done(self, result):
        if result == self.save_choice.value and not self.save_button.isEnabled():
            return
        super().done(result)


class ShortcutPage(QWidget):
    def __init__(self, bindings):
        super().__init__()
        self.bindings = bindings
        self.rows = {}
        self.headings = {}
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        page = QHBoxLayout(content)
        page.setContentsMargins(24, 24, 24, 24)
        column = QWidget()
        column.setMaximumWidth(620)
        page.addStretch()
        page.addWidget(column, 100)
        page.addStretch()
        stack = QVBoxLayout(column)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(8)
        self.header = SettingsHeader()
        stack.addWidget(self.header)
        for group, specs in SHORTCUT_GROUPS.items():
            stack.addSpacing(6)
            heading = panel_heading(tr(group))
            self.headings[group] = heading
            stack.addWidget(heading)
            card = QFrame()
            card.setObjectName("settingsGroup")
            box = QVBoxLayout(card)
            box.setContentsMargins(8, 4, 8, 4)
            box.setSpacing(0)
            for index, spec in enumerate(specs):
                if index:
                    divider = QFrame()
                    divider.setObjectName("settingsDivider")
                    divider.setFixedHeight(1)
                    box.addWidget(divider)
                self.add_row(box, spec)
            stack.addWidget(card)
        stack.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        bindings.changed.connect(self.refresh)
        self.refresh()

    def add_row(self, box, spec):
        line = QHBoxLayout()
        line.setSpacing(0)
        row = SettingsRow(role="shortcutRow")
        row.mark.hide()
        row.clicked.connect(lambda: self.edit(spec.code))
        line.addWidget(row, 1)
        clear = QPushButton("×")
        clear.setObjectName("shortcutClear")
        policy = clear.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        clear.setSizePolicy(policy)

        def clear_binding():
            row.setFocus()
            self.bindings.set_keys(spec.code, ())

        clear.clicked.connect(clear_binding)
        line.addWidget(clear)
        box.addLayout(line)
        self.rows[spec.code] = row, clear

    def set_appearance(self, colors):
        self.header.set_appearance("快捷键管理", colors)
        self.refresh()

    def refresh(self):
        for name, heading in self.headings.items():
            heading.setText(tr(name))
        for code, spec in SHORTCUTS.items():
            row, clear = self.rows[code]
            keys = self.bindings.keys[code]
            value = " / ".join(binding_caption(spec, key) for key in keys) if keys else tr("未设置")
            row.set_labels(tr(spec.label), value)
            clear.setAccessibleName(tr("清除「{action}」的快捷键", action=tr(spec.label)))
            clear.setToolTip(clear.accessibleName())
            clear.setVisible(bool(keys))

    def edit(self, code):
        dialog = ShortcutEditDialog(self.window(), self.bindings, code)
        if dialog.exec() == dialog.save_choice.value:
            self.bindings.set_keys(code, dialog.keys())
        else:
            row, _ = self.rows[code]
            row.setAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange, False)
            row.update()
        dialog.deleteLater()
