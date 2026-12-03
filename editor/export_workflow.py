from os.path import abspath
from pathlib import Path

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QMessageBox

from .batch_dialog import BatchExportDialog
from .export_dialog import ExportDialog
from .i18n import tr
from .pipeline import EditSettings


def choose_export(parent, original, edits, pool, source, face_analysis, *, initial=None):
    dialog = ExportDialog(original, edits, pool, parent, face_analysis=face_analysis, initial=initial)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    image_format, _, _ = dialog.options()
    data = dialog.data
    dialog.deleteLater()
    if not accepted or data is None:
        return None

    extensions = (".jpg", ".jpeg") if image_format == b"jpeg" else (".png",)
    file_type = "JPEG (*.jpg *.jpeg)" if image_format == b"jpeg" else "PNG (*.png)"
    suggestion = source.with_name(f"{source.stem}-edited{extensions[0]}")
    picker = QFileDialog(parent, tr("保存图片"), str(suggestion.parent), file_type)
    picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    picker.setDefaultSuffix(extensions[0][1:])
    picker.selectFile(suggestion.name)
    try:
        while picker.exec() == QDialog.DialogCode.Accepted:
            filenames = picker.selectedFiles()
            if not filenames:
                break
            path = Path(filenames[0])
            if path.suffix.lower() not in extensions:
                QMessageBox.warning(parent, tr("文件扩展名不匹配"),
                                    tr("请选择 {extensions} 文件名。", extensions=tr(" 或 ").join(extensions)))
            elif path.resolve() == source.resolve():
                QMessageBox.warning(parent, tr("请选择其他文件名"), tr("导出文件需与当前打开的原图使用不同路径。"))
            else:
                return path, data
        return None
    finally:
        picker.deleteLater()


class ExportQueue:
    def __init__(self):
        self.entries: dict[Path, EditSettings] = {}

    @staticmethod
    def source_key(source: Path | None) -> Path | None:
        return Path(abspath(source)) if source is not None else None

    def enqueue(self, source: Path, edits: EditSettings) -> bool:
        key = self.source_key(source)
        updated = key in self.entries
        self.entries[key] = edits
        return updated

    def contains(self, source, edits) -> bool:
        return self.entries.get(self.source_key(source)) == edits

    def show(self, parent, pool, source, *, initial=None, current=None):
        dialog = BatchExportDialog(pool, current, {}, (), source, parent, queue=self.entries, initial=initial)
        try:
            dialog.exec()
            return dialog.exported.get(self.source_key(source)), len(dialog.exported), len(dialog.failed)
        finally:
            dialog.deleteLater()

    def confirm_close(self, confirm) -> bool:
        if not self.entries:
            return True
        buttons = QDialogButtonBox.StandardButton
        choice = confirm(
            tr("退出 ShowPicture"),
            tr("导出队列还有 {count} 张图片，退出后队列将清空。是否退出？", count=len(self.entries)),
            {buttons.Discard: tr("退出"), buttons.Cancel: tr("取消")},
            default=buttons.Cancel,
        )
        return choice == buttons.Discard


def queue_summary(remaining, exported, failed):
    if not remaining:
        return tr("导出队列已完成 · 成功 {count} 张", count=exported) if exported else tr("导出队列已清空")
    results = [tr("待处理 {count} 张", count=remaining)]
    if exported:
        results.append(tr("成功 {count}", count=exported))
    if failed:
        results.append(tr("失败 {count}", count=failed))
    return " · ".join(results)
