from dataclasses import dataclass, field
from threading import Lock

import numpy as np

from dehaze.dark_channel import remove_haze
from detail.filters import apply_detail, reduce_noise
from filters.presets import FACE_PRESETS, FilterSettings, apply_image_filter
from geometry.operations import (
    Corrections, correct_geometry, crop_bounds, crop_to_box, resize_for_preview,
    rotate_image, rotate_right_angles, rotated_size,
)
from overlay.annotations import TextSettings, add_overlays
from portrait.beauty import DETECTION_MAX_EDGE, beautify_faces, detect_faces, scale_faces
from tone.adjustments import ToneSettings, apply_tone
from tone.local import LocalMask, apply_local_tone
from .preview_cache import PreviewCache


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
    geometry: Corrections = field(default_factory=Corrections)
    rotation_angle: float = 0
    crop_rotation_corners: bool = False
    image_filter: FilterSettings = field(default_factory=FilterSettings)
    face_filter: FilterSettings = field(default_factory=FilterSettings)
    denoise: int = 0
    local_masks: tuple[LocalMask, ...] = ()

    def uses_face_filter(self) -> bool:
        return bool(self.face_filter.strength and self.face_filter.preset_id in FACE_PRESETS)

    def composition_key(self) -> tuple:
        return self.rotation, self.crop, self.geometry, self.rotation_angle, self.crop_rotation_corners


class FaceAnalysis:
    def __init__(self, original: np.ndarray):
        self.original = original
        self.lock = Lock()
        self.geometry_key = None
        self.faces = np.empty((0, 15), dtype=np.float32)

    def for_frame(self, edits: EditSettings, width: int, height: int) -> np.ndarray:
        key = edits.composition_key()
        with self.lock:
            if key != self.geometry_key:
                # Analyze the same corrected source regardless of preview size or color edits.
                source = crop_to_box(rotate_right_angles(self.original, edits.rotation), edits.crop)
                source = correct_geometry(resize_for_preview(source, DETECTION_MAX_EDGE), edits.geometry)
                source = rotate_image(source, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
                self.faces = scale_faces(detect_faces(source), 1 / source.shape[1], 1 / source.shape[0])
                self.geometry_key = key
            return scale_faces(self.faces, width, height)


def output_size(width: int, height: int, edits: EditSettings) -> tuple[int, int]:
    if edits.rotation % 2:
        width, height = height, width
    x1, y1, x2, y2 = crop_bounds(width, height, edits.crop)
    return rotated_size(x2 - x1, y2 - y1, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def _compose_image(
    original: np.ndarray, edits: EditSettings, preview: bool, *, max_preview_edge: int = 1200,
) -> tuple[np.ndarray, float]:
    image = crop_to_box(rotate_right_angles(original, edits.rotation), edits.crop)
    max_edge = max(image.shape[:2])
    if preview:
        image = resize_for_preview(image, max_preview_edge)
    scale = max(image.shape[:2]) / max_edge
    return correct_geometry(image, edits.geometry), scale


def color_analysis_image(original: np.ndarray, edits: EditSettings) -> np.ndarray:
    image, _ = _compose_image(original, edits, preview=True, max_preview_edge=800)
    return image


def render_composition(original: np.ndarray, edits: EditSettings, *, preview: bool) -> np.ndarray:
    image, _ = _compose_image(original, edits, preview)
    return rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def _prepare_image(
    original: np.ndarray, edits: EditSettings, preview: bool, cache: PreviewCache | None,
) -> tuple[np.ndarray, float]:
    composed = denoised = dehazed = None
    scale = 1.0
    if cache is not None:
        if cache.original is not original or cache.preview != preview:
            raise ValueError("预览缓存与当前图片或分辨率不匹配。")
        key = ((edits.rotation, edits.crop, edits.geometry), edits.denoise, edits.dehaze)
        (composed, denoised, dehazed), scale = cache.reuse(key)
    if dehazed is not None:
        return dehazed, scale
    if denoised is None:
        if composed is None:
            composed, scale = _compose_image(original, edits, preview)
        denoised = reduce_noise(composed, edits.denoise, scale)
    dehazed = remove_haze(denoised, edits.dehaze)
    if cache is not None:
        cache.remember((composed, denoised, dehazed), scale)
    return dehazed, scale


def render_image(
    original: np.ndarray, edits: EditSettings, *, preview: bool, include_overlays: bool = True,
    face_analysis: FaceAnalysis | None = None, preview_cache: PreviewCache | None = None,
) -> tuple[np.ndarray, int]:
    image, scale = _prepare_image(original, edits, preview, preview_cache)
    image = apply_tone(image, edits.tone)
    image = apply_image_filter(image, edits.image_filter)
    image = apply_detail(image, edits.smooth, edits.sharpen, scale)
    image = rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
    face_count = 0
    if edits.beauty or edits.uses_face_filter():
        if face_analysis is None:
            face_analysis = FaceAnalysis(original)
        height, width = image.shape[:2]
        faces = face_analysis.for_frame(edits, width, height)
        image, face_count = beautify_faces(image, edits.beauty, faces, face_filter=edits.face_filter)
    if edits.local_masks:
        height, width = original.shape[:2]
        image = apply_local_tone(image, edits.local_masks, output_size(width, height, edits))
    if include_overlays:
        image = add_overlays(image, *edits.texts)
    return image, face_count
