from dataclasses import dataclass, replace
from functools import lru_cache

import cv2
import numpy as np


CURVE_X = (0, 64, 128, 192, 255)
# Keep the original six bands in order because saved looks reference their indices.
HUE_BANDS = ((0, 60), (60, 60), (120, 60), (180, 60), (240, 60), (300, 60), (30, 30), (270, 30))
NEUTRAL_HSL = ((0, 0, 0),) * len(HUE_BANDS)
MIN_ANALYSIS_ALPHA = 16


@dataclass(frozen=True)
class ToneSettings:
    brilliance: int = 0
    brightness: int = 0
    exposure: int = 0
    contrast: int = 0
    temperature: int = 0
    tint: int = 0
    saturation: int = 0
    hsl: tuple[tuple[int, int, int], ...] = NEUTRAL_HSL
    curve: tuple[int, ...] = CURVE_X
    equalize: bool = False
    channel_curves: tuple[tuple[int, ...], ...] = (CURVE_X,) * 3
    shadows: int = 0
    highlights: int = 0
    vibrance: int = 0

    def __post_init__(self):
        if len(self.hsl) < len(NEUTRAL_HSL):
            object.__setattr__(self, "hsl", tuple(self.hsl) + NEUTRAL_HSL[len(self.hsl):])


def analysis_rgb(image: np.ndarray) -> np.ndarray:
    if image.shape[2] == 3:
        return image
    rgb, alpha = image[..., :3], image[..., 3]
    visible = alpha > MIN_ANALYSIS_ALPHA
    if visible.all():
        return rgb
    if visible.any():
        return rgb[visible, None, :]
    # Preserve the white-backed fallback when there is no visible subject.
    alpha = alpha[..., None].astype(np.uint16)
    return ((rgb * alpha + 255 * (255 - alpha) + 127) // 255).astype(np.uint8)


def auto_tone(image: np.ndarray, tone: ToneSettings) -> ToneSettings:
    gray = cv2.cvtColor(analysis_rgb(image), cv2.COLOR_RGB2GRAY)
    low, median, high = np.percentile(gray, [5, 50, 95])
    exposure = int(np.clip(round(50 * np.log2(118 / max(1, median))), -40, 40))
    gain = 2 ** (exposure / 50)
    return replace(tone, exposure=exposure, shadows=int(np.clip(round(32 - low * gain), -25, 45)),
                   highlights=int(np.clip(round(228 - high * gain), -55, 25)))


def adjust_hsl(image: np.ndarray, settings: ToneSettings) -> np.ndarray:
    hls = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2HLS)
    has_hsl = any(any(channel) for channel in settings.hsl)
    if has_hsl:
        hue = hls[..., 0].copy()
        # 从原始饱和度计算色度权重，避免重叠色相分区互相影响。
        chroma_weight = np.minimum(1, hls[..., 2] * 5)
    if settings.vibrance:
        saturation = hls[..., 2]
        saturation *= 1 + (settings.vibrance / 100) * (1 - saturation)
    if settings.saturation:
        hls[..., 2] *= np.float32(1 + settings.saturation / 100)

    if has_hsl:
        for (center, radius), (shift, saturation, lightness) in zip(HUE_BANDS, settings.hsl):
            if not (shift or saturation or lightness):
                continue
            distance = np.abs((hue - center + 180) % 360 - 180)
            weight = np.maximum(0, 1 - distance / radius)
            weight *= chroma_weight
            if shift:
                hls[..., 0] += weight * shift
            if lightness:
                hls[..., 1] += weight * (lightness / 200)
            if saturation:
                hls[..., 2] *= 1 + weight * (saturation / 100)
        hls[..., 0] %= 360
        np.clip(hls[..., 1:], 0, 1, out=hls[..., 1:])
    else:
        np.clip(hls[..., 2], 0, 1, out=hls[..., 2])
    return cv2.cvtColor(hls, cv2.COLOR_HLS2RGB)


def _tone_levels(image: np.ndarray, settings: ToneSettings) -> np.ndarray:
    rgb = image.astype(np.float32)
    rgb *= np.float32(1.0 / 255.0)
    if settings.exposure:
        rgb *= np.float32(2 ** (settings.exposure / 50))
    if settings.brightness:
        rgb += np.float32(settings.brightness / 250)
    if settings.contrast:
        rgb -= np.float32(0.5)
        rgb *= np.float32(2 ** (settings.contrast / 75))
        rgb += np.float32(0.5)
    if settings.brilliance:
        luminance = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        np.clip(luminance, 0, 1, out=luminance)
        # 按亮度平滑提亮阴影并压低高光。
        offset = luminance * (1 - luminance)
        offset *= 0.6 - luminance
        offset *= np.float32(4 * settings.brilliance / 100)
        rgb += offset[..., None]

    if settings.temperature or settings.tint:
        warmth = settings.temperature / 400
        tint = settings.tint / 500
        rgb += np.array([warmth + tint, -tint, -warmth + tint], dtype=np.float32)
    if settings.shadows or settings.highlights:
        light = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        np.clip(light, 0, 1, out=light)
        adjustment = None
        if settings.shadows:
            dark_weight = 1 - 2 * light
            np.maximum(dark_weight, 0, out=dark_weight)
            dark_weight *= dark_weight
            dark_weight *= np.float32(settings.shadows / 320)
            adjustment = dark_weight
        if settings.highlights:
            bright_weight = 2 * light - 1
            np.maximum(bright_weight, 0, out=bright_weight)
            bright_weight *= bright_weight
            bright_weight *= np.float32(settings.highlights / 320)
            if adjustment is None:
                adjustment = bright_weight
            else:
                adjustment += bright_weight
        if adjustment is not None:
            rgb += adjustment[..., None]
    np.clip(rgb, 0, 1, out=rgb)
    if settings.saturation or settings.vibrance or any(any(channel) for channel in settings.hsl):
        rgb = adjust_hsl(rgb, settings)
    rgb *= np.float32(255.0)
    np.rint(rgb, out=rgb)
    np.clip(rgb, 0, 255, out=rgb)
    return rgb.astype(np.uint8)


def _apply_curves(result: np.ndarray, settings: ToneSettings) -> np.ndarray:
    if settings.curve != CURVE_X:
        lut = np.rint(np.interp(np.arange(256), CURVE_X, settings.curve)).astype(np.uint8)
        result = cv2.LUT(result, lut)
    if settings.channel_curves != (CURVE_X,) * 3:
        levels = np.arange(256)
        lut = np.column_stack([
            np.rint(np.interp(levels, CURVE_X, curve)) for curve in settings.channel_curves
        ]).astype(np.uint8)
        result = cv2.LUT(result, lut.reshape(1, 256, 3))
    return result


@lru_cache(maxsize=64)
def _channel_lut(settings: ToneSettings) -> np.ndarray | None:
    adjust_levels = any((settings.exposure, settings.brightness, settings.contrast,
                         settings.temperature, settings.tint))
    if not adjust_levels and settings.curve == CURVE_X and settings.channel_curves == (CURVE_X,) * 3:
        return None
    levels = np.repeat(np.arange(256, dtype=np.uint8)[None, :, None], 3, axis=2)
    # Keep the original quantization before applying the master and RGB curves.
    if adjust_levels:
        levels = _tone_levels(levels, settings)
    return _apply_curves(levels, settings)


def apply_tone(image: np.ndarray, settings: ToneSettings) -> np.ndarray:
    if settings == ToneSettings():
        return image

    needs_rgb = (settings.brilliance or settings.shadows or settings.highlights or settings.saturation or settings.vibrance
                 or any(any(channel) for channel in settings.hsl))
    if image.dtype == np.uint8 and image.ndim == 3 and image.shape[2] == 3 and image.size and not needs_rgb:
        lut = _channel_lut(settings)
        result = image if lut is None else cv2.LUT(image, lut)
    else:
        result = _apply_curves(_tone_levels(image, settings), settings)
    if settings.equalize:
        ycrcb = cv2.cvtColor(result, cv2.COLOR_RGB2YCrCb)
        ycrcb[..., 0] = cv2.equalizeHist(ycrcb[..., 0])
        result = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB)
    return result
