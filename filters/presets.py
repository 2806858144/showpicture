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
        FilterPreset("cream", "午后奶油", ToneSettings(brightness=12, temperature=11, contrast=-14, saturation=-19,
                                                         curve=(16, 80, 144, 206, 255))),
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
        FilterPreset("faded-negative", "雾面负片", ToneSettings(contrast=-8, tint=-11, saturation=-27,
                                                                  curve=(19, 69, 129, 190, 241),
                                                                  channel_curves=((0, 62, 132, 195, 252),
                                                                                  (7, 72, 133, 190, 246),
                                                                                  (12, 70, 122, 179, 233)))),
    )),
    ("风景", (
        FilterPreset("ocean", "海盐蓝", ToneSettings(temperature=-25, saturation=21, contrast=11)),
        FilterPreset("forest", "森野", ToneSettings(saturation=19, shadows=-12, highlights=-17,
                                                        hsl=((0, 0, 0), (-10, -5, 0), (9, 28, -10),
                                                             (0, 0, 0), (0, 0, 0), (0, 0, 0)))),
        FilterPreset("sunset", "暮色", ToneSettings(temperature=20, tint=17, exposure=-5,
                                                       shadows=-15, saturation=12)),
        FilterPreset("autumn", "秋野", ToneSettings(temperature=14, saturation=-4, highlights=-18,
                                                        hsl=((0, 0, 0), (-14, 23, 3), (-44, -16, -5)))),
    )),
    ("夜景", (
        FilterPreset("blue-hour", "蓝调时刻", ToneSettings(temperature=-29, tint=4, saturation=-10,
                                                             shadows=-13, highlights=-24)),
        FilterPreset("neon", "霓虹街灯", ToneSettings(temperature=-11, tint=20, saturation=23,
                                                       contrast=17, highlights=-17)),
        FilterPreset("tungsten", "钨丝暖光", ToneSettings(temperature=29, tint=-6, exposure=-5,
                                                           saturation=-11, highlights=-33)),
    )),
    ("街头", (
        FilterPreset("hard-light", "硬光街拍", ToneSettings(contrast=28, shadows=-24, highlights=-10,
                                                              saturation=-16, curve=(0, 53, 134, 208, 255))),
        FilterPreset("documentary", "灰阶纪实", ToneSettings(saturation=-100, contrast=-8, brilliance=18,
                                                               curve=(15, 73, 137, 197, 244))),
        FilterPreset("urban-teal", "都市青调", ToneSettings(contrast=15, saturation=-9,
                                                              channel_curves=((0, 42, 117, 198, 254),
                                                                              (9, 72, 138, 199, 252),
                                                                              (8, 75, 134, 190, 238)))),
    )),
    ("静物", (
        FilterPreset("high-key", "牛奶白", ToneSettings(exposure=13, brilliance=21, temperature=-5,
                                                          saturation=-16, highlights=-23)),
        FilterPreset("coral", "珊瑚糖", ToneSettings(brightness=9, temperature=9, tint=12, saturation=14,
                                                       hsl=((5, 17, 3), (0, 0, 0), (0, 0, 0),
                                                            (0, 0, 0), (0, 0, 0), (0, 0, 0), (-8, 18, 8)))),
        FilterPreset("celadon", "青瓷", ToneSettings(brightness=8, tint=-11, contrast=-11, saturation=-12,
                                                        channel_curves=((3, 59, 119, 183, 247),
                                                                        (7, 81, 146, 204, 255),
                                                                        (4, 76, 139, 199, 249)))),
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
    ("肤色微调", (
        FilterPreset("face-matte", "雾面柔肤", ToneSettings(contrast=-14, brightness=4, highlights=-27,
                                                              shadows=9, saturation=-8), smoothing=58),
        FilterPreset("face-cool", "清冷肤色", ToneSettings(exposure=3, temperature=-13, tint=4,
                                                             saturation=-7, highlights=-10), smoothing=44),
        FilterPreset("face-bronze", "柔光古铜", ToneSettings(exposure=-4, temperature=15, contrast=10,
                                                               shadows=7, highlights=-18, saturation=8), smoothing=47),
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
