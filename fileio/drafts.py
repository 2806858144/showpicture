import json
import os
from dataclasses import asdict, fields, is_dataclass
from math import isfinite
from pathlib import Path
from types import UnionType
from typing import get_args, get_origin

from PySide6.QtCore import QByteArray

from cutout.matte import EDGE_SHIFT_LIMIT, FEATHER_LIMIT, decode_matte
from detail.repair import DEFAULT_REPAIR_ALGORITHM
from editor.i18n import tr
from editor.pipeline import EditSettings
from geometry.operations import CROP_RATIOS
from tone.adjustments import CURVE_X, HUE_BANDS
from .images import save_encoded


DRAFT_SUFFIX = ".showpicture"
DRAFT_FILTER = f"ShowPicture 草稿 (*{DRAFT_SUFFIX})"
DRAFT_VERSION = 10


def save_draft(path: Path, source: Path, edits: EditSettings, *, assistant_notes=()) -> None:
    if path.suffix.lower() != DRAFT_SUFFIX:
        raise ValueError(tr("草稿文件需要使用 {suffix} 扩展名。", suffix=DRAFT_SUFFIX))
    if path.resolve() == source.resolve():
        raise ValueError("草稿文件与原图必须使用不同路径。")
    try:
        source_reference = os.path.relpath(source, path.parent)
    except ValueError:
        # Windows cannot express a relative path between different drives.
        source_reference = str(source.absolute())
    data = {"version": DRAFT_VERSION, "source": source_reference, "edits": asdict(edits)}
    if assistant_notes:
        data["assistant_notes"] = list(assistant_notes)
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    save_encoded(QByteArray(payload), str(path))


def load_draft(path: Path) -> tuple[Path, EditSettings]:
    source, edits, _ = read_draft(path)
    return source, edits


def read_draft(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or type(data.get("version")) is not int:
            raise ValueError
    except (ValueError, RecursionError) as error:
        raise ValueError("草稿文件格式无效。") from error
    if not 1 <= data["version"] <= DRAFT_VERSION:
        raise ValueError(tr("当前版本无法读取格式版本为 {version} 的草稿。", version=data["version"]))

    try:
        source = data["source"]
        if not isinstance(source, str) or not source.strip() or "\0" in source:
            raise ValueError
        saved_edits = data["edits"]
        if isinstance(saved_edits, dict):
            if data["version"] == 1:
                saved_edits["local_masks"] = []
            if data["version"] <= 2:
                saved_edits["repair_strokes"] = []
            if data["version"] <= 3:
                saved_edits["cutout"] = {"matte_png": "", "color": None}
            if data["version"] <= 4:
                saved_edits.setdefault("crop_ratio", None)
                texts = saved_edits.get("texts")
                if isinstance(texts, list):
                    for layer in texts:
                        if isinstance(layer, dict):
                            layer.setdefault("visible", True)
            if data["version"] <= 5 and isinstance(cutout := saved_edits.get("cutout"), dict):
                cutout.setdefault("edge_shift", 0)
                cutout.setdefault("feather", 0)
            if data["version"] <= 6 and isinstance(strokes := saved_edits.get("repair_strokes"), list):
                for stroke in strokes:
                    if isinstance(stroke, dict):
                        stroke.setdefault("algorithm", DEFAULT_REPAIR_ALGORITHM)
            if data["version"] <= 7 and isinstance(masks := saved_edits.get("local_masks"), list):
                for mask in masks:
                    if isinstance(mask, dict):
                        mask.setdefault("visible", True)
                        for field in ("contrast", "highlights", "shadows"):
                            mask.setdefault(field, 0)
            if data["version"] <= 8 and isinstance(tone := saved_edits.get("tone"), dict):
                tone.setdefault("vibrance", 0)
            if data["version"] <= 9 and isinstance(masks := saved_edits.get("local_masks"), list):
                for mask in masks:
                    if isinstance(mask, dict):
                        mask.setdefault("subject_png", "")
        edits = decode_edit_settings(saved_edits)
    except (KeyError, ValueError) as error:
        raise ValueError("草稿的原图路径或编辑参数无效。") from error
    notes = data.get("assistant_notes", [])
    if not isinstance(notes, list) or len(notes) > 5 or not all(isinstance(s, str) and 0 < len(s) <= 180 for s in notes):
        notes = []
    return path.parent / source, edits, tuple(notes)


def decode_edit_settings(value):
    edits = _decode(value, EditSettings)
    _validate_edits(edits)
    return edits


def _decode(value, annotation):
    # JSON arrays must become tuples again for immutable settings and history comparisons.
    origin = get_origin(annotation)
    if is_dataclass(annotation) and isinstance(value, dict):
        return annotation(**{
            field.name: _decode(value[field.name], field.type) for field in fields(annotation)
        })
    if origin is tuple and isinstance(value, list):
        element, *remaining = get_args(annotation)
        if remaining == [Ellipsis]:
            return tuple(_decode(item, element) for item in value)
        types = (element, *remaining)
        if len(value) == len(types):
            return tuple(_decode(item, kind) for item, kind in zip(value, types))
    if origin is UnionType:
        element, _ = get_args(annotation)
        return None if value is None else _decode(value, element)
    if annotation is float and type(value) in (float, int) and abs(value) < 2 ** 31 and isfinite(value):
        return float(value)
    if type(value) is annotation and annotation in (bool, str):
        return value
    if annotation is int and type(value) is int and -(2 ** 31) <= value < 2 ** 31:
        return value
    raise ValueError


def _validate_edits(edits: EditSettings) -> None:
    left, top, right, bottom = edits.crop
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError
    if edits.crop_ratio is not None and tuple(sorted(edits.crop_ratio, reverse=True)) not in CROP_RATIOS:
        raise ValueError
    if not 0 <= edits.rotation < 4 or abs(edits.rotation_angle) > 360:
        raise ValueError
    if not all(mask.is_valid() for mask in edits.local_masks):
        raise ValueError
    if not all(stroke.is_valid() for stroke in edits.repair_strokes):
        raise ValueError
    if edits.cutout.color is not None and not all(0 <= channel <= 255 for channel in edits.cutout.color):
        raise ValueError
    if abs(edits.cutout.edge_shift) > EDGE_SHIFT_LIMIT or not 0 <= edits.cutout.feather <= FEATHER_LIMIT:
        raise ValueError
    if edits.cutout.matte_png:
        decode_matte(edits.cutout.matte_png)
    if not -100 <= edits.tone.vibrance <= 100:
        raise ValueError
    if len(edits.tone.channel_curves) != 3 or len(edits.tone.hsl) != len(HUE_BANDS):
        raise ValueError
    for curve in (edits.tone.curve, *edits.tone.channel_curves):
        if len(curve) != len(CURVE_X) or not all(0 <= level <= 255 for level in curve):
            raise ValueError
    for layer in edits.texts:
        if layer.style.alignment not in ("left", "center", "right"):
            raise ValueError
        if layer.custom_position is not None and not all(0 <= point <= 1 for point in layer.custom_position):
            raise ValueError
