from dataclasses import dataclass, field

import numpy as np

from dehaze.dark_channel import remove_haze
from detail.filters import apply_detail
from geometry.operations import (
    Corrections, correct_geometry, crop_bounds, crop_to_box, resize_for_preview,
    rotate_image, rotate_right_angles, rotated_size,
)
from overlay.annotations import TextSettings, add_overlays
from portrait.beauty import beautify_faces
from tone.adjustments import ToneSettings, apply_tone


FULL_FRAME = (0.0, 0.0, 1.0, 1.0)


@dataclass(frozen=True)
class EditSettings:
    rotation: int = 0
    crop: tuple[float, float, float, float] = FULL_FRAME
    tone: ToneSettings = field(default_factory=ToneSettings)
    smooth: int = 0
    sharpen: int = 0
    dehaze: int = 0
    beauty: int = 0
    texts: tuple[TextSettings, ...] = ()
    watermark: TextSettings = field(default_factory=lambda: TextSettings(size=3, opacity=35))
    geometry: Corrections = field(default_factory=Corrections)
    rotation_angle: float = 0
    crop_rotation_corners: bool = False

    def annotations(self) -> tuple[TextSettings, ...]:
        return (*self.texts, self.watermark)


def output_size(width: int, height: int, edits: EditSettings) -> tuple[int, int]:
    if edits.rotation % 2:
        width, height = height, width
    x1, y1, x2, y2 = crop_bounds(width, height, edits.crop)
    return rotated_size(x2 - x1, y2 - y1, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def render_image(
    original: np.ndarray, edits: EditSettings, *, preview: bool, include_overlays: bool = True
) -> tuple[np.ndarray, int]:
    image = crop_to_box(rotate_right_angles(original, edits.rotation), edits.crop)
    max_edge = max(image.shape[:2])
    if preview:
        image = resize_for_preview(image)
    scale = max(image.shape[:2]) / max_edge

    image = correct_geometry(image, edits.geometry)
    image = remove_haze(image, edits.dehaze)
    image = apply_tone(image, edits.tone)
    image = apply_detail(image, edits.smooth, edits.sharpen, scale)
    face_count = 0
    if edits.beauty:
        image, face_count = beautify_faces(image, edits.beauty)
    image = rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
    if include_overlays:
        image = add_overlays(image, *edits.annotations())
    return image, face_count
