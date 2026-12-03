from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import cv2
import numpy as np
from PySide6.QtCore import QRectF

from cutout.matte import CutoutSettings, encode_alpha
from fileio.images import rgb_on_white
from overlay.annotations import TextSettings, TextStyle, annotation_layout
from tone.local import LocalMask
from tone.sky import sky_alpha
from .assistant_color import color_recipe
from .assistant_workflows import (
    candidate_thumbnail,
    composition_target,
    face_adjustment,
    id_photo_preview,
    prepare_matte,
    recover_shadows,
    subject_adjustment,
)
from .i18n import tr
from .pipeline import ColorAnalysis, render_image


STEP_LABELS = {
    "apply": "全局调色",
    "apply_named_look": "自定义调色风格",
    "color_recipe": "调色方案",
    "brighten_face": "人脸提亮",
    "background": "抠图换底",
    "preview_composition": "构图",
    "subject_adjustment": "局部调色",
    "preview_id_photo": "证件照构图",
    "recover_shadows": "暗部复查",
    "add_text": "文字排版",
    "sky_adjustment": "天空调色",
}
POSITIONS = {
    "top_left": "左上",
    "top_right": "右上",
    "bottom_left": "左下",
    "bottom_right": "右下",
    "center": "居中",
}


def verify_skin(original, before, target, analysis):
    if target.beauty <= before.beauty:
        return target, None
    baseline, _ = render_image(
        original, replace(target, beauty=before.beauty), preview=True, face_analysis=analysis
    )
    h, w = baseline.shape[:2]
    boxes = analysis.for_frame(target, w, h)
    if not len(boxes):
        raise ValueError("未检测到人脸")

    def energy(image):
        gray = cv2.cvtColor(rgb_on_white(image), cv2.COLOR_RGB2GRAY)
        result = []
        for x, y, bw, bh in boxes[:, :4]:
            region = gray[
                max(0, int(y + bh * 0.45)) : min(h, int(y + bh * 0.8)),
                max(0, int(x + bw * 0.15)) : min(w, int(x + bw * 0.85)),
            ]
            if min(region.shape, default=0) >= 6:
                result.append(float(cv2.Laplacian(region, cv2.CV_32F).var()))
        return result

    ref = energy(baseline)
    for _ in range(2):
        image, _ = render_image(original, target, preview=True, face_analysis=analysis)
        ratios = [v / r for v, r in zip(energy(image), ref) if r >= 4]
        if not ratios or min(ratios) >= 0.45:
            return target, tr("已检查脸部纹理")
        target = replace(target, beauty=(target.beauty + before.beauty) // 2)
    return replace(target, beauty=before.beauty), tr("纹理损失偏高，已保留原磨皮强度")


def place_text(original, edits, analysis, args):
    pixels, _ = render_image(original, edits, preview=True, face_analysis=analysis)
    rgb = rgb_on_white(pixels).astype(np.float32) / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    gray = linear @ np.float32([0.2126, 0.7152, 0.0722])
    h, w = gray.shape
    faces = [
        QRectF(float(x * w), float(y * h), float(bw * w), float(bh * h))
        for x, y, bw, bh in analysis.for_frame(edits, 1, 1)[:, :4]
    ]
    occupied = [annotation_layout(t, w, h)[2] for t in edits.texts if t.visible and t.content.strip()]
    preferred = POSITIONS.get(args.get("position"))
    candidates = []
    locations = [(p, None) for p in ((preferred,) if preferred else ("右下", "左下", "右上", "左上", "居中"))]
    if not preferred:
        locations.extend(("自定义", (x, y)) for x in (0.03, 0.5, 0.97) for y in (0.03, 0.25, 0.5, 0.75, 0.97))
    for position, point in locations:
        layer = TextSettings(
            content=args["text"], size=args.get("size", 5), position=position, custom_position=point
        )
        box = annotation_layout(layer, w, h)[2]
        patch = gray[
            max(0, int(box.top())) : max(1, int(np.ceil(box.bottom()))),
            max(0, int(box.left())) : max(1, int(np.ceil(box.right()))),
        ]
        if box.width() > w or box.height() > h or not patch.size:
            continue
        low, high = np.percentile(patch, [10, 90])
        dark_contrast = (low + 0.05) / 0.05
        light_contrast = 1.05 / (high + 0.05)
        contrast = max(light_contrast, dark_contrast)
        white = light_contrast >= dark_contrast
        color = "#ffffff" if white else "#000000"
        backdrop = ("#000000" if white else "#ffffff") if contrast < 4.5 else ""
        layer = replace(layer, color=color, style=TextStyle(background=backdrop))
        final_box = annotation_layout(layer, w, h)[2]
        overlap = sum(
            r.width() * r.height()
            for r in (final_box.intersected(o) for o in faces + occupied)
            if not r.isEmpty()
        )
        candidates.append(((overlap, float(patch.std()), -contrast), layer))
    if not candidates:
        if not preferred and args.get("size", 5) > 2:
            return place_text(original, edits, analysis, {**args, "size": 2})
        raise ValueError("当前画幅无法放置文字。")
    score, best = min(candidates, key=lambda item: item[0])
    if not preferred and score[0] > 0:
        if args.get("size", 5) > 2:
            return place_text(original, edits, analysis, {**args, "size": 2})
        raise ValueError("没有找到避开人脸和已有文字的排版位置。")
    return replace(edits, texts=(*edits.texts, best))


def execute_steps(
    original,
    edits,
    analysis,
    steps,
    has_alpha,
    allow_download,
    stopped,
    report,
    saved_styles,
    allow_sky_download,
):
    target = edits
    labels = []
    for i, step in enumerate(steps, 1):
        if stopped.is_set():
            raise InterruptedError
        op, args = step["action"], step["changes"]
        label = tr(STEP_LABELS[op])
        report(f"{i}/{len(steps)} · {label}")
        if op == "apply":
            detail = {k: v for k, v in args.items() if hasattr(target, k)}
            tone = {k: v for k, v in args.items() if k not in detail}
            target = replace(target, tone=replace(target.tone, **tone), **detail)
        elif op == "apply_named_look":
            style = saved_styles.get(args["name"])
            if style is None:
                raise ValueError("找不到这个自定义调色风格。")
            target = replace(target, tone=ColorAnalysis(original).fit(target, style))
        elif op == "color_recipe":
            target = color_recipe(original, target, args)
        elif op == "preview_composition":
            target = composition_target(
                original, target, args, analysis, has_alpha, allow_download, stopped, report
            )
        elif op == "preview_id_photo":
            target = id_photo_preview(
                original, target, analysis, args, has_alpha, allow_download, stopped, report
            )[0][1]
        elif op == "add_text":
            target = place_text(original, target, analysis, args)
        elif op == "background":
            color = args["color"]
            cutout = target.cutout
            if color == "original":
                cutout = CutoutSettings()
            else:
                if not has_alpha and not cutout.matte_png:
                    cutout = replace(
                        cutout, matte_png=prepare_matte(original, stopped, allow_download, report)
                    )
                cutout = replace(
                    cutout, color=None if color == "transparent" else tuple(bytes.fromhex(color[1:]))
                )
            target = replace(target, cutout=cutout)
        elif op == "subject_adjustment":
            target, _, _ = subject_adjustment(
                original, target, args, has_alpha, allow_download, stopped, report
            )
        elif op == "sky_adjustment":
            encoded = next((m.subject_png for m in target.local_masks if m.kind == "sky"), "")
            encoded = encoded or encode_alpha(sky_alpha(original, allow_sky_download, stopped))
            mask = LocalMask(kind="sky", feather=0, subject_png=encoded, **args)
            target = replace(target, local_masks=(*target.local_masks, mask))
        elif op == "brighten_face":
            updated, reason, _ = face_adjustment(target, analysis, args["strength"], args.get("face_index"))
            if updated == target:
                raise ValueError(reason)
            target = updated
        elif op == "recover_shadows":
            target, reason, values = recover_shadows(
                original, target, analysis, args["strength"], stopped, report
            )
            label += " · " + tr(reason, **values)
        labels.append(label)
    if stopped.is_set():
        raise InterruptedError
    target, skin = verify_skin(original, edits, target, analysis)
    if skin:
        labels.append(skin)
    return target, labels


def sequence_choices(
    original,
    edits,
    analysis,
    choices,
    has_alpha,
    allow_download,
    stopped,
    report,
    saved_styles,
    allow_sky_download,
):
    def run(choice):
        target, labels = execute_steps(
            original,
            edits,
            analysis,
            choice["steps"],
            has_alpha,
            allow_download,
            stopped,
            report,
            saved_styles,
            allow_sky_download,
        )
        return choice["name"], target, candidate_thumbnail(original, target, analysis), labels

    if len(choices) == 1:
        return [run(choices[0])]
    with ThreadPoolExecutor(max_workers=min(3, len(choices))) as pool:
        return list(pool.map(run, choices))
