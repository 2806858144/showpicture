import json
from dataclasses import asdict, replace

from PySide6.QtCore import QSettings

from editor.edit_history import EditHistory
from editor.pipeline import EditSettings
from editor.tone_style_store import ToneStyleStore
from tone.styles import LOOKS


def test_group_is_one_undo_and_can_be_redone():
    history = EditHistory()
    before = EditSettings()
    source = object()
    middle = replace(before, rotation=1)
    final = replace(before, rotation=2)
    history.capture(before, source)
    history.capture(middle, source)
    assert history.group_source is source and history.has_pending(final)
    assert not history.undo_stack
    history.finish(final)
    assert history.step(final) == before
    assert history.step(before, redo=True) == final
    assert history.step(final, redo=True) is None


def test_no_op_group_preserves_redo_and_new_edit_clears_it():
    history = EditHistory(limit=2)
    before = EditSettings()
    first, second, third = (replace(before, rotation=i) for i in range(1, 4))
    for previous in (before, first, second):
        history.capture(previous)
    assert list(history.undo_stack) == [first, second]
    assert history.step(third) == second
    history.begin(second, object())
    history.finish(second)
    assert list(history.redo_stack) == [third]
    history.capture(second)
    assert not history.redo_stack
    history.clear()
    assert not history.undo_stack and history.group_start is None


def test_style_store_reads_both_formats_and_removes_both_copies(tmp_path):
    preferences = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    features = next(iter(LOOKS.values()))
    preferences.setValue(ToneStyleStore.LEGACY_KEY, json.dumps({"坏记录": None, "同名": asdict(features)}))
    preferences.setValue(ToneStyleStore.CURRENT_KEY, "invalid json")
    store = ToneStyleStore(preferences)
    assert store.styles == {"同名": features}
    record = {"source": "abc", "responses": {}, "target": asdict(features), "foreground": True}
    store.save("同名", record)
    store.save("新风格", record)
    reloaded = ToneStyleStore(preferences)
    assert reloaded.styles == {"同名": record, "新风格": record}
    reloaded.remove("同名")
    assert ToneStyleStore(preferences).styles == {"新风格": record}
