from dataclasses import dataclass

import numpy as np

from .adjustments import ToneSettings, apply_tone
from cutout.matte import decode_matte


MASK_NAMES = {"radial": "径向蒙版", "linear": "线性渐变", "subject": "主体轮廓蒙版", "sky": "天空蒙版"}
MIN_MASK_EXTENT = 0.015
LOCAL_TONE_FIELDS = ("exposure", "contrast", "highlights", "shadows", "temperature", "saturation")


@dataclass(frozen=True)
class LocalMask:
    kind: str = "radial"
    center: tuple[float, float] = (0.5, 0.5)
    # Ellipse radii, or the vector from the gradient midpoint toward its low-weight end.
    extent: tuple[float, float] = (0.22, 0.28)
    feather: int = 60
    inverted: bool = False
    exposure: int = 0
    temperature: int = 0
    saturation: int = 0
    visible: bool = True
    contrast: int = 0
    highlights: int = 0
    shadows: int = 0
    subject_png: str = ""

    def is_valid(self) -> bool:
        if self.kind not in MASK_NAMES or not all(0 <= value <= 1 for value in self.center):
            return False
        if not 0 <= self.feather <= 100 or not all(
            -100 <= getattr(self, field) <= 100 for field in LOCAL_TONE_FIELDS
        ):
            return False
        if self.kind in ("subject", "sky"):
            return bool(self.subject_png) and decode_matte(self.subject_png).size > 0
        if self.subject_png:
            return False
        if self.kind == "radial":
            return all(MIN_MASK_EXTENT <= radius <= 1 for radius in self.extent)
        return max(abs(value) for value in self.extent) >= MIN_MASK_EXTENT and all(
            abs(vector) <= min(center, 1 - center) + 1e-9
            for center, vector in zip(self.center, self.extent)
        )


MASK_PRESETS = (
    ("中心聚焦 / 暗角", LocalMask(extent=(0.53, 0.55), feather=82, inverted=True, exposure=-27)),
    ("天空压暗", LocalMask(kind="linear", center=(0.5, 0.22), extent=(0.0, 0.20),
                        feather=88, exposure=-30, temperature=-10)),
    ("主体提亮", LocalMask(extent=(0.30, 0.40), feather=76, exposure=26)),
)


def mask_weights(mask: LocalMask, width: int, height: int, aspect: float,
                 top: int = 0, bottom: int | None = None,
                 left: int = 0, right: int | None = None) -> np.ndarray:
    x = (np.arange(left, width if right is None else right, dtype=np.float32) + 0.5) / width - mask.center[0]
    y = ((np.arange(top, height if bottom is None else bottom, dtype=np.float32) + 0.5)
         / height - mask.center[1])[:, None]
    dx, dy = mask.extent
    feather = mask.feather / 100
    if mask.kind == "radial":
        distance = np.hypot(x / dx, y / dy)
        weight = (1 - distance) / feather if feather else (distance <= 1).astype(np.float32)
    else:
        aspect_squared = aspect ** 2
        projection = (x * (dx * aspect_squared) + y * dy) / (dx ** 2 * aspect_squared + dy ** 2)
        weight = (feather - projection) / (2 * feather) if feather else (projection <= 0).astype(np.float32)
    np.clip(weight, 0, 1, out=weight)
    smooth = 3 - 2 * weight
    smooth *= weight
    smooth *= weight
    if mask.inverted:
        smooth = 1 - smooth
    return smooth


def _radial_bounds(mask: LocalMask, width: int, height: int) -> tuple[int, int, int, int]:
    cx, cy = mask.center
    dx, dy = mask.extent
    left = max(0, int(np.floor((cx - dx) * width)) - 1)
    right = min(width, int(np.ceil((cx + dx) * width)) + 1)
    top = max(0, int(np.floor((cy - dy) * height)) - 1)
    bottom = min(height, int(np.ceil((cy + dy) * height)) + 1)
    return left, top, right, bottom


def apply_local_tone(image: np.ndarray, masks: tuple[LocalMask, ...], frame_size: tuple[int, int],
                     *, project_subject=None) -> np.ndarray:
    active = [mask for mask in masks if mask.visible and any(getattr(mask, field) for field in LOCAL_TONE_FIELDS)]
    if not active:
        return image
    result = image.copy()
    height, width = result.shape[:2]
    aspect = frame_size[0] / frame_size[1]
    # Process strips to bound temporary arrays when exporting a large image.
    tile_height = max(1, min(128, 262144 // width))
    for mask in active:
        tone = ToneSettings(**{field: getattr(mask, field) for field in LOCAL_TONE_FIELDS})
        subject = project_subject(mask, width, height) if mask.kind in ("subject", "sky") else None
        if subject is None and mask.kind == "radial" and not mask.inverted:
            col_start, row_start, col_end, row_end = _radial_bounds(mask, width, height)
            if col_start >= col_end or row_start >= row_end:
                continue
        else:
            col_start, row_start, col_end, row_end = 0, 0, width, height
        for top in range(row_start, row_end, tile_height):
            bottom = min(top + tile_height, row_end)
            if subject is None:
                weights = mask_weights(mask, width, height, aspect, top, bottom, col_start, col_end)
            else:
                weights = subject[top:bottom, col_start:col_end].astype(np.float32) * np.float32(1.0 / 255.0)
            col_mask = weights.any(axis=0)
            if not col_mask.any():
                continue
            nonzero_cols = np.flatnonzero(col_mask)
            c0 = int(nonzero_cols[0])
            c1 = int(nonzero_cols[-1]) + 1
            alpha = weights[:, c0:c1, None]
            roi = result[top:bottom, col_start + c0:col_start + c1]
            adjusted = apply_tone(roi, tone).astype(np.float32)
            adjusted -= roi
            adjusted *= alpha
            adjusted += roi
            np.rint(adjusted, out=adjusted)
            roi[:] = adjusted.astype(np.uint8)
    return result
