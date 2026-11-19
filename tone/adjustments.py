from dataclasses import dataclass

import cv2
import numpy as np


CURVE_X = (0, 64, 128, 192, 255)
HUE_CENTERS = (0, 60, 120, 180, 240, 300)


@dataclass(frozen=True)
class ToneSettings:
    brilliance: int = 0
    brightness: int = 0
    exposure: int = 0
    contrast: int = 0
    temperature: int = 0
    tint: int = 0
    saturation: int = 0
    hsl: tuple[tuple[int, int, int], ...] = ((0, 0, 0),) * len(HUE_CENTERS)
    curve: tuple[int, ...] = CURVE_X
    equalize: bool = False
    channel_curves: tuple[tuple[int, ...], ...] = (CURVE_X,) * 3


def adjust_hsl(image: np.ndarray, settings: ToneSettings) -> np.ndarray:
    hls = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2HLS)
    hue = hls[..., 0].copy()
    hls[..., 2] *= 1 + settings.saturation / 100

    for center, (shift, saturation, lightness) in zip(HUE_CENTERS, settings.hsl):
        if not (shift or saturation or lightness):
            continue
        distance = np.abs((hue - center + 180) % 360 - 180)
        weight = np.maximum(0, 1 - distance / 60)
        weight *= np.minimum(1, hls[..., 2] * 5)
        hls[..., 0] += weight * shift
        hls[..., 1] += weight * (lightness / 200)
        hls[..., 2] *= 1 + weight * (saturation / 100)

    hls[..., 0] %= 360
    np.clip(hls[..., 1:], 0, 1, out=hls[..., 1:])
    return cv2.cvtColor(hls, cv2.COLOR_HLS2RGB)


def apply_tone(image: np.ndarray, settings: ToneSettings) -> np.ndarray:
    if settings == ToneSettings():
        return image

    rgb = image.astype(np.float32) / 255
    rgb *= 2 ** (settings.exposure / 50)
    rgb += settings.brightness / 250
    rgb = (rgb - 0.5) * (2 ** (settings.contrast / 75)) + 0.5
    if settings.brilliance:
        luminance = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        luminance = np.clip(luminance, 0, 1)
        # Lift shadows and pull back highlights with a smooth luminance-dependent offset.
        offset = 4 * luminance * (1 - luminance) * (0.6 - luminance)
        rgb += offset[..., None] * (settings.brilliance / 100)

    warmth = settings.temperature / 400
    tint = settings.tint / 500
    rgb += np.array([warmth + tint, -tint, -warmth + tint], dtype=np.float32)
    np.clip(rgb, 0, 1, out=rgb)
    if settings.saturation or any(any(channel) for channel in settings.hsl):
        rgb = adjust_hsl(rgb, settings)
    result = np.clip(np.rint(rgb * 255), 0, 255).astype(np.uint8)

    if settings.curve != CURVE_X:
        lut = np.rint(np.interp(np.arange(256), CURVE_X, settings.curve)).astype(np.uint8)
        result = cv2.LUT(result, lut)
    if settings.channel_curves != (CURVE_X,) * 3:
        levels = np.arange(256)
        lut = np.column_stack([
            np.rint(np.interp(levels, CURVE_X, curve)) for curve in settings.channel_curves
        ]).astype(np.uint8)
        result = cv2.LUT(result, lut.reshape(1, 256, 3))
    if settings.equalize:
        ycrcb = cv2.cvtColor(result, cv2.COLOR_RGB2YCrCb)
        ycrcb[..., 0] = cv2.equalizeHist(ycrcb[..., 0])
        result = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB)
    return result
