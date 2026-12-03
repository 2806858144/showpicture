"""Local model bookmarks and bounded summaries of earlier requests."""
import json

from filters.presets import IMAGE_PRESETS
from .assistant_client import endpoint
from .i18n import tr


def load_profiles(preferences, active=None, *, key="assistant/profiles"):
    try:
        stored = json.loads(preferences.value(key, "[]", type=str))
    except (ValueError, RecursionError):
        stored = []
    profiles = []
    for entry in [active, *(stored if isinstance(stored, list) else [])]:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            continue
        address, model = entry
        if not isinstance(address, str) or not isinstance(model, str) or not model.strip():
            continue
        try:
            profile = endpoint(address), model.strip()
        except ValueError:
            continue
        if profile not in profiles:
            profiles.append(profile)
    return profiles


def earlier_requests(messages, end):
    """Compact the prefix only, so editing an old message excludes its abandoned branch."""
    if end <= 0:
        return None
    recent_by_action = {}
    decisions = []
    for index in range(0, end - 1, 2):
        user, assistant = messages[index:index + 2]
        try:
            plan = json.loads(assistant["content"])
            action = plan["action"]
            if plan.get("outcome"):
                decisions.append({"request":user["content"][:180], "proposal":str(plan.get("message",""))[:200],
                                  "outcome":plan["outcome"]})
        except (KeyError, ValueError, TypeError):
            action = "chat"
        recent_by_action.pop(action, None)
        recent_by_action[action] = user["content"][:180]
    summary = {"first_request": messages[0]["content"][:180], "turn_count": end // 2,
               "recent_requests_by_action": dict(list(recent_by_action.items())[-8:])}
    if decisions:
        summary["recent_choices"] = decisions[-4:]
    return summary

class ChoicePreferences:
    """Count comparable choices locally. Only confirmed suggestions become preferences."""

    def __init__(self):
        self.streaks = {}

    def third_choice(self, name, choice):
        previous, count = self.streaks.get(name, (None, 0))
        count = count + 1 if choice == previous else 1
        self.streaks[name] = choice, count
        return count == 3

    def observe(self, choices, selected):
        if len(choices) < 2:
            return []
        suggestions = []
        dimensions = (
            ("beauty", [edit.beauty for edit in choices], "倾向较轻的磨皮，保留肤质", "倾向较强的磨皮"),
            ("sharpen", [edit.sharpen for edit in choices], "倾向较轻的锐化", "倾向较强的锐化"),
            ("temperature", [edit.tone.temperature for edit in choices], "倾向较冷的色调", "倾向较暖的色调"),
        )
        for name, values, lower, higher in dimensions:
            others = values[:selected] + values[selected + 1:]
            if max(values) - min(values) < 5:
                continue
            value = values[selected]
            label = lower if value <= min(others) - 5 else higher if value >= max(others) + 5 else None
            if label is None:
                self.streaks.pop(name, None)
                continue
            if self.third_choice(name, label):
                suggestions.append(label)
        presets = [edit.image_filter.preset_id for edit in choices]
        if len(set(presets)) > 1:
            preset = presets[selected]
            if presets.count(preset) != 1 or preset not in IMAGE_PRESETS:
                self.streaks.pop("filter", None)
            elif self.third_choice("filter", preset):
                suggestions.append(tr("偏好「{name}」滤镜", name=tr(IMAGE_PRESETS[preset].name)))
        return suggestions
