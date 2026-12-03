r"""Evaluate planning through ShowPicture's request builder, without executing model edits.

From the project root:
    .venv\Scripts\python.exe -m eval.assistant_eval
    .venv\Scripts\python.exe -m eval.assistant_eval --endpoint http://localhost:11434/v1 --model MODEL

The default is offline reference replay. Live mode sends synthetic editor metadata and prompts
to the explicit endpoint. Set SHOWPICTURE_EVAL_KEY if the endpoint requires a key.
"""
import argparse
import json
import os
import tempfile
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QEventLoop, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from editor import window
from editor.assistant_client import AssistantClient, TOOLS, editing_tools, endpoint, parse_plan, tool_plan
from editor.pipeline import EditSettings
from fileio.images import save_image
from tone.local import LocalMask


CASES = Path(__file__).with_name("assistant_cases.jsonl")


def reference_plan(case, fields):
    name = next(k for k, (action, _) in TOOLS.items() if action == case["action"])
    available = {tool["function"]["name"] for tool in editing_tools(fields)}
    if name not in available:
        raise ValueError("Reference action unavailable in current scope")
    args = {"message": "Reference reply"}
    if case["action"] == "background":
        args.update(case["changes"])
    elif case["action"] != "chat":
        args["changes"] = case["changes"]
    call = {"type": "function", "id": "reference", "function": {"name": name, "arguments": json.dumps(args)}}
    return tool_plan([call], fields)


def matches(case, action, changes):
    expected_changes = case["changes"]
    # Rotation precedes flipping in the combined composition tool.
    if (case["action"] == "preview_composition" and set(expected_changes) == {"turn", "flip"}
            and action == "edit_sequence" and set(changes) == {"steps"}):
        return changes["steps"] == [
            {"action": "preview_composition", "changes": {key: expected_changes[key]}}
            for key in ("turn", "flip")
        ] or changes["steps"] == [{"action": "preview_composition", "changes": expected_changes}]
    if action == "preview_composition" and "center_crop" in changes:
        changes = {"crop_anchor": "center", **changes}
        expected_changes = {"crop_anchor": "center", **expected_changes}
    if action != case["action"] or changes.keys() != expected_changes.keys():
        return False
    for key, expected in expected_changes.items():
        interval = case.get("tolerance", {}).get(key)
        if interval:
            if type(changes[key]) is not int or not interval[0] <= changes[key] <= interval[1]:
                return False
        elif key == "presets":
            if sorted(changes[key]) != sorted(expected):
                return False
        elif expected != changes[key]:
            return False
    return True


def make_samples(output):
    gradient = np.broadcast_to(np.linspace(18, 75, 240, dtype=np.uint8)[None, :, None], (180, 240, 3)).copy()
    backlit = gradient.copy()
    backlit[:70] = 252
    portrait = gradient.copy()
    y, x = np.indices(gradient.shape[:2])
    ellipse = ((x - 100) / 36)**2 + ((y - 74) / 45)**2 < 1
    portrait[ellipse] = (180, 138, 106)
    alpha = np.dstack((portrait, ellipse.astype(np.uint8) * 255))
    for name, pixels in (("dark", gradient), ("backlit", backlit), ("portrait", portrait), ("alpha", alpha)):
        save_image(pixels, str(output / f"{name}.png"))


def evaluate(case, output, live_address, model):
    editor = window.EditorWindow()
    editor.confirm_leave_draft = lambda: True
    try:
        scene = case["scene"]
        if scene != "empty":
            name = "portrait" if scene == "mask" else scene
            editor.load_path(str(output / f"{name}.png"))
            if scene == "mask":
                editor.apply_settings(EditSettings(local_masks=(LocalMask(),)))
            if case["id"] == "followup":
                editor.apply_settings(EditSettings(beauty=30))
            for _ in range(500):
                if not editor.preview_pending:
                    break
                QTest.qWait(10)
            if editor.preview_pending or editor.preview_error:
                raise RuntimeError("Sample preview unavailable")
        panel = editor.assistant
        panel.model, panel.address, panel.key_loaded = model, live_address or "http://localhost/v1", True
        if case["id"] == "followup":
            panel.messages.extend([{"role": "user", "content": "把人脸磨皮调到30"},
                                   {"role": "assistant", "content": json.dumps({"action": "apply", "message": "磨皮",
                                                                               "changes": {"beauty": 30}})}])
        captured = {}

        def capture(address, model, secret, messages, callback, **options):
            captured.update(messages=messages, **options)
            return SimpleNamespace(abort=lambda: None)

        panel.client.request = capture
        panel.input.setPlainText(case["prompt"])
        panel.submit()
        fields = captured.pop("fields")
        messages = captured.pop("messages")
        start = perf_counter()
        row = {"id": case["id"], "expected": case["action"], "parsed": False, "matched": False}
        if live_address:
            client = AssistantClient(editor)
            loop = QEventLoop()
            reply = []

            def finished(content, error):
                reply.extend((content, error))
                loop.quit()

            job = client.request(live_address, model, os.environ.get("SHOWPICTURE_EVAL_KEY", ""), messages,
                                 finished, fields=fields, **captured)
            loop.exec()
            content, error = reply
            row.update(tools=job.tool_names, fallback=job.used_fallback)
        else:
            error = ""
            content = reference_plan(case, fields)
        row["elapsed_ms"] = round((perf_counter() - start) * 1000, 1)
        if error:
            row["error"] = error
        else:
            try:
                action, _, changes = parse_plan(content, fields)
            except ValueError:
                row["error"] = "Invalid plan"
            else:
                row.update(parsed=True, action=action, changes=changes, matched=matches(case, action, changes))
        return row
    finally:
        editor.close()
        editor.deleteLater()
        QApplication.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint")
    parser.add_argument("--model", action="append", help="Repeat to compare models at the same endpoint")
    parser.add_argument("--case", action="append", dest="case_ids")
    args = parser.parse_args()
    if bool(args.endpoint) != bool(args.model):
        parser.error("Specify both --endpoint and --model for a live run")
    address = endpoint(args.endpoint) if args.endpoint else None
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf8").splitlines() if line.strip()]
    if args.case_ids:
        ids = set(args.case_ids)
        if ids - {case["id"] for case in cases}:
            parser.error("Unknown case ID")
        cases = [case for case in cases if case["id"] in ids]
    root = CASES.parents[1] / "vertify" / "assistant-eval"
    root.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    make_samples(output)
    app = QApplication.instance() or QApplication(["assistant-eval", "-platform", "offscreen"])
    prefs = QSettings(str(output / "isolated.ini"), QSettings.Format.IniFormat)
    runs = []
    for model in dict.fromkeys(args.model or [None]):
        with patch.object(window, "QSettings", return_value=prefs):
            rows = [evaluate(case, output, address, model or "reference") for case in cases]
        summary = {"mode": "live" if address else "offline_reference", "model": model,
                   "cases": len(rows), "parsed": sum(r["parsed"] for r in rows),
                   "matched": sum(r["matched"] for r in rows),
                   "mean_ms": round(sum(r["elapsed_ms"] for r in rows) / len(rows), 1)}
        if address:
            summary["cases_with_valid_tool_calls"] = sum(bool(r.get("tools")) for r in rows)
        runs.append({"summary": summary, "results": rows})
    report = output / "report.json"
    report.write_text(json.dumps(runs[0] if len(runs) == 1 else {"runs": runs}, ensure_ascii=False, indent=2),
                      encoding="utf8")
    for run in runs:
        print(json.dumps(run["summary"]), report)
    app.processEvents()
    return int(any(run["summary"]["matched"] != len(cases) for run in runs))


if __name__ == "__main__":
    raise SystemExit(main())
