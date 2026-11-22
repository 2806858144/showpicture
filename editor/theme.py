import sys
from pathlib import Path
from string import Template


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
    "text_card_border": "#32363b",
    "text_field": "#41474e",
    "text_field_border": "#41474e",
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
    "text_card_border": "#d4dde3",
    "text_field": "#edf1f4",
    "text_field_border": "#d6dfe6",
    "text_field_hover": "#e2eaef",
    "text_selected": "#d4eee6",
    "text_selected_label": "#114e42",
}

THEMES = {"light": LIGHT, "dark": DARK}
STYLESHEET = Template(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))


def apply_window_caption(window, colors, *, dark: bool) -> None:
    if sys.platform != "win32":
        return

    from ctypes import WinDLL, byref, c_long, c_void_p, sizeof
    from ctypes.wintypes import DWORD, HWND
    from PySide6.QtGui import QColor, QGuiApplication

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
