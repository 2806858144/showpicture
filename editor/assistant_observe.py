from math import ceil, floor

import cv2
import numpy as np
from PySide6.QtCore import Qt

from fileio.images import to_array
from tone.local import mask_weights


def preview_statistics(editor, edits):
    face_boxes = editor.face_analysis.cached_boxes(edits)
    stats = {"face_boxes_xywh_normalized": None if face_boxes is None else face_boxes.round(4).tolist(),
             "source_has_transparency": editor.source_has_alpha}
    if editor.preview_pending or editor.preview_error:
        stats["status"] = "pending" if editor.preview_pending else "failed"
        return stats
    sample = editor.edited_preview.scaled(192, 192, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)
    pixels = to_array(sample)
    rgb = pixels[..., :3]
    rgb = rgb[pixels[..., 3] > 0] if pixels.shape[2] == 4 else rgb.reshape(-1, 3)
    if not len(rgb):
        stats["status"] = "no_visible_pixels"
        return stats
    saturation = cv2.cvtColor(rgb[:, None, :], cv2.COLOR_RGB2HSV)[:, 0, 1] / 255
    stats.update(status="ready", mean_rgb_0_255=rgb.mean(axis=0).round(1).tolist(),
                 saturation_percentiles_10_50_90=np.percentile(saturation, [10, 50, 90]).round(3).tolist())
    return stats


def region_preview(image, region, boxes, mask, *, project=None, face_index=None):
    if region == "full":
        return image
    w, h = image.width(), image.height()
    if region == "face":
        if boxes is not None and face_index is not None:
            if not 1<=face_index<=len(boxes):
                return None
            boxes = sorted(boxes,key=lambda b:(b[0]+b[2]/2,b[1]))[face_index-1:face_index]
        if boxes is None or len(boxes) != 1:
            return None
        x, y, width, height = boxes[0]
        bounds = x, y, x + width, y + height
    else:
        if mask is None or not mask.visible:
            return None
        weights = project(w, h) / 255 if mask.kind in ("subject", "sky") else mask_weights(mask, w, h, w / h)
        ys, xs = np.where(weights >= .5)
        if not len(xs):
            return None
        return image.copy(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))
    l, t, r, b = bounds
    left, top = max(0, floor(l * w)), max(0, floor(t * h))
    right, bottom = min(w, ceil(r * w)), min(h, ceil(b * h))
    return image.copy(left, top, right - left, bottom - top) if right > left and bottom > top else None
