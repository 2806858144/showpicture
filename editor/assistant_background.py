from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Slot

from cutout.matte import CutoutSettings
from cutout.panel import BACKGROUND_PRESETS
from .i18n import tr
from .worker import RenderTask


class BackgroundEdit(QObject):
    """Prepare a matte and a displayable preview before recording one edit."""

    def __init__(self, panel, color, before, revision, done):
        super().__init__(panel)
        self.panel = panel
        self.editor = panel.editor
        self.before = before
        self.scope_revision = revision
        self.restore_original = color == "original"
        self.color = tuple(bytes.fromhex(color[1:])) if color.startswith("#") else None
        self.caption = ("原背景" if self.restore_original else
                        next((name for name, rgb in BACKGROUND_PRESETS if rgb == self.color), color))
        self.target = before
        self.done = done
        self.hidden_strokes = self.editor.repair_effects_hidden

    def current(self):
        return self.panel.background_job is self and not self.editor.closing

    def valid(self):
        if not self.current():
            return False
        if (self.before != self.editor.current_edits or self.scope_revision != self.panel.scope_revision
                or self.hidden_strokes != self.editor.repair_effects_hidden
                or self.editor.edit_history.group_start is not None):
            self.finish(tr("编辑状态已改变，请重新发送换底请求。"))
            return False
        return True

    def start(self):
        if not self.valid():
            return
        if self.editor.cutout_task is not None:
            self.finish(tr("已有抠图任务正在处理，请完成后重试。"))
        elif self.restore_original or self.before.cutout.matte_png or self.editor.source_has_alpha:
            self.prepare_preview(self.before.cutout.matte_png, "")
        else:
            self.editor.start_cutout(self.color, on_result=self.prepare_preview)
            self.show_stage()

    def show_stage(self):
        if self.current() and self.editor.cutout.stage is not None:
            self.panel.conversation.set_wait_stage("正在{stage}…", stage=self.editor.cutout.stage.value)

    def prepare_preview(self, matte, error):
        if not self.valid():
            return
        if error:
            self.finish(tr(error))
            return
        cutout = CutoutSettings() if self.restore_original else replace(self.before.cutout, matte_png=matte, color=self.color)
        self.target = replace(self.before, cutout=cutout)
        if self.target == self.before:
            self.finish("")
            return
        self.panel.conversation.set_wait_stage("正在生成换底预览…")
        self.render_preview()

    def render_preview(self):
        preview = replace(self.target, repair_strokes=()) if self.hidden_strokes else self.target
        self.render = RenderTask(0, self.editor.original, preview, face_analysis=self.editor.face_analysis,
                                 split_comparison=self.editor.split_compare.isChecked())
        self.render.signals.finished.connect(self.preview_ready)
        self.editor.pool.start(self.render)

    @Slot(int, object, int, str)
    def preview_ready(self, _, output, faces, error):
        if not self.valid():
            return
        if error:
            self.finish(tr("换底预览失败：{reason}", reason=error))
            return
        self.commit(output, faces)

    def commit(self, output, faces):
        if not self.valid():
            return
        editor = self.editor
        if editor.cutout_task is not None:
            self.finish(tr("已有抠图任务正在处理，请完成后重试。"))
            return
        if editor.split_compare.isChecked() and output[2] is None:
            self.render_preview()
            return
        if editor.preview_task is not None or editor.compare.comparing:
            QTimer.singleShot(40, self, lambda: self.commit(output, faces))
            return
        editor.apply_prepared_preview(self.target, self.render, output, faces)
        self.finish("")

    def finish(self, error):
        self.panel.background_job = None
        self.done(self, error)
        self.deleteLater()

    def cancel(self):
        self.editor.cancel_cutout(self.prepare_preview)
        self.panel.background_job = None
        self.deleteLater()
