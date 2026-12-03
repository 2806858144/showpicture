"""Color recipe arguments shared by tool calling and legacy JSON endpoints."""
from dataclasses import replace

from filters.presets import FACE_PRESETS, IMAGE_PRESETS, FilterSettings
from tone.adjustments import CURVE_X
from tone.styles import LOOKS
from .pipeline import ColorAnalysis


BANDS = ("red", "yellow", "green", "cyan", "blue", "magenta", "orange", "purple")
CHANNELS = ("master", "red", "green", "blue")
HSL_RANGES = {"hue": 60, "saturation": 100, "lightness": 100}


def object_schema(properties):
    return {"type": "object", "properties": properties, "minProperties": 1, "additionalProperties": False}


def color_schema():
    adjustment = object_schema({k: {"type": "integer", "minimum": -limit, "maximum": limit}
                                for k, limit in HSL_RANGES.items()})
    curve = {"type": "array", "minItems": len(CURVE_X), "maxItems": len(CURVE_X),
             "items": {"type": "integer", "minimum": 0, "maximum": 255}}
    return object_schema({
        "style": {"type": "string", "enum": list(LOOKS)},
        "filter": {"type": "string", "enum": ["none", *IMAGE_PRESETS]},
        "filter_strength": {"type": "integer", "minimum": 0, "maximum": 100},
        "face_filter": {"type": "string", "enum": ["none", *FACE_PRESETS]},
        "face_filter_strength": {"type": "integer", "minimum": 0, "maximum": 100},
        "hsl": object_schema(dict.fromkeys(BANDS, adjustment)),
        "curves": object_schema(dict.fromkeys(CHANNELS, curve)),
    })


def valid_comparison(changes):
    presets = changes.get("presets")
    return (changes.keys() == {"presets"} and isinstance(presets, list) and 2 <= len(presets) <= 3
            and all(isinstance(key, str) and key in IMAGE_PRESETS for key in presets)
            and len(set(presets)) == len(presets))


def valid_color_recipe(changes):
    if not changes or changes.keys() - {"style", "filter", "filter_strength", "face_filter", "face_filter_strength", "hsl", "curves"}:
        return False
    if changes.get("face_filter", "none") not in ("none", *FACE_PRESETS):
        return False
    if "face_filter_strength" in changes:
        strength = changes["face_filter_strength"]
        if changes.get("face_filter", "none") == "none" or type(strength) is not int or not 0 <= strength <= 100:
            return False
    if "style" in changes and (not isinstance(changes["style"], str) or changes["style"] not in LOOKS):
        return False
    if "filter" in changes and changes["filter"] not in ("none", *IMAGE_PRESETS):
        return False
    if "filter_strength" in changes:
        strength = changes["filter_strength"]
        if not changes.get("filter") or changes["filter"] == "none" or type(strength) is not int or not 0 <= strength <= 100:
            return False
    if "hsl" in changes:
        bands = changes["hsl"]
        if not isinstance(bands, dict) or not bands or bands.keys() - set(BANDS):
            return False
        for values in bands.values():
            if not isinstance(values, dict) or not values or values.keys() - HSL_RANGES.keys():
                return False
            if any(type(v) is not int or abs(v) > HSL_RANGES[k] for k, v in values.items()):
                return False
    if "curves" in changes:
        curves = changes["curves"]
        if not isinstance(curves, dict) or not curves or curves.keys() - set(CHANNELS):
            return False
        for values in curves.values():
            if not isinstance(values, list) or len(values) != len(CURVE_X):
                return False
            if any(type(v) is not int or not 0 <= v <= 255 for v in values):
                return False
    return True


def color_recipe(original, edits, changes):
    tone = ColorAnalysis(original).fit(edits, LOOKS[changes["style"]]) if "style" in changes else edits.tone
    bands = list(tone.hsl)
    for name, values in changes.get("hsl", {}).items():
        slot = BANDS.index(name)
        bands[slot] = tuple(values.get(key, old) for key, old in zip(HSL_RANGES, bands[slot]))
    curves = changes.get("curves", {})
    tone = replace(tone, hsl=tuple(bands), curve=tuple(curves.get("master", tone.curve)), channel_curves=tuple(
        tuple(curves.get(channel, old)) for channel, old in zip(CHANNELS[1:], tone.channel_curves)))
    target = replace(edits, tone=tone)
    if "filter" in changes:
        preset = changes["filter"]
        target = replace(target, image_filter=FilterSettings() if preset == "none" else
                         FilterSettings(preset, changes.get("filter_strength", 100)))
    if "face_filter" in changes:
        preset = changes["face_filter"]
        target = replace(target, face_filter=FilterSettings() if preset == "none" else
                         FilterSettings(preset, changes.get("face_filter_strength", 100)))
    return target
