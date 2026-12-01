import json
from dataclasses import replace
from math import ceil
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import editor.window as window
from cutout.matte import CutoutStage
from editor.assistant_background import BackgroundEdit
from editor.assistant_client import LOCAL_FIELDS, endpoint, parse_plan
from editor.assistant_conversation import MessageAction, RetryButton, UserBubble, user_text_menu
from editor.assistant_identity import KEY, Identity
from editor.assistant_panel import AssistantConfig
from editor.pipeline import EditSettings
from editor.theme import mix
from fileio.images import save_image, to_array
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


def test_parse_plan_skips_leading_non_plan_json_objects():
    content = ('先参考 {"exposure": 20} 和 {"action": "unknown", "message": "x", "changes": {}}，'
               '最终方案如下：\n' + plan("apply", {"exposure": 20}, "已提亮"))
    assert parse_plan(content) == ("apply", "已提亮", {"exposure": 20})


def test_stopping_first_request_keeps_message_and_allows_retry(editor, request_plan):
    panel = editor.assistant
    assert panel.conversation.currentIndex() == 0
    request_plan("你好")
    assert panel.conversation.currentIndex() == 1
    assert not panel.new_conversation.isEnabled()
    panel.send.click()
    assert panel.conversation.currentIndex() == 1
    assert panel.conversation.feed.count() == 2
    assert panel.input.toPlainText() == ""
    assert panel.messages == []
    assert panel.retry_target is not None
    wrapper = panel.retry_target["wrapper"]
    assert wrapper.message_text == "请求已取消。"
    assert wrapper.copy_button.isHidden()
    assert panel.new_conversation.isEnabled()
    panel.new_conversation.click()
    assert panel.conversation.currentIndex() == 0
    assert panel.conversation.feed.count() == 0


def test_mixed_beauty_plan_keeps_tone_changes_when_no_face_found(editor, request_plan, monkeypatch):
    panel = editor.assistant
    face_calls = []
    monkeypatch.setattr(panel, "check_faces", lambda edits, done: (face_calls.append(edits), done(0, "")))

    request_plan("提亮并磨皮").finish(plan("apply", {"exposure": 20, "beauty": 25}, "已提亮并磨皮"), "")
    assert len(face_calls) == 1
    assert editor.current_edits.tone.exposure == 20
    assert editor.current_edits.beauty == 0
    assert panel.undo_card is not None and panel.undo_card.changes == {"exposure": 20}

    request_plan("只磨皮").finish(plan("apply", {"beauty": 25}, "已磨皮"), "")
    assert len(face_calls) == 2
    assert editor.current_edits.beauty == 0

    editor.apply_settings(replace(editor.current_edits, beauty=18))
    request_plan("关闭磨皮").finish(plan("apply", {"beauty": 0}, "已关闭磨皮"), "")
    assert len(face_calls) == 2
    assert editor.current_edits.beauty == 0


def test_retry_button_in_place_failure_shake_and_success_recovery(editor, monkeypatch, app):
    panel = editor.assistant
    requests = []

    def start(address, model, secret, messages, callback):
        req = SimpleNamespace(messages=messages, finish=callback, abort=lambda: None)
        requests.append(req)
        return req

    monkeypatch.setattr(panel.client, "request", start)
    panel.input.setPlainText("帮我调亮")
    panel.submit()
    assert len(requests) == 1
    requests[-1].finish(None, "请求失败（500）")
    app.processEvents()

    assert panel.conversation.feed.count() == 2
    assert panel.messages == []
    assert panel.retry_target is not None
    wrapper = panel.retry_target["wrapper"]
    retry_btn = wrapper.retry_button
    assert retry_btn is not None and retry_btn.DIAMETER == 24
    assert retry_btn.width() >= 24 and retry_btn.height() >= 24
    assert retry_btn.parentWidget() is wrapper.footer_widget
    assert retry_btn.accessibleName() == "重试" and retry_btn.toolTip() == "重试"
    assert wrapper.retry_error.isHidden()

    retry_btn.click()
    assert len(requests) == 2
    assert panel.busy and retry_btn.state == "loading" and not retry_btn.isEnabled()
    assert panel.conversation.feed.count() == 2

    requests[-1].finish(None, "网络超时")
    app.processEvents()
    assert not panel.busy and retry_btn.isEnabled()
    assert not wrapper.retry_error.isHidden()
    assert wrapper.retry_error.text() == "重试失败，请稍后再试"
    assert panel.messages == []

    retry_btn.click()
    assert len(requests) == 3
    requests[-1].finish(plan("apply", {"exposure": 15}, "已调亮"), "")
    app.processEvents()
    assert wrapper.message_text == "已调亮"
    assert [turn["content"] for turn in panel.messages if turn["role"] == "user"] == ["帮我调亮"]
    assert editor.current_edits.tone.exposure == 15
    assert wrapper.retry_error.isHidden()
    assert retry_btn.state == "success"
    retry_btn.finish_success()
    assert retry_btn.state == "idle"
    assert retry_btn.isHidden() and wrapper.retry_error.isHidden()


def test_user_bubble_width_matches_document_without_trailing_gap(editor, request_plan, app):
    panel = editor.assistant
    for index, text in enumerate(("你好", "气泡测试", "哈哈哈哈哈哈", "hhhhhhh")):
        request_plan(text).finish(plan("chat", message="收到"), "")
        app.processEvents()
        wrapper = panel.conversation.feed.itemAt(index * 2).widget()
        view = wrapper.message_view
        bubble = wrapper.bubble_frame
        doc = view.document().clone()
        doc.setDefaultFont(view.font())
        doc.setTextWidth(-1)
        ideal = ceil(doc.idealWidth())
        assert view.document().lineCount() == 1
        assert ideal <= view.width() <= ideal + 4
        assert view.width() <= round(panel.conversation.scroll.viewport().width() * 0.82)
        assert isinstance(bubble, UserBubble)
        assert bubble.corner_radius() == min(16.0, bubble.width() / 2, bubble.height() / 2) > 0


def test_user_bubbles_balance_visible_text_on_both_sides(editor, request_plan, app):
    panel = editor.assistant
    editor.resize(1100, 780)
    editor.show()
    editor.tabs.setCurrentWidget(panel)
    app.processEvents()
    texts = ("逆光人像怎么保留天空细节？", "（光线）", "Hi 🥰", "مرحبا بالعالم؟",
             "街景\n  下一行很短\n另一段话。", "A long message wraps when the panel is narrow. " * 3)
    for text in texts:
        request_plan(text).finish(plan("chat", message="收到"), "")
    panel.conversation.finish_entrances()
    fill = np.array(QColor(editor.colors["text_selected"]).getRgb()[:3])
    # Offscreen font rasterization can leave a few more pixels inside the glyph bounds.
    tolerance = 4 if app.platformName() == "offscreen" else 2
    for width in (260, 470):
        editor.resize_tool_panel(width)
        app.processEvents()
        for index, text in enumerate(texts):
            wrapper = panel.conversation.feed.itemAt(index * 2).widget()
            bubble = wrapper.bubble_frame
            image = bubble.grab().toImage()
            pixels = to_array(image)[..., :3].astype(np.int16)
            scale = image.devicePixelRatio()
            top, side = round(bubble.V_PADDING * scale), round(bubble.H_PADDING * scale / 2)
            visible = np.max(np.abs(pixels[top:-top, side:-side] - fill), axis=2) > 30
            ink_columns = np.where(visible)[1] + side
            left, right = ink_columns.min(), image.width() - 1 - ink_columns.max()
            assert abs(left - right) <= tolerance, (text, left, right)
            assert min(left, right) >= round(bubble.H_PADDING * scale) - 1
            assert wrapper.message_view.toPlainText() == text.strip()


def test_assistant_user_text_context_menus_hide_shortcuts_and_copy(editor, request_plan, app):
    panel = editor.assistant
    request_plan("逆光人像怎么保留天空细节？").finish(plan("chat", message="收到"), "")
    row = panel.conversation.feed.itemAt(0).widget()
    panel.input.setPlainText("输入框内容")
    menus = []

    for edit, text in ((row.message_view, "逆光"), (panel.input, "输入")):
        cursor = edit.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
        edit.setTextCursor(cursor)
        menu = user_text_menu(edit, QPoint(4, 8))
        actions = [action for action in menu.actions() if not action.isSeparator()]
        labels = [action.text() for action in actions]
        assert all("\t" not in label and "&" not in label and "(" not in label for label in labels)
        assert all(not action.isShortcutVisibleInContextMenu() for action in actions)
        copy = next(action for action in actions if "复制" == action.text())
        assert copy.isEnabled()
        menus.append(len(actions))
        copy.trigger()
        assert app.clipboard().text() == text and edit.textCursor().hasSelection()
        menu.deleteLater()
    assert len(menus) == 2 and menus[0] < menus[1]


def test_clicking_around_sent_message_clears_selected_text(editor, request_plan, app):
    panel = editor.assistant
    editor.show()
    editor.tabs.setCurrentWidget(panel)
    request_plan("逆光人像怎么保留天空细节？").finish(plan("chat", message="收到"), "")
    panel.conversation.finish_entrances()
    app.processEvents()
    row = panel.conversation.feed.itemAt(0).widget()
    view = row.message_view
    for widget, position in ((view.viewport(), QPoint(20, 8)), (row.bubble_frame, QPoint(4, 12)),
                             (editor.canvas, editor.canvas.rect().center())):
        cursor = view.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(8, QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(cursor)
        assert view.textCursor().hasSelection()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=position)
        assert not view.textCursor().hasSelection()


def test_retry_button_visual_states_and_theme_colors(editor, request_plan):
    panel = editor.assistant
    request_plan("你好").finish(None, "连接失败")
    wrapper = panel.retry_target["wrapper"]
    retry_btn = wrapper.retry_button

    center = retry_btn.circle_center().toPoint()
    assert retry_btn.hitButton(center)
    assert not retry_btn.hitButton(QPoint(0, 0))

    editor.apply_theme("dark", "#639cf4")
    assert retry_btn.palette_colors()[0] == editor.colors["accent"]
    retry_btn.set_hover_progress(1.0)
    assert retry_btn.palette_colors()[0] == mix(editor.colors["accent"], "#000000", 0.08)
    retry_btn.set_hover_progress(0.0)

    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(center), QPointF(center),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(center), QPointF(center),
                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    retry_btn.mousePressEvent(press)
    assert retry_btn.pressed_scale == 0.95
    retry_btn.mouseReleaseEvent(release)
    assert retry_btn.pressed_scale == 1.0
    assert retry_btn.state == "loading"
    panel.stop_request()
    assert retry_btn.state == "idle"

    retry_btn.setEnabled(False)
    assert retry_btn.palette_colors()[0] == "#2A2D33"
    editor.apply_theme("light", "#f48183")
    assert retry_btn.palette_colors()[0] == "#F1F3F5"
    retry_btn.setEnabled(True)
    assert retry_btn.palette_colors()[0] == editor.colors["accent"]

    retry_btn.set_success()
    assert retry_btn.palette_colors()[0] == "#22c55e"
    retry_btn.reset_state()

    editor.apply_language("en", persist=False)
    try:
        assert retry_btn.accessibleName() == "Retry"
        assert retry_btn.toolTip() == "Retry"
        assert wrapper.retry_error.text() == "Retry failed. Please try again later."
    finally:
        editor.apply_language("zh_CN", persist=False)


def test_escape_cancels_message_editing(editor, request_plan):
    panel = editor.assistant
    request_plan("原消息").finish(plan("chat", message="好的"), "")
    panel.input.setPlainText("草稿内容")
    edit = next(action for action in panel.conversation.findChildren(MessageAction) if action.caption == "编辑消息")
    edit.click()
    assert panel.editing_message is not None and not panel.cancel_edit.isHidden()
    QTest.keyClick(panel.input, Qt.Key.Key_Escape)
    assert panel.editing_message is None and panel.cancel_edit.isHidden()
    assert panel.input.toPlainText() == "草稿内容"


def test_config_loads_saved_secret_when_switching_back_to_another_origin(editor, monkeypatch):
    panel = editor.assistant
    panel.address, panel.model, panel.secret = "https://a.test/v1/chat/completions", "m", "key-a"
    secrets = {"https://b.test/v1/chat/completions": "key-b"}
    monkeypatch.setattr("editor.assistant_panel.credential", lambda addr, new_value=None: secrets.get(addr, ""))

    dialog = AssistantConfig(panel)
    try:
        assert dialog.secret.text() == "key-a"
        dialog.address.setText("https://b.test/v1")
        dialog.sync_secret()
        assert dialog.secret.text() == "key-b"

        dialog.address.setText("https://c.test/v1")
        dialog.sync_secret()
        assert dialog.secret.text() == ""

        dialog.address.setText("https://a.test/v1")
        dialog.sync_secret()
        assert dialog.secret.text() == "key-a"

        dialog.secret.setText("manual-key")
        dialog.mark_secret_edited()
        dialog.address.setText("https://b.test/v1")
        dialog.sync_secret()
        assert dialog.secret.text() == "manual-key"
    finally:
        dialog.deleteLater()
