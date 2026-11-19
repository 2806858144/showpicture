from pathlib import Path
from string import Template


DARK = {
    "surface": "#1b1f23",
    "toolbar": "#22272d",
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
    "grid": "#343c46",
    "guide": "#55616d",
    "curve_red": "#fa918c",
    "curve_green": "#a8da89",
    "curve_blue": "#8ebcff",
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
    "scroll_thumb": "#8799a6",
    "scroll_hover": "#647d8c",
    "canvas": "#e4e9ed",
    "grid": "#d7dfe5",
    "guide": "#8799a6",
    "curve_red": "#ac322f",
    "curve_green": "#30752a",
    "curve_blue": "#2359aa",
}

THEMES = {"light": LIGHT, "dark": DARK}
STYLESHEET = Template(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
