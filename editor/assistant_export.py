"""Validate requested export options before opening the editor's export review."""


def export_schema():
    return {"type": "object", "required": ["target"], "additionalProperties": False, "properties": {
        "target": {"type": "string", "enum": ["current", "queue"]},
        "format": {"type": "string", "enum": ["png", "jpeg"]},
        "quality": {"type": "integer", "minimum": 1, "maximum": 100},
        "long_edge": {"type": "integer", "minimum": 1, "maximum": 12000},
        "width": {"type": "integer", "minimum": 1, "maximum": 12000},
        "height": {"type": "integer", "minimum": 1, "maximum": 12000},
        "copy_current_tone": {"type": "boolean"},
    }}


def valid_export(changes):
    if changes.keys() - export_schema()["properties"].keys() or changes.get("target") not in ("current", "queue"):
        return False
    if changes.get("format", "png") not in ("png", "jpeg"):
        return False
    if "quality" in changes and (changes.get("format") != "jpeg" or type(changes["quality"]) is not int
                                 or not 1 <= changes["quality"] <= 100):
        return False
    if "copy_current_tone" in changes and (changes["target"] != "queue" or type(changes["copy_current_tone"]) is not bool):
        return False
    if ("width" in changes) != ("height" in changes):
        return False
    if "width" in changes and ("long_edge" in changes or changes["target"] != "current"):
        return False
    return all(type(changes[k]) is int and 1 <= changes[k] <= 12000
               for k in ("width", "height", "long_edge") if k in changes)


def requested_size(width, height, changes):
    if "long_edge" in changes:
        scale = changes["long_edge"] / max(width, height)
        return max(1, round(width * scale)), max(1, round(height * scale))
    if "width" in changes:
        w, h = changes["width"], changes["height"]
        if abs(h - w * height / width) > .5 and abs(w - h * width / height) > .5:
            raise ValueError("指定的像素尺寸与当前画幅比例不一致，请先裁剪或改用长边尺寸。")
        return w, h
    return None
