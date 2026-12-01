import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import editor.window as window
from cutout.matte import CutoutStage
from editor.assistant_background import BackgroundEdit
from editor.assistant_client import LOCAL_FIELDS, endpoint, parse_plan
from editor.assistant_conversation import MessageAction
from editor.assistant_identity import KEY, Identity
from editor.pipeline import EditSettings
from fileio.images import save_image
from tone.local import LocalMask


@pytest.mark.parametrize(("source", "expected"), [
    ("https://example.test/v1/", "https://example.test/v1/chat/completions"),
    ("https://example.test/openai/deployments/a/chat/completions?api-version=1&x=a%2Bb",
     "https://example.test/openai/deployments/a/chat/completions?api-version=1&x=a%2Bb"),
    ("https://example.test/x%2Fy", "https://example.test/x%2Fy/chat/completions"),
    ("http://localhost:11434", "http://localhost:11434/chat/completions"),
    ("http://127.0.0.2:1234/v1", "http://127.0.0.2:1234/v1/chat/completions"),
    ("http://[::1]/v1", "http://[::1]/v1/chat/completions"),
    ("http://192.168.0.12/v1?test=1", "http://192.168.0.12/v1/chat/completions?test=1"),
    ("http://[fd00::6]/v1", "http://[fd00::6]/v1/chat/completions"),
])
def test_endpoint_normalization(source, expected):
    assert endpoint(source) == expected


@pytest.mark.parametrize("source", [
    "example.test", "https://", "https://user:key@example.test", "https://@example.test",
    "https://example.test/#fragment", "http://example.test", "http://172.32.1.2", "file:///tmp/model",
])
def test_endpoint_rejects_invalid_or_public_http(source):
    with pytest.raises(ValueError):
        endpoint(source)


def plan(action="apply", changes=None, message="调整说明"):
    return json.dumps({"action": action, "message": message, "changes": changes or {}}, ensure_ascii=False)


@pytest.mark.parametrize("wrapper", [
    "{}",
    "```json\n{}\n```",
    "<THINK>{\"action\":\"chat\"}</think>说明\n```json\n{}\n```\n结束",
])
def test_parse_plan_recovers_wrapped_json_and_normalizes_numbers(wrapper):
    content = wrapper.replace("{}", plan(changes={"tint": -3.7, "vibrance": 20.0, "dehaze": 4.2}), 1)
    assert parse_plan(content) == ("apply", "调整说明", {"tint": -4, "vibrance": 20, "dehaze": 4})


def test_parse_plan_empty_changes_and_background_rules():
    assert parse_plan(plan("apply")) == ("chat", "调整说明", {})
    for color in ("original", "transparent", "#12ABCD"):
        assert parse_plan(plan("background", {"color": color.lower()})) == (
            "background", "调整说明", {"color": color})
    with pytest.raises(ValueError):
        parse_plan(plan("background", {"color": "original"}, message=" "))
    with pytest.raises(ValueError):
        parse_plan(plan("background", {"color": "transparent"}), LOCAL_FIELDS)
    assert parse_plan(plan(changes={"saturation": 8}), LOCAL_FIELDS)[2] == {"saturation": 8}
    with pytest.raises(ValueError):
        parse_plan(plan(changes={"vibrance": 8}), LOCAL_FIELDS)


@pytest.mark.parametrize("changes", [
    {"exposure": 101}, {"tint": -100.1}, {"dehaze": -1}, {"beauty": True},
    {"vibrance": float("nan")}, {"rotation": 20}, {"sharpness": 3},
])
def test_parse_rejects_out_of_range_or_unsupported_changes(changes):
    with pytest.raises(ValueError):
        parse_plan(plan(changes=changes))


def test_identity_round_trip_and_bad_settings(tmp_path):
    preferences = QSettings(str(tmp_path / "identity.ini"), QSettings.Format.IniFormat)
    saved = Identity("云朵", "cloud")
    saved.save(preferences)
    assert Identity.load(preferences) == saved
    for value in ("not JSON", "[]", '{"name":4}', '{"avatar":"other"}'):
        preferences.setValue(KEY, value)
        assert Identity.load(preferences) == Identity()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication(["pytest", "-platform", "offscreen"])


@pytest.fixture
def editor(app, tmp_path, monkeypatch):
    preferences = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(window, "QSettings", lambda *args: preferences)
    editor = window.EditorWindow()
    editor.confirm_leave_draft = lambda: True
    image_path = tmp_path / "image.png"
    save_image(np.full((24, 32, 3), 125, dtype=np.uint8), str(image_path))
    editor.load_path(str(image_path))
    panel = editor.assistant
    panel.address, panel.model, panel.key_loaded = "https://example.test/v1/chat/completions", "test", True
    yield editor
    editor.close()
    app.processEvents()


@pytest.fixture
def request_plan(editor, monkeypatch):
    panel = editor.assistant

    def start(address, model, secret, messages, callback):
        return SimpleNamespace(messages=messages, finish=callback, abort=lambda: None)

    def submit(prompt):
        panel.input.setPlainText(prompt)
        panel.submit()
        assert panel.request is not None
        return panel.request

    monkeypatch.setattr(panel.client, "request", start)
    return submit


def test_suggestion_tracks_manual_values_and_undo_survives_new_branch(editor, request_plan):
    panel = editor.assistant
    request_plan("参数").finish(plan("suggest", {"brightness": 24, "dehaze": 15}), "")
    card = panel.proposal
    editor.tone.controls["brightness"].slider.setValue(8)
    editor.dehaze.slider.setValue(4)
    assert card.old_values["brightness"].text() == "+8"
    assert card.old_values["dehaze"].text() == "4"
    card.button.click()
    assert editor.current_edits.dehaze == 15
    card.button.click()
    assert card.state == "undone" and card.button.isEnabled()
    card.button.click()
    assert card.state == "applied"
    editor.undo()
    editor.tone.controls["brightness"].slider.setValue(12)
    assert not editor.redo_history and card.state == "undone" and not card.button.isEnabled()


def test_scope_keeps_explicit_whole_image_through_mask_changes(editor):
    panel = editor.assistant
    base = EditSettings(local_masks=(LocalMask(),))
    editor.apply_settings(base)
    assert panel.scope.currentIndex() == 1
    panel.scope.setCurrentIndex(0)
    panel.scope.activated.emit(0)
    editor.apply_settings(replace(base, local_masks=(*base.local_masks, LocalMask(center=(.3, .3)))))
    editor.local_tone.layer_list.setCurrentRow(1)
    editor.undo()
    editor.redo()
    assert panel.scope.currentIndex() == 0


def test_removing_last_mask_does_not_send_a_whole_image_edit(editor):
    panel = editor.assistant
    editor.apply_settings(EditSettings(local_masks=(LocalMask(),)))
    assert panel.scope.currentIndex() == 1
    editor.apply_settings(EditSettings())
    assert panel.scope.currentIndex() == 1 and not panel.scope_row.isHidden()
    panel.input.setPlainText("提亮选区")
    panel.submit()
    assert panel.request is None and panel.input.toPlainText() == "提亮选区"
    panel.scope.setCurrentIndex(0)
    assert panel.scope_row.isHidden()


def test_editing_a_message_replaces_history_only_after_success(editor, request_plan):
    panel = editor.assistant
    request_plan("原问题").finish(plan("chat"), "")
    request_plan("后续问题").finish(plan("apply", {"exposure": 12}), "")
    original = list(panel.messages)
    original_card = panel.undo_card
    edit = next(action for action in panel.conversation.findChildren(MessageAction) if action.caption == "编辑消息")
    edit.click()
    failed = request_plan("修改问题")
    assert len(failed.messages) == 2 and panel.messages == original and not edit.isEnabled()
    failed.finish(None, "连接失败")
    assert panel.messages == original and panel.undo_card is original_card and edit.isEnabled()
    assert panel.input.toPlainText() == "修改问题"
    canceled = request_plan("修改问题")
    panel.send.click()
    canceled.finish(plan(changes={"exposure": 30}), "")
    assert panel.messages == original and editor.current_edits.tone.exposure == 12
    request_plan("修改问题").finish(plan("chat"), "")
    assert [turn["content"] for turn in panel.messages if turn["role"] == "user"] == ["修改问题"]
    assert panel.undo_card is None and panel.editing_message is None
    assert editor.current_edits.tone.exposure == 12


def test_background_rebuilds_missing_split_preview_and_skips_no_op(editor, monkeypatch):
    panel = editor.assistant
    editor.source_has_alpha = True
    tasks, results, committed = [], [], []
    monkeypatch.setattr(editor.pool, "start", tasks.append)
    monkeypatch.setattr(editor, "apply_prepared_preview", lambda *args: committed.append(args))

    def start(color):
        job = BackgroundEdit(panel, color, editor.current_edits, panel.scope_revision,
                             lambda job, error: results.append((job, error)))
        panel.background_job = job
        job.start()
        return job

    same = start("transparent")
    assert results == [(same, "")] and not tasks and not committed
    job = start("#FFFFFF")
    assert not tasks[0].split_comparison
    editor.split_compare.setChecked(True)
    tasks[0].signals.finished.emit(0, (None, None, None, None), 0, "")
    assert len(tasks) == 2 and tasks[1].split_comparison and not committed
    output = (None, None, object(), None)
    tasks[1].signals.finished.emit(0, output, 0, "")
    assert committed == [(job.target, tasks[1], output, 0)]
    assert results[-1] == (job, "")


def test_reset_detaches_cutout_result_and_restores_controls(editor, monkeypatch):
    panel = editor.assistant
    monkeypatch.setattr(editor.pool, "start", lambda task: None)
    job = BackgroundEdit(panel, "#FFFFFF", editor.current_edits, panel.scope_revision,
                         lambda *_: pytest.fail("canceled edit completed"))
    panel.background_job = job
    job.start()
    cutout = editor.cutout_task
    assert cutout is not None and editor.cutout_result_handler == job.prepare_preview
    panel.reset_session()
    editor.update_cutout_stage(CutoutStage.INFERENCE)
    assert cutout.cancelled.is_set() and editor.cutout.stage is CutoutStage.FINISHING
    assert editor.cutout_result_handler is None and panel.background_job is None
    cutout.signals.finished.emit("late result", "")
    assert editor.cutout_task is None and editor.cutout.stage is None
    assert editor.current_edits.cutout == EditSettings().cutout
