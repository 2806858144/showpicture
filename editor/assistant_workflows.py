"""Local, cancellable candidate edits. No document writes happen on the worker."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt

from tone.local import LocalMask, MIN_MASK_EXTENT
from filters.presets import FilterSettings, IMAGE_PRESETS
from cutout.matte import CutoutStage, decode_matte, encode_alpha, estimate_matte
from fileio.images import to_qimage
from geometry.operations import CROP_RATIOS, Corrections, crop_bounds, crop_to_box, rotate_right_angles
from .pipeline import output_size, quarter_turn, render_image
from .worker import brightness_histogram


RATIOS = {f"{w}:{h}": (w, h) for ratio in CROP_RATIOS for w, h in (ratio, ratio[::-1])}


def composition_schema():
    return {"type": "object", "minProperties": 1, "additionalProperties": False, "properties": {
        "turn": {"type": "string", "enum": ["left", "right"]},
        "flip": {"type": "string", "enum": ["horizontal", "vertical"]},
        "center_crop": {"type": "string", "enum": list(RATIOS)},
        "crop_anchor": {"type": "string", "enum": ["center", "subject", "face"]},
        "straighten_degrees": {"type": "number", "minimum": -45, "maximum": 45},
    }}


def valid_composition(changes):
    properties = composition_schema()["properties"]
    if "crop_anchor" in changes and "center_crop" not in changes:
        return False
    return bool(changes) and all((type(value) in (int, float) and -45 <= value <= 45)
        if key == "straighten_degrees" else key in properties and value in properties[key]["enum"]
        for key, value in changes.items())


def crop_focus(original, target, anchor, analysis, has_alpha, allow_download, stopped, report):
    if anchor == "center":
        return .5, .5
    if anchor == "face":
        source_space = replace(target, geometry=Corrections(), rotation_angle=0)
        boxes = analysis.for_frame(source_space, 1, 1)
        if not len(boxes):
            raise ValueError("未检测到人脸")
        low = boxes[:, :2].min(axis=0)
        high = (boxes[:, :2] + boxes[:, 2:4]).max(axis=0)
        return (low + high) / 2
    stored = target.cutout.matte_png or next((m.subject_png for m in target.local_masks if m.kind == "subject"), "")
    if stored:
        alpha = decode_matte(stored)[..., 3]
    elif has_alpha:
        alpha = original[..., 3]
    else:
        alpha = decode_matte(prepare_matte(original, stopped, allow_download, report))[..., 3]
    region = crop_to_box(rotate_right_angles(alpha, target.rotation), target.crop)
    ys, xs = np.where(region >= 128)
    if not len(xs):
        raise ValueError("当前裁剪范围内没有主体。")
    return (xs.min() + xs.max() + 1) / (2 * region.shape[1]), (ys.min() + ys.max() + 1) / (2 * region.shape[0])


def composition_target(original, edits, changes, analysis, has_alpha, allow_download, stopped, report):
    target = edits
    if "turn" in changes:
        target = quarter_turn(target, 1 if changes["turn"] == "right" else -1)
    if "flip" in changes:
        key = "mirror_x" if changes["flip"] == "horizontal" else "mirror_y"
        target = replace(target, geometry=replace(target.geometry, **{key: not getattr(target.geometry, key)}))
    h, w = original.shape[:2]
    if "center_crop" in changes:
        rw, rh = RATIOS[changes["center_crop"]]
        fw, fh = (h, w) if target.rotation % 2 else (w, h)
        l, t, r, b = target.crop
        width, height = (r - l) * fw, (b - t) * fh
        half_w = min(width, height * rw / rh) / (2 * fw)
        half_h = min(height, width * rh / rw) / (2 * fh)
        x, y = crop_focus(original, target, changes.get("crop_anchor", "center"), analysis, has_alpha,
                          allow_download, stopped, report)
        cx = np.clip(l + x * (r - l), l + half_w, r - half_w)
        cy = np.clip(t + y * (b - t), t + half_h, b - half_h)
        box = (max(l, cx - half_w), max(t, cy - half_h), min(r, cx + half_w), min(b, cy + half_h))
        target = replace(target, crop=box, crop_ratio=(rw, rh))
    if "straighten_degrees" in changes:
        target = replace(target, rotation_angle=round(changes["straighten_degrees"], 1), crop_rotation_corners=True)
    return target


def composition_preview(original, edits, analysis, changes, has_alpha, allow_download, stopped, report):
    target = composition_target(original, edits, changes, analysis, has_alpha, allow_download, stopped, report)
    h, w = original.shape[:2]
    width, height = output_size(w, h, target)
    return [(f"{width} × {height}", target, candidate_thumbnail(original, target, analysis))]


def candidate_thumbnail(original, target, analysis):
    image, _ = render_image(original, target, preview=True, face_analysis=analysis)
    return to_qimage(image).scaled(384, 240, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)


def prepare_matte(original, stopped, allow_download, report):
    def stage(value):
        if stopped.is_set():
            raise InterruptedError
        if value is CutoutStage.DOWNLOAD_MODEL and not allow_download:
            raise ValueError("模型缓存已改变，请重新发送。")
        report(value.value)

    return estimate_matte(original, stage)


def subject_adjustment(original, edits, changes, has_alpha, allow_download, stopped, report):
    background = changes["region"] == "background"
    if background and (edits.cutout.matte_png or has_alpha):
        raise ValueError("当前背景已透明或已替换，请使用换底工具调整背景色。")
    # Reuse an existing source-anchored silhouette even after cropping or rotating.
    stored = next((mask.subject_png for mask in reversed(edits.local_masks) if mask.kind == "subject"), "")
    if not stored:
        if edits.cutout.matte_png:
            alpha = decode_matte(edits.cutout.matte_png)[..., 3]
        elif has_alpha:
            alpha = original[..., 3]
        else:
            alpha = decode_matte(prepare_matte(original, stopped, allow_download, report))[..., 3]
        stored = encode_alpha(alpha)
    mask = LocalMask(kind="subject", inverted=background, subject_png=stored, feather=0, **changes["adjustments"])
    return replace(edits, local_masks=(*edits.local_masks, mask)), "已创建主体轮廓蒙版并应用局部调色。", {}


def id_photo_preview(original, edits, analysis, changes, has_alpha, allow_download, stopped, report):
    # Locate the face in crop space, before perspective and mirror transforms.
    if edits.rotation_angle:
        raise ValueError("请先将自由旋转调回 0°，再制作证件照。")
    crop_space = replace(edits, geometry=Corrections())
    faces = analysis.for_frame(crop_space, 1, 1)
    if len(faces) != 1:
        raise ValueError("制作证件照需要画面中有一张可检测的人脸。")
    x, y, fw, fh = map(float, faces[0][:4])
    h, w = original.shape[:2]
    if edits.rotation % 2:
        w, h = h, w
    left, top, right, bottom = crop_bounds(w, h, edits.crop)
    width, height = right - left, bottom - top
    units = min(width // 5, height // 7, max(1, round(max(fh * height * 2.35 / 7, fw * width * 1.8 / 5))))
    if not units:
        raise ValueError("当前画幅太小，无法裁成 5:7。")
    cw, ch = 5 * units, 7 * units
    cx, cy = left + (x + fw / 2) * width, top + (y + fh / 2) * height
    x0 = min(right - cw, max(left, round(cx - cw / 2)))
    y0 = min(bottom - ch, max(top, round(cy - ch * .49)))
    crop = (x0 / w, y0 / h, (x0 + cw) / w, (y0 + ch) / h)
    cutout = edits.cutout
    if not has_alpha and not cutout.matte_png:
        cutout = replace(cutout, matte_png=prepare_matte(original, stopped, allow_download, report))
    if stopped.is_set():
        raise InterruptedError
    color = tuple(bytes.fromhex(changes["color"][1:]))
    target = replace(edits, crop=crop, crop_ratio=(5, 7), cutout=replace(cutout, color=color),
                     beauty=changes.get("beauty", edits.beauty))
    if exposure := changes.get("face_exposure"):
        target, _, _ = face_adjustment(target, analysis, exposure)
        if len(target.local_masks) == len(edits.local_masks):
            raise ValueError("裁剪后无法定位单张人脸，请调整构图后重试。")
    report("正在生成候选预览…")
    return [(f"{cw} × {ch}", target, candidate_thumbnail(original, target, analysis))]


def filter_previews(original, edits, analysis, preset_ids, stopped):
    def render_preset(preset_id):
        if stopped.is_set():
            raise InterruptedError
        target = replace(edits, image_filter=FilterSettings(preset_id))
        return IMAGE_PRESETS[preset_id].name, target, candidate_thumbnail(original, target, analysis)

    with ThreadPoolExecutor(max_workers=min(3, len(preset_ids))) as pool:
        return list(pool.map(render_preset, preset_ids))


def face_adjustment(edits, analysis, strength, index=None):
    boxes = sorted(analysis.for_frame(edits, 1, 1), key=lambda b: (b[0] + b[2]/2, b[1]))
    if index is not None:
        if not 1 <= index <= len(boxes):
            raise ValueError("指定的人脸序号不存在。")
        boxes = boxes[index-1:index]
    if len(boxes) != 1:
        reason = "未检测到人脸" if not len(boxes) else "检测到多张人脸，请先手动选择需要提亮的区域。"
        return edits, reason, {}
    x, y, w, h = boxes[0][:4]
    center = tuple(float(np.clip(v, 0, 1)) for v in (x + w / 2, y + h / 2))
    extent = tuple(float(np.clip(v, MIN_MASK_EXTENT, 1)) for v in (w * .57, h * .60))
    mask = LocalMask(center=center, extent=extent, feather=65, exposure=strength)
    return replace(edits, local_masks=(*edits.local_masks, mask)), "已创建柔边径向蒙版，局部曝光 +{value}。", {"value": strength}


def recover_shadows(original, edits, analysis, strength, stopped, report):
    def measure(candidate):
        frame, _ = render_image(original, candidate, preview=True, include_overlays=False, face_analysis=analysis)
        bins = brightness_histogram(frame)
        count = bins.sum()
        if not count:
            return None
        lower = np.minimum(np.cumsum(bins, dtype=float), count * .25)
        low_mean = np.dot(np.diff(lower, prepend=0), np.arange(256)) / lower[-1]
        return float(np.dot(bins, np.arange(256)) / count), float(bins[255] / count * 100), low_mean

    baseline = measure(edits)
    if baseline is None:
        return edits, "当前预览没有可测量的可见像素。", {}
    before_mean, before_white, low_mean = baseline
    for attempt in range(2):
        if stopped.is_set():
            break
        report("正在复查候选预览…" if not attempt else "正在降低曝光增量并复查…")
        tone = replace(edits.tone, shadows=min(100, edits.tone.shadows + strength),
                       exposure=min(100, edits.tone.exposure + (strength // 4 if not attempt else 0)))
        candidate = replace(edits, tone=tone)
        after_mean, after_white, new_low_mean = measure(candidate)
        if new_low_mean >= low_mean + 0.5 and after_mean > before_mean and after_white <= before_white + 0.1:
            return candidate, "平均亮度 {before} → {after}，纯白像素 {old_white}% → {new_white}%。", {
                "before": f"{before_mean:.1f}", "after": f"{after_mean:.1f}",
                "old_white": f"{before_white:.2f}", "new_white": f"{after_white:.2f}"}
    return edits, "在保护亮部的范围内未找到有效提亮方案，已保留原设置。", {}
