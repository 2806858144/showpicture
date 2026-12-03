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
                 top: int = 0, bottom: int | None = None) -> np.ndarray:
    x = (np.arange(width, dtype=np.float32) + 0.5) / width - mask.center[0]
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
    weight = weight * weight * (3 - 2 * weight)
    return 1 - weight if mask.inverted else weight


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
        for top in range(0, height, tile_height):
            bottom = min(top + tile_height, height)
            if subject is None:
                weights = mask_weights(mask, width, height, aspect, top, bottom)
            else:
                weights = subject[top:bottom].astype(np.float32) / 255
            alpha = weights[..., None]
            if not alpha.any():
                continue
            strip = result[top:bottom]
            adjusted = apply_tone(strip, tone).astype(np.float32)
            strip[:] = np.rint(strip + (adjusted - strip) * alpha).astype(np.uint8)
    return result
