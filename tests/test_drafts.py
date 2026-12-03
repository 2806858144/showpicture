import json
from dataclasses import asdict, replace

import pytest
from PySide6.QtWidgets import QDialogButtonBox

from cutout.matte import CutoutSettings
from detail.repair import RepairStroke
from editor.draft_session import DraftSession
from editor.pipeline import EditSettings
from fileio.drafts import DRAFT_VERSION, load_draft, save_draft
from overlay.annotations import TextSettings
from tone.adjustments import ToneSettings
from tone.local import LocalMask


MODERN_EDITS = EditSettings(
    crop=(0.15, 0.1, 0.85, 0.9), crop_ratio=(2, 3), tone=ToneSettings(exposure=17, vibrance=24),
    texts=(TextSettings(content="草稿文字", visible=False),),
    local_masks=(LocalMask(exposure=21, contrast=18, highlights=-12, shadows=10, visible=False),),
    repair_strokes=(RepairStroke(((0.5, 0.5),), 39),),
    cutout=CutoutSettings(color=(12, 67, 198)),
)


def write_draft(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, 7, 8, 9, DRAFT_VERSION])
def test_load_draft_versions(tmp_path, version):
    source = tmp_path / "原图.png"
    draft = tmp_path / "测试.showpicture"
    fields = asdict(MODERN_EDITS)
    expected = MODERN_EDITS
    if version <= 9:
        for mask in fields["local_masks"]:
            del mask["subject_png"]
    if version <= 8:
        del fields["tone"]["vibrance"]
        expected = replace(expected, tone=replace(expected.tone, vibrance=0))
    if version == 1:
        del fields["local_masks"]
        expected = replace(expected, local_masks=())
    elif version <= 7:
        for field in ("visible", "contrast", "highlights", "shadows"):
            del fields["local_masks"][0][field]
        expected = replace(expected, local_masks=(LocalMask(exposure=21),))
    if version <= 2:
        del fields["repair_strokes"]
        expected = replace(expected, repair_strokes=())
    elif version <= 6:
        del fields["repair_strokes"][0]["algorithm"]
    if version <= 3:
        del fields["cutout"]
        expected = replace(expected, cutout=CutoutSettings())
    elif version <= 5:
        del fields["cutout"]["edge_shift"]
        del fields["cutout"]["feather"]
    if version <= 4:
        del fields["crop_ratio"]
        del fields["texts"][0]["visible"]
        expected = replace(expected, crop_ratio=None, texts=(replace(expected.texts[0], visible=True),))
    write_draft(draft, {"version": version, "source": source.name, "edits": fields})
    assert load_draft(draft) == (source, expected)


@pytest.mark.parametrize(("field", "value"), [
    ("crop", [0.8, 0.1, 0.7, 0.9]),
    ("crop_ratio", [2, 5]),
    ("repair_strokes", [{"points": [[1.2, 0.5]], "diameter": 27, "algorithm": "ns"}]),
    ("repair_strokes", [{"points": [[0.5, 0.5]], "diameter": 27, "algorithm": "other"}]),
    ("cutout", {**asdict(CutoutSettings()), "color": [10, 20, 256]}),
    ("cutout", {**asdict(CutoutSettings()), "edge_shift": 13}),
    ("cutout", {**asdict(CutoutSettings()), "feather": -1}),
    ("local_masks", [{**asdict(LocalMask()), "extent": [0, 0]}]),
    ("local_masks", [{**asdict(LocalMask()), "visible": 1}]),
    ("local_masks", [{**asdict(LocalMask()), "contrast": 101}]),
    ("tone", {**asdict(ToneSettings()), "curve": [0, 50, 90, 200, 260]}),
    ("tone", {**asdict(ToneSettings()), "vibrance": 101}),
])
def test_reject_invalid_edit_parameters(tmp_path, field, value):
    edits = asdict(EditSettings())
    edits[field] = value
    draft = tmp_path / "bad.showpicture"
    write_draft(draft, {"version": DRAFT_VERSION, "source": "input.png", "edits": edits})
    with pytest.raises(ValueError, match="编辑参数无效"):
        load_draft(draft)


@pytest.mark.parametrize("version", [0, DRAFT_VERSION + 1, True, "5"])
def test_reject_invalid_draft_versions(tmp_path, version):
    draft = tmp_path / "bad.showpicture"
    write_draft(draft, {"version": version, "source": "input.png", "edits": asdict(EditSettings())})
    with pytest.raises(ValueError):
        load_draft(draft)


def test_saved_draft_round_trip_and_dirty_state(tmp_path):
    source = tmp_path / "原图.png"
    source.touch()
    draft = tmp_path / "saved.showpicture"
    save_draft(draft, source, MODERN_EDITS)
    assert json.loads(draft.read_text(encoding="utf-8"))["source"] == source.name
    resolved, session = DraftSession.open_document(None, draft)
    assert resolved == source and session.path == draft
    assert not session.is_dirty(MODERN_EDITS)
    changed = replace(MODERN_EDITS, rotation=1)
    assert session.is_dirty(changed)
    assert session.save(None, source, lambda: changed)
    assert not session.is_dirty(changed)
    assert load_draft(draft) == (source, changed)


def test_relocated_source_requires_save(tmp_path, monkeypatch):
    draft = tmp_path / "moved.showpicture"
    source = tmp_path / "before.png"
    moved = tmp_path / "after.png"
    moved.touch()
    save_draft(draft, source, MODERN_EDITS)
    monkeypatch.setattr("editor.draft_session.QFileDialog.getOpenFileName", lambda *args: (str(moved), ""))
    resolved, session = DraftSession.open_document(None, draft)
    assert resolved == moved and session.is_dirty(MODERN_EDITS)

    def cancel(*args, **kwargs):
        return QDialogButtonBox.StandardButton.Cancel

    def accept(*args, **kwargs):
        return QDialogButtonBox.StandardButton.Save

    def persist():
        return session.save(None, moved, lambda: MODERN_EDITS)

    assert not session.confirm_leave(MODERN_EDITS, cancel, persist)
    assert session.confirm_leave(MODERN_EDITS, accept, persist)
    assert not session.is_dirty(MODERN_EDITS)
    assert load_draft(draft) == (moved, MODERN_EDITS)
