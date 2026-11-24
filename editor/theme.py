import sys
from functools import lru_cache
from pathlib import Path
import re
from string import Template

from materialyoucolor.dynamiccolor.material_dynamic_colors import MaterialDynamicColors
from materialyoucolor.hct.hct import Hct
from materialyoucolor.scheme.scheme_monochrome import SchemeMonochrome
from materialyoucolor.scheme.scheme_tonal_spot import SchemeTonalSpot
from PySide6.QtGui import QColor

DARK = {
    "surface": "#1b1f23",
    "toolbar": "#22272d",
    "navigation": "#262b31",
    "text": "#eef1f3",
    "muted": "#a9b3bc",
    "control": "#303840",
    "border": "#38434d",
    "hover": "#3b4853",
    "pressed": "#41525b",
    "disabled_surface": "#252a2f",
    "disabled_text": "#87939e",
    "accent": "#67ddc0",
    "accent_hover": "#93ead4",
    "accent_text": "#122824",
    "accent_label": "#a0ead9",
    "track": "#46535e",
    "scroll_thumb": "#5c6874",
    "scroll_hover": "#80919e",
    "canvas": "#131619",
    "checker_light": "#46525d",
    "checker_dark": "#35404a",
    "grid": "#343c46",
    "guide": "#55616d",
    "curve_red": "#fa918c",
    "curve_green": "#a8da89",
    "curve_blue": "#8ebcff",
    "panel_card_border": "#354049",
    "text_card": "#32363b",
    "text_field": "#41474e",
    "text_field_hover": "#4d555d",
    "text_selected": "#47675f",
    "text_selected_label": "#effff9",
}

LIGHT = {
    "surface": "#f4f6f8",
    "toolbar": "#ffffff",
    "navigation": "#fbfcfd",
    "text": "#1d282f",
    "muted": "#53616c",
    "control": "#ffffff",
    "border": "#cbd4dc",
    "hover": "#e7edf1",
    "pressed": "#dce6eb",
    "disabled_surface": "#e9edf0",
    "disabled_text": "#687680",
    "accent": "#0c725f",
    "accent_hover": "#095e4e",
    "accent_text": "#ffffff",
    "accent_label": "#0c6555",
    "track": "#b9c5cd",
    "scroll_thumb": "#8799a6",
    "scroll_hover": "#647d8c",
    "canvas": "#e4e9ed",
    "checker_light": "#f6f8fa",
    "checker_dark": "#d5dde4",
    "grid": "#d7dfe5",
    "guide": "#8799a6",
    "curve_red": "#ac322f",
    "curve_green": "#30752a",
    "curve_blue": "#2359aa",
    "panel_card_border": "#d7dfe5",
    "text_card": "#ffffff",
    "text_field": "#edf1f4",
    "text_field_hover": "#e2eaef",
    "text_selected": "#d4eee6",
    "text_selected_label": "#114e42",
}

THEMES = {"light": LIGHT, "dark": DARK}
THEME_MODES = {"auto": "自动", "light": "浅色", "dark": "深色"}
COLOR_STYLES = {"vivid": "鲜明", "tinted": "氛围", "soft": "柔和", "monochrome": "单色"}
DEFAULT_COLOR_STYLE = "vivid"
ACCENTS = (
    ("青绿", "#67ddc0"),
    ("蓝色", "#639cf4"),
    ("紫色", "#b18af0"),
    ("珊瑚", "#f48183"),
    ("琥珀", "#edb657"),
    ("绿色", "#7ec77c"),
)
DEFAULT_ACCENT = ACCENTS[0][1]
STYLESHEET = Template(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))

BACKGROUND_ROLES = (
    "surface", "canvas", "toolbar", "navigation", "control", "hover", "pressed",
    "disabled_surface", "text_card", "text_field", "text_field_hover",
)
DETAIL_ROLES = (
    "text", "muted", "disabled_text", "border", "panel_card_border", "track",
    "scroll_thumb", "scroll_hover", "checker_light", "checker_dark", "grid", "guide",
)


def normalize_accent(value):
    value = value.strip()
    return f"#{value[-6:].lower()}" if re.fullmatch(r"#?[0-9a-fA-F]{6}", value) else None


def mix(base, tint, weight):
    return QColor.fromRgbF(*(a + (b - a) * weight for a, b in zip(
        QColor(base).getRgbF()[:3], QColor(tint).getRgbF()[:3]
    ))).name()


def luminance(color):
    red, green, blue = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                        for v in QColor(color).getRgbF()[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def readable_accent(color, foreground, toward):
    reference = luminance(foreground)
    for step in range(21):
        shaded = mix(color, toward, step / 20)
        brightness = luminance(shaded)
        if (max(reference, brightness) + 0.05) / (min(reference, brightness) + 0.05) >= 4.5:
            return shaded
    return toward


def color_hct(color):
    return Hct.from_int(0xff000000 | int(color[1:], 16))


def hex_color(argb):
    return f"#{argb & 0xffffff:06x}"


def tone_color(hue, chroma, tone):
    return hex_color(Hct.from_hct(hue, chroma, tone).to_int())


@lru_cache(maxsize=128)
def theme_colors(mode, accent, style=DEFAULT_COLOR_STYLE, pure_black=False):
    colors = standard_colors(mode, accent, style)
    if not pure_black or mode != "dark":
        return colors

    # Apply the same perceptual tone offset to each raised background.
    offset = color_hct(colors["surface"]).tone
    lowered = colors.copy()
    for role in BACKGROUND_ROLES:
        original = color_hct(colors[role])
        chroma = 0 if style == "monochrome" else original.chroma
        lowered[role] = tone_color(original.hue, chroma, max(0, original.tone - offset))
    lowered["surface"] = lowered["canvas"] = "#000000"
    return lowered


@lru_cache(maxsize=64)
def standard_colors(mode, accent, style):
    base = THEMES[mode]
    dark = mode == "dark"
    colors = base.copy()
    seed = color_hct(accent)
    # Keep ShowPicture's layer tones and control the seed's influence through chroma.
    neutral_chroma = min(seed.chroma / 24, 2.5)
    chroma = min(seed.chroma / 6, 10) if style == "tinted" else neutral_chroma
    if style == "monochrome":
        chroma = 0
        for role in DETAIL_ROLES:
            colors[role] = tone_color(0, 0, color_hct(base[role]).tone)
    for role in BACKGROUND_ROLES:
        tone = color_hct(base[role]).tone
        if style == "tinted" and not dark:
            # Leave room for tint in the light scheme's near-white cards.
            tone -= max(0, tone - 96) * chroma / 24
        colors[role] = tone_color(seed.hue, chroma, tone)

    if style in ("soft", "monochrome"):
        scheme_type = SchemeTonalSpot if style == "soft" else SchemeMonochrome
        scheme = scheme_type(seed, dark, 0, spec_version="2021")
        primary = hex_color(MaterialDynamicColors.primary.get_argb(scheme))
        colors.update(
            accent=primary,
            accent_hover=mix(primary, colors["surface"], 0.12),
            accent_text=hex_color(MaterialDynamicColors.onPrimary.get_argb(scheme)),
            accent_label=readable_accent(primary, colors["surface"], "#ffffff" if dark else "#000000"),
            text_selected=hex_color(MaterialDynamicColors.secondaryContainer.get_argb(scheme)),
            text_selected_label=hex_color(MaterialDynamicColors.onSecondaryContainer.get_argb(scheme)),
        )
        return colors

    if accent == DEFAULT_ACCENT:
        return colors

    # Vivid and Tinted share every emphasis role, including the selected fill.
    surface = tone_color(seed.hue, neutral_chroma, color_hct(base["surface"]).tone)
    control = tone_color(seed.hue, neutral_chroma, color_hct(base["control"]).tone)
    ink = "#171a1c" if dark else "#ffffff"
    shade = "#ffffff" if dark else "#000000"
    minimum, maximum = (50, 82) if dark else (35, 60)
    tone = min(maximum, max(minimum, seed.tone))
    seed_color = accent if tone == seed.tone else tone_color(seed.hue, seed.chroma, tone)
    colors["accent"] = readable_accent(seed_color, ink, shade)
    colors["accent_hover"] = mix(colors["accent"], shade, 0.12)
    colors["accent_text"] = ink
    colors["accent_label"] = readable_accent(seed_color, surface, shade)
    colors["text_selected"] = mix(control, seed_color, 0.30 if dark else 0.22)
    colors["text_selected_label"] = readable_accent(colors["accent_label"], colors["text_selected"], shade)
    return colors


def apply_window_caption(window, colors, *, dark: bool) -> None:
    if sys.platform != "win32":
        return

    from ctypes import WinDLL, byref, c_long, c_void_p, sizeof
    from ctypes.wintypes import DWORD, HWND
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "windows" or window.windowHandle() is None:
        return

    set_attribute = WinDLL("dwmapi").DwmSetWindowAttribute
    set_attribute.argtypes = (HWND, DWORD, c_void_p, DWORD)
    set_attribute.restype = c_long
    hwnd = int(window.winId())

    # DWMWINDOWATTRIBUTE values for dark mode, caption color and caption text.
    immersive_dark_mode, caption_color, text_color = 20, 35, 36
    use_dark_mode = DWORD(int(dark))
    set_attribute(hwnd, immersive_dark_mode, byref(use_dark_mode), sizeof(use_dark_mode))
    for attribute, color in ((caption_color, colors["toolbar"]), (text_color, colors["text"])):
        red, green, blue, _ = QColor(color).getRgb()
        value = DWORD(red | green << 8 | blue << 16)
        set_attribute(hwnd, attribute, byref(value), sizeof(value))
