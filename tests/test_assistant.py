import json
from dataclasses import replace
from math import ceil
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import editor.window as window
from cutout.matte import CutoutStage
from editor.assistant_background import BackgroundEdit
from editor.assistant_client import FIELDS, LOCAL_FIELDS, editing_tools, endpoint, parse_plan, tool_plan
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


def function_call(name, **arguments):
    return {"type": "function", "id": "call_1",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


def test_scoped_tools_and_validation():
    def names(fields):
        return {item["function"]["name"] for item in editing_tools(fields)}

    assert names({}) == {"reply_to_user", "generate_image"}
    assert names(LOCAL_FIELDS) == {"reply_to_user", "suggest_adjustments", "apply_adjustments"}
    background = function_call("set_background", message="换底", color="#abcdef")
    assert parse_plan(tool_plan([background], FIELDS))[2] == {"color": "#ABCDEF"}
    with pytest.raises(ValueError):
        tool_plan([background], LOCAL_FIELDS)
    adjust = function_call("apply_adjustments", message="调整", changes={"shadows": 15})
    assert parse_plan(tool_plan([adjust], LOCAL_FIELDS), LOCAL_FIELDS)[2] == {"shadows": 15}
    for changes in ({"shadows": 101}, {"shadows": True}, {"shadows": 2.5}, {"beauty": 20}, {}):
        with pytest.raises(ValueError):
            tool_plan([function_call("apply_adjustments", message="调整", changes=changes)], LOCAL_FIELDS)
    with pytest.raises(ValueError):
        tool_plan([adjust, adjust], LOCAL_FIELDS)


@pytest.mark.parametrize("legacy", [False, True])
def test_assistant_protocol_over_http(editor, legacy):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body)
            status = 200
            if legacy and "tools" in body:
                status = 400
                response = {"error": {"message": "This model does not support tools"}}
            elif not legacy and body["messages"][-1]["role"] == "user":
                reads = [function_call("get_edit_state"), function_call("get_preview_brightness")]
                reads[1]["id"] = "call_2"
                response = {"choices": [{"message": {"content": None, "tool_calls": reads}}]}
            else:
                change = {"shadows": 18}
                message = ({"content": plan(changes=change)} if legacy else
                           {"content": None, "tool_calls": [function_call("apply_adjustments",
                            message="提亮阴影", changes=change)]})
                response = {"choices": [{"message": message}]}
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        panel = editor.assistant
        panel.address = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        panel.set_reasoning_effort("" if legacy else "high")
        try:
            for _ in range(2):
                panel.input.setPlainText("把阴影调到18")
                panel.submit()
                for _ in range(500):
                    if panel.request is None:
                        break
                    QTest.qWait(10)
                assert panel.request is None and editor.settings().tone.shadows == 18
                editor.undo()
                assert editor.settings().tone.shadows == 0
            assert ["tools" in body for body in received] == ([True, False, False] if legacy else [True] * 4)
            assert all(body.get("reasoning_effort") == (None if legacy else "high") for body in received)
            assert all("thinking" not in body and "output_config" not in body for body in received)
            if not legacy:
                for request in received[1::2]:
                    state, brightness = request["messages"][-2:]
                    assert state["role"] == brightness["role"] == "tool"
                    assert state["tool_call_id"] == "call_1" and brightness["tool_call_id"] == "call_2"
                    assert json.loads(state["content"]) == {}
                    assert json.loads(brightness["content"])["width"] == 32
                    assert "get_edit_state" not in {tool["function"]["name"] for tool in request["tools"]}
        finally:
            server.shutdown()
            thread.join()


def test_anthropic_messages_effort_and_on_demand_image(editor):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    thinking = {"type": "thinking", "thinking": "Use image evidence.", "signature": "signed-content"}
    preview = {"type": "tool_use", "id": "preview_1", "name": "request_visual_preview", "input": {"region": "full"}}
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            captured.append((self.path, self.headers, request))
            self.send_response(200)
            if len(captured) == 1:
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                events = [
                    {"type": "content_block_start", "index": 0, "content_block": {**thinking, "thinking": "", "signature": ""}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": thinking["thinking"]}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": thinking["signature"]}},
                    {"type": "content_block_stop", "index": 0},
                    {"type": "content_block_start", "index": 1, "content_block": {**preview, "input": {}}},
                    {"type": "content_block_delta", "index": 1,
                     "delta": {"type": "input_json_delta", "partial_json": json.dumps(preview["input"])}},
                    {"type": "content_block_stop", "index": 1},
                    {"type": "message_delta", "delta": {"stop_reason": "tool_use"}},
                    {"type": "message_stop"},
                ]
                for event in events:
                    self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            else:
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                answer = {"type": "tool_use", "id": "edit_1", "name": "apply_adjustments",
                          "input": {"message": "Adjusted shadows", "changes": {"shadows": 18}}}
                response = {"type": "message", "stop_reason": "tool_use", "content": [answer]}
                self.wfile.write(json.dumps(response).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        panel = editor.assistant
        panel.address = endpoint(f"http://127.0.0.1:{server.server_port}/v1", "anthropic")
        panel.secret = "local-fixture-key"
        panel.visual_access.add((panel.address, panel.model))
        panel.set_reasoning_effort("high")
        try:
            for _ in range(200):
                if not editor.preview_pending:
                    break
                QTest.qWait(10)
            panel.input.setPlainText("Look at the photo, then set shadows to 18")
            panel.submit()
            for _ in range(500):
                if not panel.busy:
                    break
                QTest.qWait(10)
            assert not panel.busy and editor.settings().tone.shadows == 18
        finally:
            server.shutdown()
            thread.join()

    first, followup = [body for _, _, body in captured]
    for path, headers, body in captured:
        assert path == "/v1/messages"
        assert headers["x-api-key"] == "local-fixture-key" and headers["anthropic-version"] == "2023-06-01"
        assert headers["Authorization"] is None
        assert body["thinking"] == {"type": "adaptive"} and body["output_config"] == {"effort": "high"}
        assert "reasoning_effort" not in body and body["max_tokens"] > 0
        assert body["system"][0]["type"] == "text"
    assert first["messages"][-1]["content"] == [{"type": "text", "text": "Look at the photo, then set shadows to 18"}]
    assert any(tool["name"] == "request_visual_preview" and "input_schema" in tool for tool in first["tools"])
    assert followup["messages"][-2]["content"] == [thinking, preview]
    result, _, visual = followup["messages"][-1]["content"]
    assert result["tool_use_id"] == preview["id"] and json.loads(result["content"])["status"] == "ready"
    assert visual["type"] == "image" and visual["source"]["type"] == "base64"
    assert all("signed-content" not in message["content"] for message in panel.messages)


def test_review_may_request_an_image_without_exposing_edit_tools(editor, monkeypatch):
    from PySide6.QtNetwork import QNetworkReply

    client = editor.assistant.client
    posts, completed = [], []

    def post(address, secret, body, callback):
        posts.append((body, callback))
        return SimpleNamespace(abort=lambda: None)

    monkeypatch.setattr(client, "post", post)
    client.request("https://example.test/v1/chat/completions", "test", "",
                   [{"role": "system", "content": "Return a review decision as JSON."},
                    {"role": "user", "content": "Review the candidate."}],
                   lambda *args: completed.append(args), effort="medium",
                   observations={"request_visual_preview": lambda region: ({"status": "ready"}, "data:image/png;base64,AA==")})

    reply = SimpleNamespace(error=lambda: QNetworkReply.NetworkError.NoError)
    first, received = posts[0]
    assert [tool["function"]["name"] for tool in first["tools"]] == ["request_visual_preview"]
    assert first["messages"][-1]["content"] == "Review the candidate."
    call = function_call("request_visual_preview", region="full")
    received(reply, 200, False, json.dumps({"choices": [{"message": {"tool_calls": [call]}}]}).encode())
    followup, received = posts[1]
    assert followup["reasoning_effort"] == "medium"
    assert followup["messages"][-1]["content"][1]["type"] == "image_url"
    result = json.dumps({"decision": "accept"})
    received(reply, 200, False, json.dumps({"choices": [{"message": {"content": result}}]}).encode())
    assert completed == [(result, "")]


def test_anthropic_endpoint_resolution():
    assert endpoint("https://api.anthropic.com") == "https://api.anthropic.com/v1/messages"
    assert endpoint("https://proxy.test/api/v1/messages") == "https://proxy.test/api/v1/messages"
    assert endpoint("https://proxy.test/api/v1/chat/completions", "anthropic") == "https://proxy.test/api/v1/messages"
    assert endpoint("https://api.anthropic.com/v1/chat/completions") == "https://api.anthropic.com/v1/chat/completions"


@pytest.fixture(scope="module")
def app():
    with pytest.MonkeyPatch.context() as patch:
        # Use Chromium's software compositor for the offscreen Qt test windows.
        patch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu", prepend=" ")
        yield QApplication.instance() or QApplication(["pytest", "-platform", "offscreen"])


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
    editor.deleteLater()
    app.sendPostedEvents(editor, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.fixture
def request_plan(editor, monkeypatch):
    panel = editor.assistant

    def start(address, model, secret, messages, callback, *, fields, observations):
        return SimpleNamespace(messages=messages, finish=callback, abort=lambda: None)

    def submit(prompt):
        panel.input.setPlainText(prompt)
        panel.submit()
        assert panel.request is not None
        return panel.request

    monkeypatch.setattr(panel.client, "request", start)
    return submit


def test_text_only_brightness_tracks_rendered_preview(editor, request_plan, tmp_path):
    pixels = np.zeros((24, 32, 4), dtype=np.uint8)
    pixels[:, :16] = (32, 32, 32, 255)
    path = tmp_path / "half-transparent.png"
    save_image(pixels, str(path))
    editor.load_path(str(path))

    def query():
        request = request_plan("这张图偏暗吗？")
        assert isinstance(request.messages[-1]["content"], str)
        state = json.loads(request.messages[0]["content"].split("Current editor state: ")[1])
        assert not state["visual_preview_available"]
        request.finish(plan("chat"), "")
        return state["preview_brightness"]

    def wait_for_preview():
        for _ in range(200):
            if not editor.preview_pending:
                return
            QTest.qWait(10)
        pytest.fail("Preview did not finish")

    wait_for_preview()
    first = query()
    assert (first["width"], first["height"]) == (32, 24)
    assert first["mean_0_255"] == 32 and first["dark_pct_0_63"] == 100
    editor.tone.controls["brightness"].slider.setValue(50)
    assert query()["status"] == "pending"
    wait_for_preview()
    assert query()["mean_0_255"] > first["mean_0_255"]

    save_image(np.zeros_like(pixels), str(path))
    editor.load_path(str(path))
    wait_for_preview()
    assert query()["status"] == "no_visible_pixels"


def test_current_edit_summary_after_manual_changes_and_undo(editor, request_plan):
    def query():
        request = request_plan("现在有哪些编辑？")
        state = json.loads(request.messages[0]["content"].split("Current editor state: ")[1])
        request.finish(plan("chat"), "")
        return state

    assert query()["edit_summary"] == {}
    editor.tone.controls["exposure"].slider.setValue(12)
    editor.apply_settings(replace(editor.settings(), local_masks=(LocalMask(shadows=8),)))
    state = query()
    assert state["target"] == "selected_mask" and state["mask"]["number"] == 1
    assert state["edit_summary"] == {"global_tone": {"exposure": 12}, "local_masks": [
        {"number": 1, "kind": "radial", "visible": True, "shadows": 8}]}
    editor.undo()
    editor.assistant.scope.setCurrentIndex(0)
    assert query()["edit_summary"] == {"global_tone": {"exposure": 12}}


def test_summary_reports_layer_metadata_without_content_or_matte_bytes():
    from cutout.matte import CutoutSettings
    from editor.assistant_state import edit_summary
    from filters.presets import FilterSettings
    from overlay.annotations import TextSettings

    edits = EditSettings(image_filter=FilterSettings("amber", 60), rotation=1,
                         texts=(TextSettings(content="private", visible=False),),
                         cutout=CutoutSettings(matte_png="private", color=(0, 0, 0)))
    summary = edit_summary(edits)
    assert summary["image_filter"] == {"name": "暖棕胶片", "strength": 60}
    assert summary["geometry"] == {"clockwise_quarter_turns": 1}
    assert not summary["text_layers"][0]["visible"]
    assert summary["cutout"] == {"has_subject_matte": True, "background_color": "#000000"}
    assert "private" not in json.dumps(summary)


def finish_workflow(editor):
    from time import monotonic, sleep
    deadline = monotonic() + 15
    while monotonic() < deadline:
        QApplication.processEvents()
        if not editor.assistant.busy:
            return
        sleep(.01)
    pytest.fail("Workflow did not finish")


def test_shadow_workflow_protects_highlights_and_commits_once(editor, request_plan, tmp_path):
    from editor.pipeline import render_image

    image = np.full((80, 120, 3), 35, np.uint8)
    image[:, 90:] = 253
    path = tmp_path / "backlit.png"
    save_image(image, str(path))
    editor.load_path(str(path))
    before = editor.settings()
    request_plan("提亮暗部并保住高光").finish(plan("recover_shadows", {"strength": 35}), "")
    finish_workflow(editor)
    after = editor.settings()
    assert after.tone.shadows == 35 and after.tone.exposure == 0
    pixels, _ = render_image(editor.original, after, preview=False)
    assert pixels[10, 10, 0] > 35 and pixels[10, 100, 0] == 253
    assert len(editor.history) == 1
    editor.assistant.undo_card.button.click()
    assert editor.settings() == before


def test_face_workflow_only_brightens_selected_geometry(editor, request_plan, monkeypatch):
    from editor.pipeline import render_image

    monkeypatch.setattr(editor.face_analysis, "for_frame",
                        lambda *args: np.array([[.1, .2, .4, .6]], dtype=float))
    request_plan("只提亮人脸").finish(plan("brighten_face", {"strength": 30}), "")
    finish_workflow(editor)
    mask, = editor.settings().local_masks
    assert np.allclose(mask.center, (.3, .5)) and mask.exposure == 30
    pixels, _ = render_image(editor.original, editor.settings(), preview=False)
    assert pixels[12, 9, 0] > pixels[12, 30, 0] == 125
    editor.undo()
    assert not editor.settings().local_masks


def test_color_recipe_composes_filter_hsl_and_curve_once(editor, request_plan):
    changes = {"filter": "amber", "filter_strength": 45, "hsl": {"blue": {"saturation": 22}},
               "curves": {"red": [0, 67, 133, 197, 255]}}
    request_plan("套用暖棕胶片并调蓝色色域").finish(plan("color_recipe", changes), "")
    finish_workflow(editor)
    edits = editor.settings()
    assert edits.image_filter.preset_id == "amber" and edits.image_filter.strength == 45
    assert edits.tone.hsl[4] == (0, 22, 0)
    assert edits.tone.channel_curves[0] == (0, 67, 133, 197, 255)
    assert len(editor.history) == 1
    editor.undo()
    assert editor.settings() == EditSettings()
    with pytest.raises(ValueError):
        parse_plan(plan("color_recipe", {"hsl": {"orange": {"hue": 61}}}))


def test_filter_choices_only_commit_selected_preview(editor, request_plan):
    request_plan("比较几种胶片滤镜").finish(plan("compare_filters", {"presets": ["amber", "cinema"]}), "")
    finish_workflow(editor)
    card = editor.assistant.preview_choice
    assert card.choices[0][1].toImage() != card.choices[1][1].toImage()
    card.buttons[1].click()
    assert not editor.history and not editor.settings().image_filter.preset_id
    card.apply.click()
    assert editor.settings().image_filter.preset_id == "cinema"
    assert len(editor.history) == 1 and not card.apply.isEnabled()
    editor.assistant.undo_card.button.click()
    assert editor.settings() == EditSettings()


def test_review_composition_then_save_and_reopen(editor, request_plan, tmp_path):
    from editor.pipeline import render_image
    from fileio.drafts import load_draft, save_draft
    from fileio.images import load_image

    args = {"turn": "right", "flip": "horizontal", "center_crop": "5:7"}
    request_plan("右转，再水平镜像并裁成5:7").finish(plan("preview_composition", args), "")
    finish_workflow(editor)
    assert not editor.history
    card = editor.assistant.preview_choice
    card.apply.click()
    edits = editor.settings()
    assert edits.rotation == 1 and edits.geometry.mirror_x and edits.crop_ratio == (5, 7)
    dest = tmp_path / "crop.png"
    pixels, _ = render_image(editor.original, edits, preview=False)
    save_image(pixels, str(dest))
    result = load_image(str(dest))
    assert result.shape[:2] == (32, 22)
    draft = tmp_path / "crop.showpicture"
    save_draft(draft, editor.source_path, edits)
    assert load_draft(draft)[1] == edits
    editor.undo()
    assert editor.settings() == EditSettings()


def test_id_photo_does_not_commit_until_selected(editor, request_plan, monkeypatch, tmp_path):
    from editor.pipeline import render_image
    from fileio.drafts import load_draft, save_draft
    from fileio.images import load_image

    image = np.zeros((160, 180, 4), np.uint8)
    image[30:115, 32:75] = (70, 55, 45, 255)
    path = tmp_path / "portrait.png"
    save_image(image, str(path))
    editor.load_path(str(path))
    monkeypatch.setattr(editor.face_analysis, "for_frame", lambda *args: np.array([[.24,.22,.13,.22]]))
    request_plan("白底一寸，脸部提亮").finish(plan("preview_id_photo", {"color": "#FFFFFF", "face_exposure": 20}), "")
    finish_workflow(editor)
    assert not editor.history
    editor.assistant.preview_choice.apply.click()
    edits = editor.settings()
    assert edits.cutout.color == (255, 255, 255) and len(edits.local_masks) == 1
    result, _ = render_image(editor.original, edits, preview=False)
    dest = tmp_path / "id.png"
    save_image(result, str(dest))
    pixels = load_image(str(dest))
    assert pixels.shape[0] * 5 == pixels.shape[1] * 7 and np.all(pixels[0, 0, :3] == 255)
    draft = tmp_path / "portrait.showpicture"
    save_draft(draft, path, edits)
    assert load_draft(draft)[1] == edits
    assert len(editor.history) == 1
    editor.undo()
    assert editor.settings() == EditSettings()


def test_id_photo_download_declined_keeps_document(editor, request_plan, monkeypatch):
    from cutout.matte import ModelStatus
    from PySide6.QtWidgets import QMessageBox

    editor.cutout.model_status = ModelStatus.DOWNLOAD_REQUIRED
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    monkeypatch.setattr(editor.assistant, "start_workflow", lambda *args: pytest.fail("Unapproved inference"))
    request_plan("制作蓝底证件照").finish(plan("preview_id_photo", {"color": "#0066FF"}), "")
    assert not editor.assistant.busy and not editor.history and editor.assistant.preview_choice is None


def test_export_request_opens_review_with_exact_pixels(editor, request_plan, monkeypatch):
    from PySide6.QtGui import QImage
    from editor.export_dialog import ExportDialog

    def review(parent, original, edits, pool, source, analysis, *, initial):
        dialog = ExportDialog(original, edits, pool, parent, initial=initial)
        assert dialog.options() == (b"jpeg", 88, (320, 240))
        for _ in range(200):
            if dialog.data is not None:
                break
            QTest.qWait(10)
        image = QImage.fromData(dialog.data)
        assert (image.width(), image.height()) == (320, 240)
        dialog.reject()
        dialog.deleteLater()
        return None

    monkeypatch.setattr(window, "choose_export", review)
    changes = {"target": "current", "width": 320, "height": 240, "format": "jpeg", "quality": 88}
    request_plan("导出JPEG").finish(plan("prepare_export", changes), "")
    assert not editor.assistant.busy and not editor.history
    with pytest.raises(ValueError):
        parse_plan(plan("prepare_export", {**changes, "target": "queue"}))


def test_queue_copy_tone_applies_only_on_export(editor, tmp_path):
    from editor.batch_dialog import BatchExportDialog
    from fileio.images import load_image

    path = tmp_path / "queued.png"
    save_image(np.full((30, 60, 3), 45, dtype=np.uint8), str(path))
    snapshot = EditSettings(rotation=1)
    queue = {path: snapshot}
    editor.tone.controls["brightness"].slider.setValue(30)
    dialog = BatchExportDialog(editor.pool, editor.settings(), {}, (), path, editor, queue=queue,
                               initial={"format": "png", "long_edge": 42, "copy_current_tone": True})
    assert dialog.copy_tone.isChecked() and queue[path] == snapshot
    dialog.directory = tmp_path
    dialog.start_batch()
    for _ in range(300):
        if dialog.task is None:
            break
        QTest.qWait(10)
    assert not queue and dialog.exported[path] == replace(snapshot, tone=editor.settings().tone)
    pixels = load_image(str(tmp_path / "queued-edited.png"))
    assert pixels.shape[:2] == (42, 21) and pixels[4, 4, 0] > 45
    dialog.reject()


def test_subject_background_mask_tracks_crop_rotation_and_survives_draft(editor, request_plan, monkeypatch, tmp_path):
    from cutout.matte import ModelStatus, encode_alpha
    from editor.assistant_state import edit_summary
    from editor.pipeline import render_image
    from fileio.drafts import load_draft, save_draft
    from fileio.images import load_image

    source = tmp_path / "off-center.png"
    rgb = np.full((80, 120, 3), 60, np.uint8)
    rgb[14:59, 23:46] = (225, 50, 40)
    save_image(rgb, str(source))
    editor.load_path(str(source))
    encoded = encode_alpha((rgb[..., 0] > 200).astype(np.uint8) * 255)
    editor.cutout.model_status = ModelStatus.CACHED
    monkeypatch.setattr("editor.assistant_workflows.estimate_matte", lambda *args: encoded)
    request_plan("把背景压暗").finish(plan("subject_adjustment", {
        "region": "background", "adjustments": {"exposure": -35}}), "")
    finish_workflow(editor)
    edits = editor.settings()
    mask, = edits.local_masks
    assert mask.kind == "subject" and mask.inverted and not edits.cutout.matte_png
    assert encoded not in json.dumps(edit_summary(edits))
    assert len(editor.history) == 1
    editor.rotate(1)
    rotated = editor.settings()
    rotated = replace(rotated, crop=(.1, .1, .85, .82), geometry=replace(rotated.geometry, mirror_x=True))
    editor.apply_settings(rotated)
    before, _ = render_image(editor.original, replace(rotated, local_masks=()), preview=False)
    final, _ = render_image(editor.original, rotated, preview=False)
    dest = tmp_path / "background.png"
    save_image(final, str(dest))
    actual = load_image(str(dest))
    subject = before[..., 0] > 200
    assert subject.any() and np.array_equal(actual[subject], before[subject])
    assert (actual[~subject, 0] < before[~subject, 0]).all()
    draft = tmp_path / "subject.showpicture"
    save_draft(draft, source, rotated)
    assert load_draft(draft)[1] == rotated
    editor.toggle_tool_panel(editor.tabs.indexOf(editor.local_tone_page))
    editor.local_tone.coverage.setChecked(True)
    overlay = editor.canvas.local_mask
    from PySide6.QtCore import QSize
    coverage = to_array(overlay.coverage_for(QSize(actual.shape[1], actual.shape[0])))
    assert not coverage[subject, 3].any() and coverage[~subject, 3].min() > 100


def test_named_look_round_trip_preserves_geometry_and_undo(editor, request_plan):
    editor.tone.controls["temperature"].slider.setValue(25)
    request_plan("保存为柔暖").finish(plan("save_named_look", {"name": "柔暖"}), "")
    finish_workflow(editor)
    assert "柔暖" in editor.saved_styles
    original_record = editor.saved_styles["柔暖"]
    editor.apply_settings(EditSettings(rotation=1))
    req = request_plan("应用柔暖")
    state = json.loads(req.messages[0]["content"].split("Current editor state: ")[1])
    assert state["saved_look_names"] == ["柔暖"]
    req.finish(plan("apply_named_look", {"name":"柔暖"}), "")
    finish_workflow(editor)
    assert editor.settings().rotation == 1 and editor.settings().tone.temperature == 25
    editor.undo()
    assert editor.settings() == EditSettings(rotation=1)
    request_plan("重复保存").finish(plan("save_named_look", {"name": "柔暖"}), "")
    assert editor.saved_styles["柔暖"] == original_record


def test_workflow_discards_results_after_manual_edits(editor, request_plan, monkeypatch):
    pending = []
    monkeypatch.setattr(editor.assistant, "start_workflow", lambda *args: pending.append(args[-1]))
    request_plan("提亮").finish(plan("recover_shadows", {"strength": 22}), "")
    editor.tone.controls["brightness"].slider.setValue(14)
    pending.pop()((EditSettings(sharpen=99), "", {}), "")
    assert editor.settings().sharpen == 0 and editor.settings().tone.brightness == 14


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

    def start(address, model, secret, messages, callback, *, fields, observations):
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


def test_single_language_model_preserves_history_and_uses_authorized_preview_tool(editor, monkeypatch):
    panel = editor.assistant
    prefs = editor.preferences
    plain, vision = ("https://text.test/v1/chat/completions", "text"), ("https://vision.test/v1/chat/completions", "vision")
    prefs.setValue("assistant/profiles", json.dumps([plain, vision]))
    panel.address, panel.model, panel.secret = *vision, "vision-key"
    keys = {plain[0]: "text-key", vision[0]: "vision-key"}
    monkeypatch.setattr("editor.assistant_panel.credential", lambda address, new_value=None: keys[address])
    panel.messages = [{"role": "user", "content": "保留暗部层次"}, {"role": "assistant", "content": plan("chat")}]
    dialog = AssistantConfig(panel)
    dialog.address.setText(plain[0])
    dialog.model.setText(plain[1])
    dialog.preference.setText("保留肤质")
    dialog.accept()
    assert len(panel.messages) == 2 and (panel.address, panel.model) == plain
    assert "key" not in prefs.value("assistant/profiles")
    calls = []
    def capture(address, model, secret, messages, callback, **kwargs):
        calls.append((address, model, secret, messages, kwargs["observations"]))
        return SimpleNamespace(finish=callback, abort=lambda: None)
    monkeypatch.setattr(panel.client, "request", capture)
    for _ in range(200):
        if not editor.preview_pending:
            break
        QTest.qWait(10)
    for authorized in (False, True):
        if authorized:
            panel.visual_access.add(plain)
        panel.input.setPlainText("检查")
        panel.submit()
        address, model, key, messages, observations = calls[-1]
        assert (address, model) == plain and key == keys[address]
        assert isinstance(messages[-1]["content"], str)
        assert ("request_visual_preview" in observations) == authorized
        state = json.loads(messages[0]["content"].split("Current editor state: ")[1])
        assert state["user_editing_preference"] == "保留肤质"
        panel.request.finish(plan("chat"), "")
    dialog.deleteLater()


def test_long_chat_summary_reflects_only_prior_branch(editor, request_plan):
    for n in range(12):
        request_plan(f"问题{n}").finish(plan("chat"), "")
    req = request_plan("继续")
    state = json.loads(req.messages[0]["content"].split("Current editor state: ")[1])
    assert state["earlier_requests"] == {"first_request": "问题0", "turn_count": 4,
                                         "recent_requests_by_action": {"chat": "问题3"}}
    assert req.messages[1]["content"] == "问题4"
    req.finish(plan("chat"), "")


def test_optional_draft_notes_do_not_replay_edits(editor, request_plan, tmp_path):
    panel = editor.assistant
    panel.keep_draft_notes = True
    for i in range(7):
        request_plan(f"修图思路{i}").finish(plan("chat"), "")
    draft = tmp_path / "conversation.showpicture"
    editor.draft.path = draft
    assert editor.has_unsaved_draft() and editor.save_draft()
    notes = json.loads(draft.read_text(encoding="utf8"))["assistant_notes"]
    assert notes == ["修图思路0", "修图思路3", "修图思路4", "修图思路5", "修图思路6"]
    editor.load_path(str(draft))
    assert not editor.history and not editor.has_unsaved_draft() and not panel.messages
    req = request_plan("继续")
    state = json.loads(req.messages[0]["content"].split("Current editor state: ")[1])
    assert state["previous_draft_requests"] == notes
    req.finish(plan("chat"), "")
    panel.keep_draft_notes = False
    editor.load_path(str(draft))
    assert not panel.restored_notes
    assert editor.save_draft()
    assert "assistant_notes" not in json.loads(draft.read_text(encoding="utf8"))


def test_auto_preview_is_opt_in_scoped_and_stale_safe(editor, monkeypatch):
    from base64 import b64decode
    from PySide6.QtGui import QImage
    from editor.assistant_client import observation_results
    panel = editor.assistant
    def capture(address, model, secret, messages, callback, *, fields, observations):
        assert isinstance(messages[-1]["content"], str)
        return SimpleNamespace(obs=observations, finish=callback, abort=lambda: None)
    monkeypatch.setattr(panel.client, "request", capture)
    panel.input.setPlainText("看人脸")
    panel.submit()
    assert "request_visual_preview" not in panel.request.obs
    panel.request.finish(plan("chat"), "")
    panel.visual_access.add((panel.address, panel.model))
    for _ in range(300):
        if not editor.preview_pending:
            break
        QTest.qWait(10)
    monkeypatch.setattr(editor.face_analysis, "cached_boxes", lambda edits: np.array([[.25,.25,.5,.5]]))
    panel.input.setPlainText("看人脸")
    panel.submit()
    read = function_call("request_visual_preview", region="face")
    observations = panel.request.obs
    response = observation_results([read], observations)
    data_url = response[-1]["content"][1]["image_url"]["url"]
    crop = QImage.fromData(b64decode(data_url.split(",")[1]))
    assert (crop.width(), crop.height()) == (16, 12)
    assert observations["analyze_image_stats"]["mean_rgb_0_255"] == [125, 125, 125]
    assert observations["request_visual_preview"]("mask")[1] is None
    editor.tone.controls["exposure"].slider.setValue(10)
    assert observations["request_visual_preview"]("full") == ({"status":"unavailable"}, None)
    panel.request.finish(plan("chat"), "")

def test_review_loop_stages_corrections_and_undoes_once(editor, request_plan, monkeypatch):
    panel = editor.assistant
    initial = editor.settings()
    saved = []
    monkeypatch.setattr(editor, "save_style", lambda: saved.append(editor.settings().tone))
    request_plan("先调整阴影，再加标题").finish(plan("edit_sequence", {"steps": [
        {"action": "apply", "changes": {"shadows": 15}},
        {"action": "add_text", "changes": {"text": "Hi", "position": "bottom_right"}},
    ]}), "")
    for response in ({"decision": "revise", "steps": [{"action": "apply", "changes": {"shadows": 12}}]},
                     {"decision": "accept"}):
        for _ in range(1000):
            if panel.request:
                break
            QTest.qWait(10)
        assert panel.request is not None
        assert "image_url" not in json.dumps(panel.request.messages)
        assert editor.settings() == initial and not editor.history
        panel.request.finish(json.dumps(response), "")
    finish_workflow(editor)
    card = panel.preview_choice
    card.expand.click()
    assert card.expand.isChecked() and len(card.steps[0]) >= 4
    card.apply.click()
    assert editor.settings().texts[-1].content == "Hi"
    assert editor.settings().tone.shadows == 12 and len(editor.history) == 1
    assert not panel.undo_card.save_style.isHidden()
    panel.undo_card.save_style.click()
    assert saved == [editor.settings().tone]
    editor.undo()
    assert panel.undo_card.save_style.isHidden()
    assert editor.settings() == initial


def test_multiple_recipe_previews_and_failure_are_atomic(editor, request_plan, monkeypatch):
    options = [{"name": str(amount), "steps": [{"action": "apply", "changes": {"exposure": amount}}]}
               for amount in (10, 30)]
    request_plan("比较两种效果").finish(plan("edit_sequence", {"choices": options}), "")
    finish_workflow(editor)
    card = editor.assistant.preview_choice
    assert card.choices[0][1].toImage() != card.choices[1][1].toImage()
    card.buttons[1].click()
    assert not editor.history
    card.apply.click()
    assert editor.settings().tone.exposure == 30
    monkeypatch.setattr(editor.face_analysis, "for_frame", lambda *args: np.empty((0, 15), np.float32))
    request_plan("提亮第一张脸").finish(plan("edit_sequence", {"steps": [
        {"action": "apply", "changes": {"exposure": -12}},
        {"action": "brighten_face", "changes": {"face_index": 1, "strength": 10}},
    ]}), "")
    finish_workflow(editor)
    assert editor.settings().tone.exposure == 30 and len(editor.history) == 1


def test_stream_requires_complete_tool_call_and_handles_utf8_fragments():
    from editor.assistant_stream import CompletionStream

    stream = CompletionStream()
    def event(delta, reason=None):
        chunk = {"choices": [{"delta": delta, "finish_reason": reason}]}
        return ("data: " + json.dumps(chunk, ensure_ascii=False) + "\r\n\r\n").encode()
    data = event({"tool_calls": [{"index": 0, "id": "abc", "function": {"name": "reply_to_user",
                       "arguments": '{"message":"'}}]}) + event({"tool_calls": [
                   {"index": 0, "function": {"arguments": '已完成"}'}}]}, "tool_calls")
    for byte in data:
        stream.feed(bytes([byte]))
    msg = json.loads(stream.result())["choices"][0]["message"]
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"message": "已完成"}
    truncated = CompletionStream()
    truncated.feed(data[:len(data)//2])
    assert truncated.result() == b"{}"

@pytest.mark.parametrize("anchor", ["subject", "face"])
def test_subject_or_face_centered_crop(anchor, editor, request_plan, tmp_path, monkeypatch):
    image = np.zeros((60, 120, 4), dtype=np.uint8)
    image[10:50, 76:108] = (150, 125, 100, 255)
    source = tmp_path / "offcenter.png"
    save_image(image, str(source))
    editor.load_path(str(source))
    monkeypatch.setattr(editor.face_analysis, "for_frame",
                        lambda *args: np.array([[.65, .2, .25, .6]]))
    request_plan("裁成正方形").finish(plan("preview_composition", {"center_crop": "1:1", "crop_anchor": anchor}), "")
    finish_workflow(editor)
    editor.assistant.preview_choice.apply.click()
    l, t, r, b = editor.settings().crop
    assert l == pytest.approx(.5) and r == pytest.approx(1)
    assert (t, b) == (0, 1)

@pytest.mark.parametrize("use_photo", [False, True])
def test_image_generation_from_conversation(editor, request_plan, monkeypatch, tmp_path, use_photo):
    import base64
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton
    from editor.assistant_images import image_endpoint
    from fileio.images import load_image

    pixels = np.full((22, 33, 3), (40, 67, 92), dtype=np.uint8)
    sample = tmp_path / "result.png"
    save_image(pixels, str(sample))
    data = sample.read_bytes()
    posts = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            posts.append((self.path, self.headers["Authorization"], self.rfile.read(int(self.headers["Content-Length"]))))
            item = ({"url": base + "/result"} if use_photo else {"b64_json": base64.b64encode(data).decode()})
            body = json.dumps({"data": [item]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            assert not self.headers.get("Authorization")
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            panel = editor.assistant
            monkeypatch.setattr("editor.assistant_panel.credential", lambda address, new_value=None: "image-key")
            monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
            panel.image_address, panel.image_model = image_endpoint(base), "demo"
            for _ in range(200):
                if not editor.preview_pending:
                    break
                QTest.qWait(10)
            initial = editor.settings()
            request_plan("绘制一幅灯塔插画").finish(plan("generate_image", {"prompt": "lighthouse",
                                                                           "use_current_image": use_photo}), "")
            finish_workflow(editor)
            path, key, body = posts[0]
            assert path == ("/images/edits" if use_photo else "/images/generations")
            assert key == "Bearer image-key" and b"lighthouse" in body
            assert (b"image/png" in body) == use_photo
            save = next(b for b in panel.findChildren(QPushButton) if b.text() == "保存生成的图片")
            dest = tmp_path / "saved.png"
            monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(dest), "PNG"))
            save.click()
            assert np.array_equal(load_image(str(dest))[..., :3], pixels)
            assert editor.settings() == initial
        finally:
            server.shutdown()
            thread.join()

def test_image_setup_on_demand_and_reference_decline(editor, request_plan, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    panel = editor.assistant
    setups = []
    monkeypatch.setattr(panel, "configure", lambda *, image=False: setups.append(image) or False)
    monkeypatch.setattr("editor.assistant_panel.generate", lambda *args: pytest.fail("Unexpected image request"))
    request_plan("生成灯塔插画").finish(plan("generate_image", {"prompt": "lighthouse", "use_current_image": False}), "")
    assert setups == [True] and not panel.busy

    panel.image_address, panel.image_model = "https://example.test/v1/images/generations", "image-model"
    questions = []
    def decline(*args):
        questions.append(args[2])
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", decline)
    for _ in range(200):
        if not editor.preview_pending:
            break
        QTest.qWait(10)
    request_plan("重绘当前图片").finish(plan("generate_image", {"prompt": "lighthouse", "use_current_image": True}), "")
    assert len(questions) == 1 and not panel.busy

def test_config_pointer_focus_does_not_latch_section_or_switch_fill(editor):
    from PySide6.QtWidgets import QPushButton

    dialog = AssistantConfig(editor.assistant)
    try:
        dialog.show()
        dialog.activateWindow()
        privacy = next(button for button in dialog.findChildren(QPushButton) if button.text() == "偏好与隐私")

        def background(widget):
            QTest.mouseMove(dialog, QPoint(5, 5))
            QApplication.processEvents()
            image = widget.grab().toImage()
            return image.pixelColor(image.width() - 8, image.height() // 2)

        for section in (dialog.image_toggle, privacy):
            normal = background(section)
            QTest.mouseClick(section, Qt.MouseButton.LeftButton)
            assert section.isChecked() and background(section) == normal
        check = dialog.auto_preview

        def read_switch(expression):
            values = []
            check.page().runJavaScript(expression, values.append)
            for _ in range(100):
                if values:
                    return values[0]
                QTest.qWait(10)
            pytest.fail("React switch did not respond to the browser check")

        button = "document.querySelector('button[role=switch]')"
        for _ in range(100):
            if read_switch(f"Boolean({button})"):
                break
            QTest.qWait(10)
        else:
            pytest.fail("React switch did not mount")
        normal = background(check)
        for checked in (True, False):
            QTest.mouseClick(check.focusProxy(), Qt.MouseButton.LeftButton, pos=QPoint(16, check.height() // 2))
            for _ in range(100):
                if check.isChecked() == checked:
                    break
                QTest.qWait(10)
            assert check.isChecked() == checked and background(check) == normal
            assert not read_switch(f"{button}.matches(':focus-visible')")
        dialog.preference.setFocus()
        QTest.keyClick(dialog.preference, Qt.Key_Tab)
        for _ in range(100):
            if read_switch(f"{button}.matches(':focus-visible')"):
                break
            QTest.qWait(10)
        else:
            pytest.fail("Tab did not give the React switch a visible focus ring")
    finally:
        dialog.reject()

@pytest.mark.parametrize("accept", [False, True])
def test_choice_preference_requires_three_applied_alternatives_and_consent(editor, request_plan, monkeypatch, accept):
    from PySide6.QtWidgets import QMessageBox
    panel = editor.assistant
    questions = []
    def answer(parent, title, question, *buttons):
        questions.append(question)
        return QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", answer)
    panel.preference = "原有偏好"
    for i in range(3):
        options = [{"name": name, "steps": [{"action": "apply", "changes": {"sharpen": amount}}]}
                   for name, amount in (("柔和", 4), ("清晰", 28))]
        request_plan("对比两种锐化效果").finish(plan("edit_sequence", {"choices": options}), "")
        finish_workflow(editor)
        card = panel.preview_choice
        card.buttons[1].click()
        card.buttons[0].click()
        assert not questions
        card.apply.click()
    assert len(questions) == 1 and "较轻的锐化" in questions[0]
    assert panel.preference.startswith("原有偏好")
    assert ("较轻的锐化" in panel.preference) == accept
    assert bool(editor.preferences.value("assistant/preference")) == accept


def test_request_reads_uncached_faces_then_brightens_only_the_left_face(editor, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    import editor.pipeline as pipeline
    panel = editor.assistant
    detections = []
    def detect(image):
        detections.append(image.shape)
        faces = np.zeros((2, 15), np.float32)
        faces[:, :4] = [[21, 4, 7, 9], [4, 4, 7, 9]]
        return faces
    monkeypatch.setattr(pipeline, "detect_faces", detect)
    editor.face_analysis.geometry_key = None
    bodies = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            bodies.append(body)
            if len(bodies) == 1:
                call = function_call("get_faces")
            else:
                faces = json.loads(body["messages"][-1]["content"])
                if faces["count"] == 2:
                    call = function_call("brighten_face", message="提亮左侧人脸", changes={
                        "strength": 20, "face_index": faces["faces"][0]["face_index"]})
                else:
                    call = function_call("reply_to_user", message="条件不满足")
            message = {"choices": [{"message": {"tool_calls": [call]}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(message).encode())
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            panel.address = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
            panel.input.setPlainText("如果照片里有两个人，只提亮左边那位")
            panel.submit()
            finish_workflow(editor)
        finally:
            server.shutdown()
            thread.join()
    assert len(bodies) == 2 and len(detections) == 1
    assert "image_url" not in json.dumps(bodies)
    boxes = json.loads(bodies[-1]["messages"][-1]["content"])["faces"]
    assert boxes[0]["xywh"][0] < boxes[1]["xywh"][0]
    mask, = editor.settings().local_masks
    assert mask.center[0] < .5 and mask.exposure == 20 and len(editor.history) == 1

def test_download_confirmation_rechecks_document_before_work(editor, request_plan, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr("editor.assistant_panel.cached_model", lambda path: False)
    def confirm_then_change(*args):
        editor.apply_settings(replace(editor.settings(), sharpen=9))
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", confirm_then_change)
    monkeypatch.setattr(editor.assistant, "start_workflow", lambda *a, **k: pytest.fail("Stale workflow started"))
    request_plan("仅压暗天空").finish(plan("sky_adjustment", {"exposure": -18}), "")
    assert not editor.assistant.busy and editor.settings().sharpen == 9 and not editor.settings().local_masks


def test_cancel_deferred_face_read_stops_followup(editor, monkeypatch):
    from editor.assistant_client import AssistantClient
    from PySide6.QtNetwork import QNetworkReply
    client = AssistantClient(editor)
    posts, reads = [], []
    def post(address, secret, body, done):
        posts.append(done)
        return SimpleNamespace(abort=lambda: None)
    monkeypatch.setattr(client, "post", post)
    job = client.request("http://localhost/v1", "test", "", [{"role": "system", "content": "test"}],
                         lambda *args: pytest.fail("Cancelled read completed"), fields=FIELDS,
                         observations={"get_faces": reads.append})
    response = {"choices": [{"message": {"tool_calls": [function_call("get_faces")]}}]}
    posts[0](SimpleNamespace(error=lambda: QNetworkReply.NetworkError.NoError), 200, False, json.dumps(response).encode())
    job.abort()
    reads[0]({"count": 0, "faces": []}, "")
    assert len(posts) == 1

def test_history_reopens_linked_photo_and_messages_after_restart(editor, request_plan, tmp_path, monkeypatch):
    panel = editor.assistant
    source_a = editor.source_path
    request_plan("提亮阴影").finish(plan("apply", {"shadows": 22}, message="阴影已提亮"), "")
    assert panel.archive_chat()
    first = panel.chat_id
    panel.new_conversation.click()
    assert not panel.messages and panel.chat_id is None
    request_plan("第二种思路").finish(plan("chat", message="另一种方案"), "")
    assert panel.archive_chat() and panel.chat_id != first
    other = tmp_path / "B.png"
    save_image(np.full((50, 50, 3), 60, np.uint8), str(other))
    assert editor.load_path(str(other))
    request_plan("B图").finish(plan("chat", message="B图的回复"), "")
    assert panel.archive_chat()
    panel.chat_store.rename(first, "A 图自然光")
    reopened = window.EditorWindow()
    reopened.confirm_leave_draft = lambda: True
    try:
        assistant = reopened.assistant
        assistant.history_button.click()
        assert assistant.history_sidebar.list.count() == 3
        assistant.history_button.click()
        assistant.open_chat(first)
        assert reopened.source_path == source_a and reopened.settings().tone.shadows == 22
        assert assistant.chat_caption.text().startswith("A 图自然光")
        assert assistant.messages[0]["content"] == "提亮阴影"
        assert "阴影已提亮" in [w.message_text for w in assistant.conversation.findChildren(window.QWidget)
                              if hasattr(w, "message_text")]
        assert assistant.chat_id == first
        assert len(assistant.chat_store.entries()) == 3
    finally:
        reopened.close()


def test_history_missing_photo_never_edits_current_photo(editor, request_plan, tmp_path):
    panel = editor.assistant
    request_plan("A 的记录").finish(plan("chat"), "")
    panel.archive_chat()
    first, source = panel.chat_id, editor.source_path
    other = tmp_path / "unchanged.png"
    save_image(np.full((30, 30, 3), 140, np.uint8), str(other))
    editor.load_path(str(other))
    source.rename(tmp_path / "missing.png")
    panel.open_chat(first)
    assert panel.detached and panel.messages and editor.source_path == other
    request_plan("只聊天").finish(plan("chat", message="好"), "")
    request_plan("提亮").finish(plan("apply", {"exposure": 25}), "")
    assert not panel.busy and editor.settings().tone.exposure == 0
    assert panel.archive_chat()
    assert panel.chat_store.get(first)[2]["source"] == str(source)

def test_history_candidate_card_requires_matching_edits(editor, request_plan, tmp_path):
    from editor.assistant_conversation import PreviewChoiceCard
    panel = editor.assistant
    request_plan("比较风格").finish(plan("compare_filters", {"presets": ["amber", "cinema"]}), "")
    finish_workflow(editor)
    assert panel.archive_chat()
    original = panel.chat_id
    panel.new_conversation.click()
    panel.open_chat(original)
    card = panel.conversation.feed.itemAt(panel.conversation.feed.count()-1).widget()
    assert isinstance(card, PreviewChoiceCard) and card.apply.isEnabled()
    assert len(card.choices) == 2
    editor.apply_settings(replace(editor.settings(), sharpen=8))
    card.apply.click()
    assert editor.settings().sharpen == 8 and not editor.settings().image_filter.preset_id
    assert not card.apply.isEnabled()


def test_history_restores_saved_generated_image_and_unsent_input(editor, request_plan, tmp_path):
    from editor.assistant_conversation import GeneratedImageCard
    from fileio.images import to_qimage
    panel = editor.assistant
    request_plan("保存图片").finish(plan("chat"), "")
    image = to_qimage(np.full((20, 24, 3), 78, dtype=np.uint8))
    panel.conversation.append_card(GeneratedImageCard(image))
    panel.input.setPlainText("接下来加一点暖色")
    panel.archive_chat()
    key = panel.chat_id
    panel.new_conversation.click()
    panel.open_chat(key)
    assert panel.input.toPlainText() == "接下来加一点暖色"
    row = panel.conversation.feed.itemAt(panel.conversation.feed.count()-1).widget()
    assert isinstance(row, GeneratedImageCard) and row.image.pixelColor(3, 2) == image.pixelColor(3, 2)
