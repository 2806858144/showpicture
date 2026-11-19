from pathlib import Path
from string import Template


DARK = {
    "surface": "#1b1f23",
    "toolbar": "#22272d",
    "text": "#eef1f3",
    "muted": "#a9b3bc",
    "control": "#2a3037",
    "border": "#3b454f",
    "hover": "#333d46",
    "pressed": "#41525b",
    "disabled_surface": "#252a2f",
    "disabled_text": "#87939e",
    "accent": "#67ddc0",
    "accent_hover": "#93ead4",
    "accent_text": "#122824",
    "accent_label": "#a0ead9",
    "track": "#46535e",
    "track_fill": "#557c77",
    "scroll_thumb": "#5c6874",
    "scroll_hover": "#80919e",
    "canvas": "#131619",
    "grid": "#343c46",
    "guide": "#55616d",
}

LIGHT = {
    "surface": "#f4f6f8",
    "toolbar": "#ffffff",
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
    "track_fill": "#73a89b",
    "scroll_thumb": "#8799a6",
    "scroll_hover": "#647d8c",
    "canvas": "#e4e9ed",
    "grid": "#d7dfe5",
    "guide": "#8799a6",
}

THEMES = {"light": LIGHT, "dark": DARK}
STYLESHEET = Template(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
