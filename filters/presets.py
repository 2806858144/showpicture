from dataclasses import dataclass

import cv2
import numpy as np

from geometry.operations import resize_image
from tone.adjustments import ToneSettings, apply_tone


@dataclass(frozen=True)
class FilterSettings:
    preset_id: str = ""
    strength: int = 100


@dataclass(frozen=True)
class FilterPreset:
    key: str
    name: str
    tone: ToneSettings
    smoothing: int = 0


IMAGE_THEMES = (
    ("日常", (
        FilterPreset("clear", "清透", ToneSettings(brilliance=22, exposure=3, saturation=13, highlights=-15)),
        FilterPreset("warm", "暖阳", ToneSettings(temperature=24, contrast=10, saturation=13, shadows=12)),
        FilterPreset("mist", "薄雾", ToneSettings(contrast=-14, saturation=-22, curve=(17, 77, 138, 195, 245))),
    )),
    ("胶片", (
        FilterPreset("amber", "暖棕胶片", ToneSettings(temperature=26, tint=5, saturation=-25,
                                                        curve=(14, 58, 130, 203, 247))),
        FilterPreset("cinema", "冷调电影", ToneSettings(contrast=19, saturation=-20, temperature=-15,
                                                          channel_curves=((0, 48, 114, 198, 255),
                                                                          (7, 74, 134, 190, 249),
                                                                          (15, 76, 135, 188, 237)))),
        FilterPreset("silver", "黑白银盐", ToneSettings(saturation=-100, contrast=22,
                                                          curve=(8, 47, 125, 209, 251))),
    )),
    ("风景", (
        FilterPreset("ocean", "海盐蓝", ToneSettings(temperature=-25, saturation=21, contrast=11)),
        FilterPreset("forest", "森野", ToneSettings(saturation=19, shadows=-12, highlights=-17,
                                                        hsl=((0, 0, 0), (-10, -5, 0), (9, 28, -10),
                                                             (0, 0, 0), (0, 0, 0), (0, 0, 0)))),
        FilterPreset("sunset", "暮色", ToneSettings(temperature=20, tint=17, exposure=-5,
                                                       shadows=-15, saturation=12)),
    )),
)

FACE_THEMES = (
    ("自然美颜", (
        FilterPreset("face-soft", "自然柔肤", ToneSettings(brilliance=10, exposure=2), smoothing=55),
        FilterPreset("face-bright", "清透提亮", ToneSettings(brilliance=18, exposure=6, saturation=-5,
                                                               highlights=-12), smoothing=70),
        FilterPreset("face-rose", "柔润暖肤", ToneSettings(exposure=3, temperature=12, tint=7,
                                                           saturation=7), smoothing=62),
    )),
)

IMAGE_PRESETS = {preset.key: preset for _, presets in IMAGE_THEMES for preset in presets}
FACE_PRESETS = {preset.key: preset for _, presets in FACE_THEMES for preset in presets}


def apply_image_filter(image: np.ndarray, settings: FilterSettings) -> np.ndarray:
    preset = IMAGE_PRESETS.get(settings.preset_id)
    if preset is None or not settings.strength:
        return image
    filtered = apply_tone(image, preset.tone)
    alpha = settings.strength / 100
    return cv2.addWeighted(image, 1 - alpha, filtered, alpha, 0)


THUMBNAIL_SIZE = (104, 78)


def thumbnail(image: np.ndarray, width: int = THUMBNAIL_SIZE[0] * 2,
              height: int = THUMBNAIL_SIZE[1] * 2) -> np.ndarray:
    source_height, source_width = image.shape[:2]
    crop_width = max(1, min(source_width, source_height * width // height))
    crop_height = max(1, min(source_height, source_width * height // width))
    x, y = (source_width - crop_width) // 2, (source_height - crop_height) // 2
    return resize_image(image[y:y + crop_height, x:x + crop_width], (width, height), cv2.INTER_AREA)
