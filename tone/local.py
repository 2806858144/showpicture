from dataclasses import dataclass

import numpy as np

from .adjustments import ToneSettings, apply_tone


MASK_NAMES = {"radial": "径向蒙版", "linear": "线性渐变"}
MIN_MASK_EXTENT = 0.015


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

    def is_valid(self) -> bool:
        if self.kind not in MASK_NAMES or not all(0 <= value <= 1 for value in self.center):
            return False
        if not 0 <= self.feather <= 100 or not all(
            -100 <= value <= 100 for value in (self.exposure, self.temperature, self.saturation)
        ):
            return False
        if self.kind == "radial":
            return all(MIN_MASK_EXTENT <= radius <= 1 for radius in self.extent)
        return max(abs(value) for value in self.extent) >= MIN_MASK_EXTENT and all(
            abs(vector) <= min(center, 1 - center) + 1e-9
            for center, vector in zip(self.center, self.extent)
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


def apply_local_tone(image: np.ndarray, masks: tuple[LocalMask, ...], frame_size: tuple[int, int]) -> np.ndarray:
    active = [mask for mask in masks if mask.exposure or mask.temperature or mask.saturation]
    if not active:
        return image
    result = image.copy()
    height, width = result.shape[:2]
    aspect = frame_size[0] / frame_size[1]
    # Process strips to bound temporary arrays when exporting a large image.
    tile_height = max(1, min(128, 262144 // width))
    for mask in active:
        tone = ToneSettings(exposure=mask.exposure, temperature=mask.temperature, saturation=mask.saturation)
        for top in range(0, height, tile_height):
            bottom = min(top + tile_height, height)
            alpha = mask_weights(mask, width, height, aspect, top, bottom)[..., None]
            if not alpha.any():
                continue
            strip = result[top:bottom]
            adjusted = apply_tone(strip, tone).astype(np.float32)
            strip[:] = np.rint(strip + (adjusted - strip) * alpha).astype(np.uint8)
    return result
