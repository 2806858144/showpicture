from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QMessageBox

from fileio.drafts import DRAFT_FILTER, DRAFT_SUFFIX, load_draft, save_draft
from fileio.images import IMAGE_FILTER
from .i18n import tr
from .pipeline import EditSettings


@dataclass
class DraftSession:
    path: Path | None = None
    saved_edits: EditSettings = field(default_factory=EditSettings)
    source_changed: bool = False

    @classmethod
    def open_document(cls, parent, requested: Path) -> tuple[Path, "DraftSession"] | None:
        if requested.suffix.lower() != DRAFT_SUFFIX:
            return requested, cls()
        source, edits = load_draft(requested)
        if source.is_file():
            return source, cls(requested, edits)
        located, _ = QFileDialog.getOpenFileName(
            parent, tr("重新定位原图 · {file}", file=source.name), str(requested.parent), tr(IMAGE_FILTER),
        )
        if not located:
            return None
        return Path(located).absolute(), cls(requested, edits, source_changed=True)

    def is_dirty(self, edits: EditSettings) -> bool:
        return self.source_changed or edits != self.saved_edits

    def save(self, parent, source: Path, snapshot) -> bool:
        path = self.path
        if path is None:
            suggestion = source.with_suffix(DRAFT_SUFFIX)
            picker = QFileDialog(parent, tr("保存草稿"), str(suggestion.parent), tr(DRAFT_FILTER))
            picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            picker.setDefaultSuffix(DRAFT_SUFFIX[1:])
            picker.selectFile(suggestion.name)
            accepted = picker.exec() == QDialog.DialogCode.Accepted
            filenames = picker.selectedFiles() if accepted else []
            picker.deleteLater()
            if not filenames:
                return False
            path = Path(filenames[0]).absolute()
        edits = snapshot()
        try:
            save_draft(path, source, edits)
        except (OSError, ValueError) as error:
            QMessageBox.warning(parent, tr("保存草稿失败"), tr(str(error)))
            return False
        self.path = path
        self.saved_edits = edits
        self.source_changed = False
        return True

    def confirm_leave(self, edits, confirm, save) -> bool:
        if not self.is_dirty(edits):
            return True
        buttons = QDialogButtonBox.StandardButton
        choice = confirm(
            tr("保存草稿"), tr("当前编辑有尚未保存到草稿的修改。是否保存？"),
            {buttons.Save: tr("保存草稿"), buttons.Discard: tr("放弃修改"), buttons.Cancel: tr("取消")},
            default=buttons.Save,
        )
        return save() if choice == buttons.Save else choice == buttons.Discard
