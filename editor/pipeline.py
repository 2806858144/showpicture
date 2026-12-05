from dataclasses import dataclass, field, replace
from threading import Lock

import cv2
import numpy as np

from cutout.matte import CutoutSettings, apply_background, apply_matte, apply_matte_cropped, decode_matte
from dehaze.dark_channel import blend_haze, dehaze_full, remove_haze
from detail.filters import apply_detail, reduce_noise
from detail.repair import RepairStroke, repair_spots
from fileio.images import rgb_on_white
from filters.presets import FACE_PRESETS, IMAGE_PRESETS, FilterSettings, apply_image_filter
from geometry.operations import (
    Corrections, correct_geometry, crop_bounds, crop_to_box, inverse_perspective, preview_size, resize_for_preview,
    rotate_image, rotate_right_angles, rotated_size, rotation_matrix,
)
from overlay.annotations import TextSettings, add_overlays
from portrait.beauty import DETECTION_MAX_EDGE, beautify_faces, detect_faces, scale_faces
from tone.adjustments import MIN_ANALYSIS_ALPHA, ToneSettings, apply_tone
from tone.local import LocalMask, apply_local_tone
from tone.styles import fit_style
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

    def color_analysis_key(self) -> tuple:
        return self.composition_key(), self.cutout.matte_key(), self.repair_strokes


def quarter_turn(edits, steps):
    left, top, right, bottom = edits.crop
    crop = ((1 - bottom, left, 1 - top, right) if steps == 1
            else (top, 1 - right, bottom, 1 - left))
    previous = edits.geometry
    geometry = replace(previous, mirror_x=previous.mirror_y, mirror_y=previous.mirror_x,
                       horizontal=-steps * previous.vertical, vertical=steps * previous.horizontal)
    return replace(edits, rotation=(edits.rotation + steps) % 4, crop=crop, geometry=geometry,
                   crop_ratio=edits.crop_ratio[::-1] if edits.crop_ratio else None)


class FaceAnalysis:
    def __init__(self, original: np.ndarray):
        self.original = original
        self.lock = Lock()
        self.geometry_key = None
        self.faces = np.empty((0, 15), dtype=np.float32)

    def cached_boxes(self, edits):
        if not self.lock.acquire(blocking=False):
            return None
        try:
            return self.faces[:, :4].copy() if self.geometry_key == edits.composition_key() else None
        finally:
            self.lock.release()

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


def source_projection(
    width: int, height: int, edits: EditSettings, *, preview: bool, max_preview_edge: int = 1200,
) -> tuple[np.ndarray, np.ndarray]:
    """Map original pixel centers to the canvas raster and return its photo boundary."""
    quarter, (width, height) = rotation_matrix(width, height, edits.rotation * 90)
    left, top, right, bottom = crop_bounds(width, height, edits.crop)
    width, height = right - left, bottom - top
    geometry = edits.geometry
    crop = np.array([[1, 0, -left], [0, 1, -top], [0, 0, 1]])
    projection = crop @ np.vstack((quarter, (0, 0, 1)))
    if preview:
        preview_width, preview_height = preview_size(width, height, max_preview_edge)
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


def project_subject_mask(mask, source_size, edits, width, height, *, preview=False, max_preview_edge: int = 1200):
    """Sample a source-anchored silhouette in the requested output coordinate system."""
    alpha = decode_matte(mask.subject_png)[..., 3]
    sw, sh = source_size
    mw, mh = alpha.shape[1], alpha.shape[0]
    projection, _ = source_projection(sw, sh, edits, preview=preview, max_preview_edge=max_preview_edge)
    fw, fh = (sh, sw) if edits.rotation % 2 else (sw, sh)
    l, t, r, b = crop_bounds(fw, fh, edits.crop)
    cw, ch = (preview_size(r-l, b-t, max_preview_edge) if preview else (r-l, b-t))
    ow, oh = rotated_size(cw, ch, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)

    def scale(x, y):
        return np.array([[x, 0, (x-1)/2], [0, y, (y-1)/2], [0, 0, 1]])

    matrix = scale(width/ow, height/oh) @ projection @ scale(sw/mw, sh/mh)
    result = cv2.warpPerspective(alpha, matrix, (width, height), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
    return 255 - result if mask.inverted else result


def color_analysis_image(original: np.ndarray, edits: EditSettings, *, source_cache=None) -> np.ndarray:
    # Analyze source colors before fine rotation adds padding. The picker projects back to this frame.
    source = source_cache.prepare(edits) if source_cache is not None else _repair_source(original, edits)
    return _compose_image(source, edits, preview=True, max_preview_edge=800)[0]


class ColorAnalysis:
    """Latest analysis frame for one open photo, used by a single worker at a time."""

    def __init__(self, original, source_cache=None):
        self.original = original
        self.source_cache = source_cache
        self._key = self._image = None
        self._legacy_key = self._legacy_image = None

    def image(self, edits):
        key = edits.color_analysis_key()
        if key != self._key:
            self._image = color_analysis_image(self.original, edits, source_cache=self.source_cache)
            self._key = key
        return self._image

    def legacy_image(self, edits):
        key = edits.rotation, edits.crop, edits.geometry
        if key != self._legacy_key:
            frame, _ = _compose_image(self.original, edits, preview=True, max_preview_edge=800)
            self._legacy_image = rgb_on_white(frame)
            self._legacy_key = key
        return self._legacy_image

    def fit(self, edits, style):
        return fit_style(self.image(edits), style, legacy_image=lambda: self.legacy_image(edits))


def white_balance_at(image: np.ndarray, edits: EditSettings, u: float, v: float) -> ToneSettings | None:
    h, w = image.shape[:2]
    matrix, (out_w, out_h) = rotation_matrix(w, h, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)
    point = np.array([u * out_w - 0.5, v * out_h - 0.5])
    source_x, source_y = matrix[:, :2].T @ (point - matrix[:, 2])
    x, y = round(source_x), round(source_y)
    if not (0 <= x < w and 0 <= y < h):
        return None
    sample = image[max(0, y - 2):y + 3, max(0, x - 2):x + 3]
    colors = sample[..., :3]
    if sample.shape[2] == 4:
        if image[y, x, 3] <= MIN_ANALYSIS_ALPHA:
            return None
        colors = colors[sample[..., 3] > MIN_ANALYSIS_ALPHA]
    r, g, b = colors.reshape(-1, 3).mean(axis=0) / 255
    tone = edits.tone
    gain = 2 ** (tone.exposure / 50 + tone.contrast / 75)
    return replace(tone, temperature=int(np.clip(round((b - r) * 200 * gain), -100, 100)),
                   tint=int(np.clip(round((g - (r + b) / 2) * 250 * gain), -100, 100)))


def render_composition(
    original: np.ndarray, edits: EditSettings, *, preview: bool, max_preview_edge: int = 1200,
) -> np.ndarray:
    image, _ = _compose_image(original, edits, preview, max_preview_edge=max_preview_edge)
    return rotate_image(image, edits.rotation_angle, crop_corners=edits.crop_rotation_corners)


def _rgb(image):
    return image[..., :3] if image.shape[2] == 4 else image


def _color_labels(image):
    if image.shape[2] != 4:
        return None
    missing = image[..., 3] == 0
    if not missing.any() or missing.all():
        return None
    # Spatial filters need nearby colors even outside the visible silhouette.
    distances, labels = cv2.distanceTransformWithLabels(
        missing.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_5, labelType=cv2.DIST_LABEL_PIXEL,
    )
    del distances
    return labels, ~missing


def _color_sources(image):
    mapping = _color_labels(image)
    if mapping is None:
        return None
    labels, visible = mapping
    palette = np.zeros((int(labels.max()) + 1, 2), dtype=np.int16)
    indices = labels[visible]
    y, x = np.nonzero(visible)
    palette[indices, 0] = x
    palette[indices, 1] = y
    return palette[labels]


def _extend_colors(image, rgb, cache=None, key=None, *, rotated=False):
    if image.shape[2] == 3:
        return rgb
    height, width = image.shape[:2]
    if cache is None or max(height, width) >= 32767 or height * width * 4 > cache.color_source_limit(rotated):
        mapping = _color_labels(image)
        if mapping is None:
            return rgb
        labels, visible = mapping
        palette = np.zeros((int(labels.max()) + 1, 3), dtype=np.uint8)
        palette[labels[visible]] = rgb[visible]
        return palette[labels]
    sources = cache.color_sources(key, rotated=rotated, build=lambda: _color_sources(image))
    return rgb if sources is None else cv2.remap(image, sources, None, cv2.INTER_NEAREST)[..., :3]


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


def _repair_source(original, edits):
    foreground = apply_matte(original, *edits.cutout.matte_key())
    return _apply_rgb(foreground, repair_spots, edits.repair_strokes, extend=bool(edits.repair_strokes))


class SourcePreparation:
    """Keep one source-sized result for incremental repair across preview sizes."""

    BYTE_LIMIT = 96 * 1024 ** 2

    def __init__(self, original):
        self.original = original
        self._lock = Lock()
        self._matte = None
        self._strokes = ()
        self._image = None

    def prepare(self, edits):
        matte, strokes = edits.cutout.matte_key(), edits.repair_strokes
        if not edits.cutout.matte_png and not strokes:
            return self.original
        with self._lock:
            image = self._image
            count = len(self._strokes)
            if image is not None and self._matte == matte and strokes[:count] == self._strokes:
                if len(strokes) == count:
                    return image
                # When the cached frame only has a matte, extend its edges on the first stroke.
                repaired = _apply_rgb(image, repair_spots, strokes[count:], extend=not count)
            else:
                self._image = None
                repaired = _repair_source(self.original, edits)
            if repaired.nbytes <= self.BYTE_LIMIT:
                repaired.setflags(write=False)
                self._matte, self._strokes, self._image = matte, strokes, repaired
            return repaired


def _prepare_base_frame(
    original: np.ndarray, edits: EditSettings, preview: bool, cache: PreviewCache | None,
    *, max_preview_edge: int = 1200,
) -> tuple[np.ndarray, float]:
    """旋转 90°、裁剪并缩放到预览尺寸；无修复笔迹的预览态延后抠图合成，避免大图 RGBA 往返缩放。"""
    deferred_matte = preview and bool(edits.cutout.matte_png) and not edits.repair_strokes
    base_key = (edits.rotation, edits.crop, edits.repair_strokes, () if deferred_matte else edits.cutout.matte_key())
    base = None
    scale = 1.0
    if cache is not None:
        base, scale = cache.reuse_base(base_key)
    if base is None:
        if deferred_matte:
            source = original
        elif cache is None:
            source = _repair_source(original, edits)
        else:
            if cache.source_cache is None:
                cache.source_cache = SourcePreparation(original)
            source = cache.source_cache.prepare(edits)
        cropped = crop_to_box(rotate_right_angles(source, edits.rotation), edits.crop)
        max_edge = max(cropped.shape[:2])
        base = resize_for_preview(cropped, max_preview_edge) if preview else cropped
        scale = max(base.shape[:2]) / max_edge
        if cache is not None:
            cache.remember_base(base_key, base, scale)
    if deferred_matte:
        base = apply_matte_cropped(base, *edits.cutout.matte_key(), rotation=edits.rotation, crop=edits.crop)
    return base, scale


def _prepare_image(
    original: np.ndarray, edits: EditSettings, preview: bool, cache: PreviewCache | None,
    *, max_preview_edge: int = 1200,
) -> tuple[np.ndarray, float]:
    composed = denoised = dehazed_full = None
    scale = 1.0
    if cache is not None:
        expected_edge = max_preview_edge if preview else None
        if cache.original is not original or cache.preview != preview or cache.max_preview_edge != expected_edge:
            raise ValueError("预览缓存与当前图片或分辨率不匹配。")
        geometry = (edits.rotation, edits.crop, edits.geometry, edits.repair_strokes, edits.cutout.matte_key())
        key = (geometry, edits.denoise)
        (composed, denoised, dehazed_full), scale = cache.reuse(key)
    if denoised is None:
        if composed is None:
            base, scale = _prepare_base_frame(original, edits, preview, cache, max_preview_edge=max_preview_edge)
            composed = correct_geometry(base, edits.geometry)
        denoised = _apply_rgb(composed, reduce_noise, edits.denoise, scale, extend=bool(edits.denoise))
    if edits.dehaze:
        if dehazed_full is None:
            dehazed_full = _apply_rgb(denoised, dehaze_full, extend=not edits.denoise)
        result = _merge_rgb(denoised, _rgb(denoised), blend_haze(_rgb(denoised), _rgb(dehazed_full), edits.dehaze))
    else:
        result = denoised
    if cache is not None:
        cache.remember((composed, denoised, dehazed_full), scale)
    return result, scale


def _apply_cached_image_filter(
    colors: np.ndarray, edits: EditSettings, cache: PreviewCache | None,
) -> np.ndarray:
    preset = IMAGE_PRESETS.get(edits.image_filter.preset_id)
    if preset is None or not edits.image_filter.strength:
        if cache is not None:
            cache.clear_filter()
        return colors
    if cache is None:
        return apply_image_filter(colors, edits.image_filter)
    filter_key = (
        edits.rotation, edits.crop, edits.geometry, edits.repair_strokes, edits.cutout.matte_key(),
        edits.denoise, edits.dehaze, bool(edits.smooth or edits.sharpen), edits.tone, edits.image_filter.preset_id,
    )
    filtered = cache.filter_full(filter_key, lambda: apply_tone(colors, preset.tone))
    if edits.image_filter.strength >= 100:
        return filtered
    alpha = edits.image_filter.strength / 100
    return cv2.addWeighted(colors, 1 - alpha, filtered, alpha, 0)


def _render_styled_base(
    original: np.ndarray, edits: EditSettings, preview: bool, cache: PreviewCache,
    *, max_preview_edge: int = 1200,
) -> np.ndarray:
    """在未施加透视变形的预览底图上缓存色彩与细节结果，供透视拖动期间实时变换。"""
    styled_key = (
        edits.rotation, edits.crop, edits.repair_strokes, edits.cutout.matte_key(),
        edits.denoise, edits.dehaze, edits.tone, edits.image_filter, edits.smooth, edits.sharpen,
    )
    styled = cache.reuse_styled_base(styled_key)
    if styled is not None:
        return styled
    neutral_edits = replace(edits, geometry=Corrections())
    image, scale = _prepare_image(original, neutral_edits, preview, cache, max_preview_edge=max_preview_edge)
    rgb = _rgb(image)
    alpha_key = edits.rotation, edits.crop, Corrections(), edits.cutout.matte_key()
    colors = _extend_colors(image, rgb, cache, alpha_key) if edits.smooth or edits.sharpen else rgb
    colors = apply_tone(colors, edits.tone)
    colors = _apply_cached_image_filter(colors, neutral_edits, cache)
    colors = apply_detail(colors, edits.smooth, edits.sharpen, scale)
    styled = _merge_rgb(image, rgb, colors)
    cache.remember_styled_base(styled_key, styled)
    return styled


def render_image(
    original: np.ndarray, edits: EditSettings, *, preview: bool, include_overlays: bool = True,
    face_analysis: FaceAnalysis | None = None, preview_cache: PreviewCache | None = None,
    max_preview_edge: int = 1200, fast_geometry: bool = False,
) -> tuple[np.ndarray, int]:
    local_key = None
    cached_local = None
    if preview_cache is not None:
        expected_edge = max_preview_edge if preview else None
        if preview_cache.original is not original or preview_cache.preview != preview or preview_cache.max_preview_edge != expected_edge:
            raise ValueError("预览缓存与当前图片或分辨率不匹配。")
    if edits.local_masks and preview_cache is not None:
        local_key = (
            edits.rotation, edits.crop, edits.geometry, edits.rotation_angle, edits.crop_rotation_corners,
            edits.repair_strokes, edits.cutout.matte_key(), edits.denoise, edits.dehaze,
            edits.tone, edits.image_filter, edits.smooth, edits.sharpen, edits.beauty, edits.face_filter,
        )
        cached_local = preview_cache.reuse_pre_local(local_key)
    elif preview_cache is not None:
        preview_cache.clear_pre_local()

    if cached_local is not None:
        image, face_count = cached_local
        rgb = _rgb(image)
        colors = rgb
    else:
        alpha_key = edits.rotation, edits.crop, edits.geometry, edits.cutout.matte_key()
        pre_rotate_key = (
            edits.rotation, edits.crop, edits.geometry, edits.repair_strokes, edits.cutout.matte_key(),
            edits.denoise, edits.dehaze, edits.tone, edits.image_filter, edits.smooth, edits.sharpen,
        )
        image = preview_cache.reuse_pre_rotate(pre_rotate_key) if preview_cache is not None else None
        if image is None:
            if fast_geometry and preview and preview_cache is not None:
                styled = _render_styled_base(original, edits, preview, preview_cache, max_preview_edge=max_preview_edge)
                image = correct_geometry(styled, edits.geometry)
            else:
                image, scale = _prepare_image(original, edits, preview, preview_cache, max_preview_edge=max_preview_edge)
                rgb = _rgb(image)
                colors = _extend_colors(image, rgb, preview_cache, alpha_key) if edits.smooth or edits.sharpen else rgb
                colors = apply_tone(colors, edits.tone)
                colors = _apply_cached_image_filter(colors, edits, preview_cache)
                colors = apply_detail(colors, edits.smooth, edits.sharpen, scale)
                image = _merge_rgb(image, rgb, colors)
            if preview_cache is not None:
                preview_cache.remember_pre_rotate(pre_rotate_key, image)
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
                rotated = edits.rotation_angle % 360 != 0
                key = (alpha_key, edits.rotation_angle, edits.crop_rotation_corners) if rotated else alpha_key
                colors = _extend_colors(image, rgb, preview_cache, key, rotated=rotated)
            colors, face_count = beautify_faces(colors, edits.beauty, faces, face_filter=edits.face_filter)
        image = _merge_rgb(image, rgb, colors)
        if edits.local_masks and preview_cache is not None:
            preview_cache.remember_pre_local(local_key, image, face_count)
            rgb = _rgb(image)
            colors = rgb

    if edits.local_masks:
        height, width = original.shape[:2]
        colors = apply_local_tone(colors, edits.local_masks, output_size(width, height, edits),
                                 project_subject=lambda m, w, h: project_subject_mask(
                                     m, (width, height), edits, w, h, preview=preview,
                                     max_preview_edge=max_preview_edge))
        image = _merge_rgb(image, rgb, colors)
    image = apply_background(image, edits.cutout.color)
    if include_overlays:
        image = add_overlays(image, *edits.texts)
    return image, face_count
