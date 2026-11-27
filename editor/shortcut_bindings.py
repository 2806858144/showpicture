import json
from dataclasses import dataclass

from PySide6.QtCore import QKeyCombination, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut


PORTABLE = QKeySequence.SequenceFormat.PortableText
NATIVE = QKeySequence.SequenceFormat.NativeText
MODIFIER_KEYS = {
    Qt.Key.Key_Shift: ("Shift", Qt.KeyboardModifier.ShiftModifier),
    Qt.Key.Key_Control: ("Ctrl", Qt.KeyboardModifier.ControlModifier),
    Qt.Key.Key_Alt: ("Alt", Qt.KeyboardModifier.AltModifier),
    Qt.Key.Key_Meta: ("Meta", Qt.KeyboardModifier.MetaModifier),
}
MODIFIERS = dict(MODIFIER_KEYS.values())
ARROWS = (
    ("left", "向左", "Left", (-1, 0)),
    ("right", "向右", "Right", (1, 0)),
    ("up", "向上", "Up", (0, -1)),
    ("down", "向下", "Down", (0, 1)),
)
TEXT_NUDGES = {
    f"text_{direction}{suffix}": (vector, step)
    for direction, _, _, vector in ARROWS
    for suffix, step in (("", 1), ("_large", 10))
}
COLOR_NUDGES = {
    f"color_{direction}{suffix}": (vector, step)
    for direction, _, _, vector in ARROWS
    for suffix, step in (("", 0.02), ("_large", 0.10))
}


@dataclass(frozen=True)
class Shortcut:
    code: str
    label: str
    scope: str
    defaults: tuple
    modifier: bool = False

    def default_keys(self):
        if self.modifier:
            return self.defaults
        return tuple(QKeySequence(value).toString(PORTABLE) for value in self.defaults)


SHORTCUT_GROUPS = {
    "文件": (
        Shortcut("open_image", "打开图片", "window", (QKeySequence.StandardKey.Open,)),
        Shortcut("save_draft", "保存草稿", "window", (QKeySequence.StandardKey.Save,)),
        Shortcut("export_image", "导出图片", "window", ("Ctrl+Shift+S",)),
        Shortcut("enqueue", "加入导出队列", "window", ("Ctrl+Shift+E",)),
    ),
    "编辑与查看": (
        Shortcut("undo", "撤销", "window", ("Ctrl+Z",)),
        Shortcut("redo", "重做", "window", ("Ctrl+Shift+Z", "Ctrl+Y")),
        Shortcut("compare", "按住查看完整原图", "canvas", ("Space",)),
        Shortcut("cancel_value", "取消数值输入", "number", ("Esc",)),
    ),
    "构图": (Shortcut("redraw_crop", "重新拖出裁剪选区", "crop", ("Shift",), modifier=True),),
    "文字": (
        Shortcut("text_commit", "完成画布文字编辑", "inline", ("Ctrl+Return", "Ctrl+Enter")),
        Shortcut("text_cancel", "取消画布文字编辑", "inline", ("Esc",)),
        Shortcut("text_delete", "删除选中文字层", "text", ("Del", "Backspace")),
        *(Shortcut(f"text_{direction}{suffix}", f"{label}移动文字（{distance}）", "text", (modifier + key,))
          for suffix, modifier, distance in (("", "", "一步"), ("_large", "Shift+", "十步"))
          for direction, label, key, _ in ARROWS),
    ),
    "污点修复": (
        Shortcut("pan_repair", "放大后平移画布", "repair", ("Shift",), modifier=True),
        Shortcut("cancel_repair", "取消当前笔迹", "repair", ("Esc",)),
    ),
    "主题色彩": (
        Shortcut("color_dismiss", "关闭自定义主题色面板", "color", ("Esc",)),
        Shortcut("color_resize", "切换调色面板高度", "color", ("Return", "Enter")),
        *(Shortcut(f"color_{direction}{suffix}", f"{label}调整自定义主题色（{distance}）", "color", (modifier + key,))
          for suffix, modifier, distance in (("", "", "微调"), ("_large", "Shift+", "大步"))
          for direction, label, key, _ in ARROWS),
    ),
}
SHORTCUTS = {item.code: item for group in SHORTCUT_GROUPS.values() for item in group}
DRAG_SHORTCUTS = {"pan_repair", "redraw_crop"}


def portable_key(event):
    combination = event.keyCombination()
    if combination.key() == Qt.Key.Key_Enter:
        modifiers = combination.keyboardModifiers() & ~Qt.KeyboardModifier.KeypadModifier
        combination = QKeyCombination(modifiers, Qt.Key.Key_Enter)
    return QKeySequence(combination).toString(PORTABLE)


def key_caption(key):
    return QKeySequence.fromString(key, PORTABLE).toString(NATIVE) if key else ""


def scoped_together(first, second):
    scopes = {first.scope, second.scope}
    return len(scopes) == 1 or "window" in scopes or (
        "canvas" in scopes and bool(scopes & {"text", "repair"})
    )


class ShortcutBindings(QObject):
    changed = Signal()
    SETTINGS_KEY = "editorShortcuts"

    def __init__(self, preferences, parent):
        super().__init__(parent)
        self.preferences = preferences
        self.defaults = {code: spec.default_keys() for code, spec in SHORTCUTS.items()}
        self.keys = self.defaults.copy()
        try:
            saved = json.loads(preferences.value(self.SETTINGS_KEY, "{}", type=str))
        except (TypeError, ValueError):
            saved = {}
        if isinstance(saved, dict):
            for code, keys in saved.items():
                canonical = self.canonical_keys(code, keys)
                if canonical is not None:
                    self.keys[code] = canonical
        # Ignore stored collisions, including those introduced by an updated default.
        for code in self.keys:
            if self.keys[code] != self.defaults[code] and self.conflict(code, self.keys[code]):
                self.keys[code] = self.defaults[code]
        self.actions = {}

    def canonical_keys(self, code, keys):
        spec = SHORTCUTS.get(code)
        if spec is None or not isinstance(keys, (list, tuple)) or len(keys) > len(spec.defaults):
            return None
        if any(not isinstance(key, str) for key in keys):
            return None
        if spec.modifier:
            return tuple(keys) if all(key in MODIFIERS for key in keys) else None
        sequences = [QKeySequence.fromString(key, PORTABLE) for key in keys]
        if any(sequence.count() != 1 or sequence[0].key() in (Qt.Key.Key_unknown, 0) for sequence in sequences):
            return None
        return tuple(sequence.toString(PORTABLE) for sequence in sequences)

    def conflict(self, code, keys):
        spec = SHORTCUTS[code]
        wanted = set(keys)
        if not wanted:
            return None
        if len(keys) != len(wanted):
            return spec
        for other, assigned in self.keys.items():
            other_spec = SHORTCUTS[other]
            if (other != code and spec.modifier == other_spec.modifier and scoped_together(spec, other_spec)
                    and wanted.intersection(assigned)):
                return other_spec
        return None

    def set_keys(self, code, keys):
        keys = self.canonical_keys(code, keys)
        if keys is None or self.conflict(code, keys):
            return False
        if keys != self.keys[code]:
            self.keys[code] = keys
            if code in self.actions:
                self.actions[code].setKeys([QKeySequence.fromString(key, PORTABLE) for key in keys])
            overrides = {code: keys for code, keys in self.keys.items() if keys != self.defaults[code]}
            self.preferences.setValue(self.SETTINGS_KEY, json.dumps(overrides))
            self.preferences.sync()
            self.changed.emit()
        return True

    def bind_action(self, code, action):
        # Keep dispatch separate from QAction so native menus omit the accelerator column.
        shortcut = QShortcut(self.parent())
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.setKeys([QKeySequence.fromString(key, PORTABLE) for key in self.keys[code]])
        shortcut.setEnabled(action.isEnabled())
        action.changed.connect(lambda: shortcut.setEnabled(action.isEnabled()))
        shortcut.activated.connect(action.trigger)
        self.actions[code] = shortcut

    def matches(self, code, event):
        return portable_key(event) in self.keys[code]

    def releases(self, codes, event):
        return any(QKeySequence.fromString(key, PORTABLE)[0].key() == event.key()
                   for code in codes for key in self.keys[code])


def widget_keys(widget, code):
    while widget is not None:
        bindings = getattr(widget, "keymap", None)
        if bindings is not None:
            return bindings.keys[code]
        widget = widget.parentWidget()
    return SHORTCUTS[code].default_keys()


def shortcut_matches(widget, code, event):
    return portable_key(event) in widget_keys(widget, code)


def shortcut_modifier(widget, code, modifiers):
    return any(modifiers & MODIFIERS[key] for key in widget_keys(widget, code))
