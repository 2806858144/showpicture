from dataclasses import dataclass, field

import numpy as np

from dehaze.dark_channel import remove_haze
from detail.filters import apply_detail
from geometry.operations import Corrections, correct_geometry, crop_to_box, resize_for_preview, rotate_right_angles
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
    text: TextSettings = field(default_factory=TextSettings)
    watermark: TextSettings = field(default_factory=lambda: TextSettings(size=3, opacity=35))
    geometry: Corrections = field(default_factory=Corrections)


def render_image(
    original: np.ndarray, edits: EditSettings, *, preview: bool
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
    return add_overlays(image, edits.text, edits.watermark), face_count
