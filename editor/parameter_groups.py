from dataclasses import replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QWidget

from .i18n import tr
from .widgets import CheckBox


BACKGROUND_COLOR = "cutout.color"
TOOL_GROUPS = (
    ("构图", ("rotation", "crop", "crop_ratio", "geometry", "rotation_angle", "crop_rotation_corners")),
    ("调色", ("tone",)),
    ("细节", ("denoise", "smooth", "sharpen", "dehaze", "beauty")),
    ("滤镜", ("image_filter", "face_filter")),
    ("文字", ("texts",)),
    ("局部调色", ("local_masks",)),
    ("背景填充色", (BACKGROUND_COLOR,)),
)


def group_names(parameters):
    return tr("、").join(tr(label) for label, fields in TOOL_GROUPS if any(field in parameters for field in fields))


def apply_parameters(edits, parameters):
    if BACKGROUND_COLOR not in parameters:
        return replace(edits, **parameters)
    values = parameters.copy()
    values["cutout"] = replace(edits.cutout, color=values.pop(BACKGROUND_COLOR))
    return replace(edits, **values)


class ParameterGroups(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.groups = []
        for index, (label, fields) in enumerate(TOOL_GROUPS):
            checkbox = CheckBox(tr(label))
            checkbox.setChecked(label in ("调色", "滤镜"))
            checkbox.toggled.connect(lambda _: self.changed.emit())
            self.groups.append((checkbox, fields))
            layout.addWidget(checkbox, index // 3, index % 3)

    def has_selection(self):
        return any(box.isChecked() for box, _ in self.groups)

    def capture(self, edits):
        return {field: edits.cutout.color if field == BACKGROUND_COLOR else getattr(edits, field)
                for box, fields in self.groups if box.isChecked() for field in fields}
