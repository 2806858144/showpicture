"""Describe looks in image space and fit the editor controls to each photograph."""
from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache
from hashlib import sha256
from zlib import compress, decompress

import cv2
import numpy as np

from .adjustments import CURVE_X, ToneSettings, analysis_rgb, apply_tone


@dataclass(frozen=True)
class ColorFeatures:
    # All values use 8-bit RGB units. Shadow and highlight are percentiles,
    # chroma is the mean RGB range, and the last two axes measure channel casts.
    shadow: float
    midtone: float
    highlight: float
    chroma: float
    red_minus_blue: float
    green_minus_magenta: float

    def vector(self):
        return np.array((self.shadow, self.midtone, self.highlight, self.chroma,
                         self.red_minus_blue, self.green_minus_magenta))


LOOKS = {
    "自然均衡": ColorFeatures(12, 125, 244, 49, 4, 0),
    "明亮清透": ColorFeatures(28, 153, 248, 44, 1, 0),
    "暖调柔和": ColorFeatures(29, 139, 233, 42, 22, -3),
    "冷调低饱和": ColorFeatures(17, 113, 231, 28, -16, 0),
    "鲜明浓郁": ColorFeatures(7, 121, 248, 78, 7, 0),
}


def sample_pixels(image):
    foreground = analysis_rgb(image)
    if foreground.shape[:2] != image.shape[:2]:
        count = len(foreground)
        indices = np.linspace(0, count - 1, min(count, 64 * 64)).round().astype(int)
        return foreground[indices]
    # Sample real pixels rather than averaging neighboring colors during resizing.
    h, w = image.shape[:2]
    ys = np.linspace(0, h - 1, min(h, 64)).round().astype(int)
    xs = np.linspace(0, w - 1, min(w, 64)).round().astype(int)
    return foreground[ys[:, None], xs]


def measure(image):
    image = analysis_rgb(image)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    shadow, midtone, highlight = np.percentile(gray, [0.5, 50, 99.5])
    rgb = image.astype(np.float32)
    red, green, blue = rgb.mean(axis=(0, 1))
    return ColorFeatures(float(shadow), float(midtone), float(highlight),
                         float(np.ptp(rgb, axis=2).mean()), float(red - blue),
                         float(green - (red + blue) / 2))


def match_style(image, target: ColorFeatures, seed=None, controls=None) -> ToneSettings:
    pixels = sample_pixels(image)
    if controls is None:
        controls = ("exposure", "shadows", "highlights", "temperature", "tint", "saturation")
    desired = target.vector()
    weights = np.array([0.65, 1.4, 0.65, 1, 1, 1])

    def loss(candidate):
        result = apply_tone(pixels, candidate)
        residual = (measure(result).vector() - desired) * weights
        return float(residual @ residual)

    best = seed or ToneSettings()
    best_loss = loss(best)
    # Coarse-to-fine coordinate search uses the same renderer as preview/export.
    for step in (32, 16, 8, 4, 2, 1):
        for name in controls:
            start = control_value(best, name)
            low, high = control_range(name)
            for value in (start - step, start + step):
                if not low <= value <= high:
                    continue
                candidate = set_control(best, name, value)
                score = loss(candidate)
                if score < best_loss:
                    best, best_loss = candidate, score
    return best


def control_paths():
    for field in fields(ToneSettings):
        if field.name == "curve":
            yield from (f"curve.{i}" for i in range(len(CURVE_X)))
        elif field.name in ("hsl", "channel_curves"):
            for i, row in enumerate(getattr(ToneSettings(), field.name)):
                for j in range(len(row)):
                    yield f"{field.name}.{i}.{j}"
        else:
            yield field.name


def control_value(tone, path):
    field, *indices = path.split(".")
    value = getattr(tone, field)
    for index in indices:
        value = value[int(index)]
    return value


def set_control(tone, path, value):
    field, *indices = path.split(".")
    def updated(sequence, depth):
        if depth == len(indices):
            return bool(value) if field == "equalize" else value
        index = int(indices[depth])
        return sequence[:index] + (updated(sequence[index], depth + 1),) + sequence[index + 1:]
    return replace(tone, **{field: updated(getattr(tone, field), 0)})


def control_range(path):
    if path.startswith(("curve.", "channel_curves.")):
        return 0, 255
    if path == "equalize":
        return 0, 1
    if path.startswith("hsl.") and path.endswith(".0"):
        return -60, 60
    return -100, 100


# Gray ramp plus reproducible color patches. The measured RGB response also
# distinguishes edits that give the same six global statistics on a photograph.
_ramp = np.repeat(np.arange(256, dtype=np.uint8)[:, None], 3, axis=1)
_colors = np.random.default_rng(3241).integers(0, 256, (512, 3), dtype=np.uint8)
_chart = np.vstack((_ramp, _colors)).reshape(24, 32, 3)


def chart_response(path, value):
    setting = set_control(ToneSettings(), path, value)
    response = apply_tone(_chart, setting) - _chart
    if path in ("temperature", "tint"):
        # Half-level offset distinguishes neighboring casts after 8-bit rounding.
        shifted = apply_tone(_chart, replace(setting, brightness=25)) - _chart
        response = np.vstack((response, shifted))
    return response


def record_style(image, tone):
    pixels = sample_pixels(image)
    responses = {}
    neutral = ToneSettings()
    for path in control_paths():
        value = control_value(tone, path)
        if value != control_value(neutral, path):
            response = chart_response(path, value)
            responses[path] = b64encode(compress(response.tobytes())).decode("ascii")
    return dict(target=asdict(measure(apply_tone(pixels, tone))),
                source=sha256(pixels.tobytes()).hexdigest(), responses=responses, foreground=True)


@lru_cache(maxsize=256)
def recover_control(path, encoded):
    sample = np.frombuffer(decompress(b64decode(encoded)), np.uint8).reshape(-1, 32, 3)
    neutral = ToneSettings()
    low, high = control_range(path)
    nearest, minimum = control_value(neutral, path), float("inf")
    for value in range(low, high + 1):
        rendered = chart_response(path, value)
        error = cv2.norm(sample, rendered, cv2.NORM_L2SQR)
        if error == 0:
            return value
        if error < minimum:
            nearest, minimum = value, error
    return nearest


def restore_style(image, record, *, legacy_image=None):
    tone = ToneSettings()
    for path, response in record["responses"].items():
        tone = set_control(tone, path, recover_control(path, response))
    if sha256(sample_pixels(image).tobytes()).hexdigest() == record["source"]:
        return tone
    if legacy_image is not None and not record.get("foreground"):
        if sha256(sample_pixels(legacy_image()).tobytes()).hexdigest() == record["source"]:
            return tone
    controls = [path for path in record["responses"] if path != "equalize"]
    return match_style(image, ColorFeatures(**record["target"]), tone, controls)


def fit_style(image, style, *, legacy_image=None) -> ToneSettings:
    if isinstance(style, ColorFeatures):
        return match_style(image, style)
    return restore_style(image, style, legacy_image=legacy_image)
