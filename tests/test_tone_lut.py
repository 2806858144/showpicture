from dataclasses import replace

import cv2
import numpy as np
import pytest

from tone import adjustments
from tone.adjustments import CURVE_X, ToneSettings, apply_tone


def reference_tone(image, settings):
    rgb = image.astype(np.float32) / 255
    rgb *= 2 ** (settings.exposure / 50)
    rgb += settings.brightness / 250
    rgb = (rgb - 0.5) * (2 ** (settings.contrast / 75)) + 0.5
    warmth, tint = settings.temperature / 400, settings.tint / 500
    rgb += np.array([warmth + tint, -tint, -warmth + tint], dtype=np.float32)
    result = np.rint(np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    levels = np.arange(256)
    master = np.rint(np.interp(levels, CURVE_X, settings.curve)).astype(np.uint8)
    for channel, curve in enumerate(settings.channel_curves):
        mapping = np.rint(np.interp(levels, CURVE_X, curve)).astype(np.uint8)
        result[..., channel] = mapping[master[result[..., channel]]]
    if settings.equalize:
        ycrcb = cv2.cvtColor(result, cv2.COLOR_RGB2YCrCb)
        ycrcb[..., 0] = cv2.equalizeHist(ycrcb[..., 0])
        result = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB)
    return result


CURVE = (2, 38, 101, 188, 253)
COMBINED = ToneSettings(exposure=28, brightness=-11, contrast=29, temperature=-19, tint=7,
                        curve=CURVE, channel_curves=(CURVE_X, (0, 84, 140, 179, 242), CURVE_X))


@pytest.mark.parametrize("settings", [
    ToneSettings(curve=CURVE), ToneSettings(channel_curves=(CURVE, CURVE_X, CURVE_X)),
    ToneSettings(equalize=True), COMBINED, replace(COMBINED, equalize=True),
    ToneSettings(exposure=-100, brightness=65, contrast=100, temperature=29, tint=-100),
])
def test_lut_preserves_original_quantization(settings):
    levels = np.arange(256, dtype=np.uint8)
    rgb = np.column_stack((levels, levels[::-1], np.roll(levels, 63))).reshape(16, 16, 3)
    np.testing.assert_array_equal(apply_tone(rgb, settings), reference_tone(rgb, settings))
    np.testing.assert_array_equal(apply_tone(rgb[::-1, ::2], settings), reference_tone(rgb[::-1, ::2], settings))


def test_curve_and_equalize_only_skip_float_image_conversion(monkeypatch):
    def unexpected(*args):
        pytest.fail("curves and equalization do not need the float pipeline")

    monkeypatch.setattr(adjustments, "_tone_levels", unexpected)
    rgb = np.arange(144, dtype=np.uint8).reshape(6, 8, 3)
    for settings in (ToneSettings(curve=CURVE), ToneSettings(equalize=True)):
        np.testing.assert_array_equal(apply_tone(rgb, settings), reference_tone(rgb, settings))


def test_luminance_adjustment_does_not_use_independent_channel_lut(monkeypatch):
    rgb = np.array([[[100, 0, 0], [100, 200, 200]]], dtype=np.uint8)

    def unexpected(*args):
        pytest.fail("shadow adjustment depends on more than one channel")

    monkeypatch.setattr(adjustments, "_channel_lut", unexpected)
    result = apply_tone(rgb, ToneSettings(shadows=100))
    assert result[0, 0, 0] > result[0, 1, 0]


def test_vibrance_leaves_grays_and_full_saturation_and_adjusts_muted_colors():
    rgb = np.array([[[128, 128, 128], [153, 128, 103], [255, 128, 0]]], dtype=np.uint8)
    raised = apply_tone(rgb, ToneSettings(vibrance=60))
    lowered = apply_tone(rgb, ToneSettings(vibrance=-60))
    np.testing.assert_array_equal(raised[0, ::2], rgb[0, ::2])
    np.testing.assert_array_equal(lowered[0, ::2], rgb[0, ::2])
    assert np.ptp(raised[0, 1]) > np.ptp(rgb[0, 1]) > np.ptp(lowered[0, 1])
