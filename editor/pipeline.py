from dataclasses import dataclass, field
from threading import Lock

import cv2
import numpy as np

from cutout.matte import CutoutSettings, apply_background, apply_matte
from dehaze.dark_channel import remove_haze
from detail.filters import apply_detail, reduce_noise
from detail.repair import RepairStroke, repair_spots
from fileio.images import rgb_on_white
from filters.presets import FACE_PRESETS, FilterSettings, apply_image_filter
from geometry.operations import (
    Corrections, correct_geometry, crop_bounds, crop_to_box, inverse_perspective, preview_size, resize_for_preview,
    rotate_image, rotate_right_angles, rotated_size, rotation_matrix,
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
    repair_strokes: tuple[RepairStroke, ...] = ()
    cutout: CutoutSettings = field(default_factory=CutoutSettings)
    crop_ratio: tuple[int, int] | None = None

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
                self.faces = scale_faces(detect_faces(rgb_on_white(source)), 1 / source.shape[1], 1 / source.shape[0])
                self.geometry_key = key
            return scale_faces(self.faces, width, height)


def output_size(width: int, height: int, edits: EditSettings) -> tuple[int, int]:
    if edits.rotation % 2:
        width, height = height, width
    x1, y1, x2, y2 = crop_bounds(width, height, edits.crop)
    return rotated_size(x2 - x1, y2 - y1, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def source_projection(width: int, height: int, edits: EditSettings, *, preview: bool) -> tuple[np.ndarray, np.ndarray]:
    """Map original pixel centers to the canvas raster and return its photo boundary."""
    quarter, (width, height) = rotation_matrix(width, height, edits.rotation * 90)
    left, top, right, bottom = crop_bounds(width, height, edits.crop)
    width, height = right - left, bottom - top
    geometry = edits.geometry
    crop = np.array([[1, 0, -left], [0, 1, -top], [0, 0, 1]])
    projection = crop @ np.vstack((quarter, (0, 0, 1)))
    if preview:
        preview_width, preview_height = preview_size(width, height)
        sx, sy = preview_width / width, preview_height / height
        # Resize maps pixel centers through the image edges rather than through the first pixel center.
        projection = np.array([[sx, 0, (sx - 1) / 2], [0, sy, (sy - 1) / 2], [0, 0, 1]]) @ projection
        width, height = preview_width, preview_height
    sx, sy = (-1 if geometry.mirror_x else 1), (-1 if geometry.mirror_y else 1)
    mirror = np.array([[sx, 0, width - 1 if sx < 0 else 0], [0, sy, height - 1 if sy < 0 else 0], [0, 0, 1]])
    projection = mirror @ projection
    inverse = inverse_perspective(width, height, geometry)
    if inverse is not None:
        projection = np.linalg.solve(inverse, projection)
    fine, _ = rotation_matrix(width, height, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
    corners = np.array([[-0.5, -0.5], [width - 0.5, -0.5], [width - 0.5, height - 0.5], [-0.5, height - 0.5]])
    return np.vstack((fine, (0, 0, 1))) @ projection, corners @ fine[:, :2].T + fine[:, 2]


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
    return rgb_on_white(image)


def render_composition(original: np.ndarray, edits: EditSettings, *, preview: bool) -> np.ndarray:
    image, _ = _compose_image(original, edits, preview)
    return rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def _rgb(image):
    return image[..., :3] if image.shape[2] == 4 else image


def _extend_colors(image, rgb):
    if image.shape[2] != 4:
        return rgb
    missing = image[..., 3] == 0
    if not missing.any() or missing.all():
        return rgb
    # Spatial filters need nearby colors even outside the visible silhouette.
    distances, labels = cv2.distanceTransformWithLabels(
        missing.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_5, labelType=cv2.DIST_LABEL_PIXEL,
    )
    del distances
    visible = ~missing
    palette = np.zeros((int(labels.max()) + 1, 3), dtype=np.uint8)
    palette[labels[visible]] = rgb[visible]
    return palette[labels]


def _merge_rgb(image, rgb, adjusted):
    if image.shape[2] == 3:
        return adjusted
    if adjusted is rgb:
        return image
    result = np.empty(image.shape, dtype=np.uint8)
    result[..., :3] = adjusted
    result[..., 3] = image[..., 3]
    return result


def _apply_rgb(image, transform, *args, extend=False):
    rgb = _rgb(image)
    source = _extend_colors(image, rgb) if extend else rgb
    return _merge_rgb(image, rgb, transform(source, *args))


def _prepare_image(
    original: np.ndarray, edits: EditSettings, preview: bool, cache: PreviewCache | None,
) -> tuple[np.ndarray, float]:
    composed = denoised = dehazed = None
    scale = 1.0
    if cache is not None:
        if cache.original is not original or cache.preview != preview:
            raise ValueError("预览缓存与当前图片或分辨率不匹配。")
        geometry = (edits.rotation, edits.crop, edits.geometry, edits.repair_strokes, edits.cutout.matte_png)
        key = (geometry, edits.denoise, edits.dehaze)
        (composed, denoised, dehazed), scale = cache.reuse(key)
    if dehazed is not None:
        return dehazed, scale
    if denoised is None:
        if composed is None:
            foreground = apply_matte(original, edits.cutout.matte_png)
            repaired = _apply_rgb(foreground, repair_spots, edits.repair_strokes, extend=bool(edits.repair_strokes))
            composed, scale = _compose_image(repaired, edits, preview)
        denoised = _apply_rgb(composed, reduce_noise, edits.denoise, scale, extend=bool(edits.denoise))
    dehazed = _apply_rgb(denoised, remove_haze, edits.dehaze, extend=bool(edits.dehaze and not edits.denoise))
    if cache is not None:
        cache.remember((composed, denoised, dehazed), scale)
    return dehazed, scale


def render_image(
    original: np.ndarray, edits: EditSettings, *, preview: bool, include_overlays: bool = True,
    face_analysis: FaceAnalysis | None = None, preview_cache: PreviewCache | None = None,
) -> tuple[np.ndarray, int]:
    image, scale = _prepare_image(original, edits, preview, preview_cache)
    rgb = _rgb(image)
    colors = _extend_colors(image, rgb) if edits.smooth or edits.sharpen else rgb
    colors = apply_tone(colors, edits.tone)
    colors = apply_image_filter(colors, edits.image_filter)
    colors = apply_detail(colors, edits.smooth, edits.sharpen, scale)
    image = _merge_rgb(image, rgb, colors)
    image = rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
    face_count = 0
    rgb = _rgb(image)
    colors = rgb
    if edits.beauty or edits.uses_face_filter():
        if face_analysis is None:
            face_analysis = FaceAnalysis(original)
        height, width = image.shape[:2]
        faces = face_analysis.for_frame(edits, width, height)
        if len(faces):
            colors = _extend_colors(image, rgb)
        colors, face_count = beautify_faces(colors, edits.beauty, faces, face_filter=edits.face_filter)
    if edits.local_masks:
        height, width = original.shape[:2]
        colors = apply_local_tone(colors, edits.local_masks, output_size(width, height, edits))
    image = _merge_rgb(image, rgb, colors)
    image = apply_background(image, edits.cutout.color)
    if include_overlays:
        image = add_overlays(image, *edits.texts)
    return image, face_count
