"""Compact document metadata for text-only assistant requests."""
from dataclasses import fields

from filters.presets import FACE_PRESETS, IMAGE_PRESETS
from tone.adjustments import CURVE_X, HUE_BANDS
from .pipeline import FULL_FRAME, EditSettings


def changed_fields(settings, *, omit=()):
    defaults = type(settings)()
    return {field.name: getattr(settings, field.name) for field in fields(settings)
            if field.name not in omit and getattr(settings, field.name) != getattr(defaults, field.name)}


def edit_summary(edits: EditSettings):
    summary = {}
    tone = changed_fields(edits.tone, omit=("hsl", "channel_curves"))
    bands = {str(center): values for (center, _), values in zip(HUE_BANDS, edits.tone.hsl) if any(values)}
    if bands:
        tone["hsl_by_hue_degrees"] = bands
    channels = {name: curve for name, curve in zip(("red", "green", "blue"), edits.tone.channel_curves)
                if curve != CURVE_X}
    if channels:
        tone["channel_curves"] = channels
    if tone:
        summary["global_tone"] = tone
    for name in ("smooth", "sharpen", "dehaze", "beauty", "denoise"):
        if value := getattr(edits, name):
            summary[name] = value
    for name, presets in (("image_filter", IMAGE_PRESETS), ("face_filter", FACE_PRESETS)):
        setting = getattr(edits, name)
        if preset := presets.get(setting.preset_id):
            summary[name] = {"name": preset.name, "strength": setting.strength}

    geometry = changed_fields(edits.geometry)
    if edits.rotation:
        geometry["clockwise_quarter_turns"] = edits.rotation
    if edits.rotation_angle:
        geometry["rotation_degrees"] = edits.rotation_angle
    if edits.crop_rotation_corners:
        geometry["crop_rotation_corners"] = True
    if edits.crop != FULL_FRAME:
        geometry["crop_ltrb_normalized"] = edits.crop
    if edits.crop_ratio:
        geometry["crop_ratio"] = edits.crop_ratio
    if geometry:
        summary["geometry"] = geometry

    if edits.texts:
        summary["text_layers"] = [
            {"number": i, "visible": t.visible, "position": t.custom_position or t.position,
             "size": t.size, "opacity": t.opacity, "color": t.color}
            for i, t in enumerate(edits.texts, 1)
        ]
    if edits.local_masks:
        summary["local_masks"] = [
            {**changed_fields(mask, omit=("subject_png",)), "number": i, "kind": mask.kind, "visible": mask.visible}
            for i, mask in enumerate(edits.local_masks, 1)
        ]
    if edits.repair_strokes:
        summary["repair_stroke_count"] = len(edits.repair_strokes)
    cutout = changed_fields(edits.cutout, omit=("matte_png", "color"))
    if edits.cutout.matte_png:
        cutout["has_subject_matte"] = True
    if edits.cutout.color is not None:
        cutout["background_color"] = "#%02X%02X%02X" % edits.cutout.color
    if cutout:
        summary["cutout"] = cutout
    return summary


class EditGuard:
    """Snapshot used across asynchronous reads, user confirmations and document writes."""

    def __init__(self, panel, edits, scope_revision):
        self.panel = panel
        editor = panel.editor
        self.source = editor.original
        self.revision = editor.revision
        self.edits = edits
        self.scope_revision = scope_revision
        self.hidden = editor.repair_effects_hidden

    def same_target(self):
        editor = self.panel.editor
        return (not editor.closing and editor.original is self.source
                and self.panel.scope_revision == self.scope_revision)

    def current(self, *, allow_preview_refresh=False):
        editor = self.panel.editor
        return (self.same_target() and (allow_preview_refresh or editor.revision == self.revision)
                and (self.source is None or editor.current_edits == self.edits)
                and editor.edit_history.group_start is None and editor.repair_effects_hidden == self.hidden)
