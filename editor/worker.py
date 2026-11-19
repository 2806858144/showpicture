from PySide6.QtCore import QObject, QRunnable, Signal

from fileio.images import save_image, to_qimage
from .pipeline import render_image


class RenderSignals(QObject):
    finished = Signal(int, object, int, str)


class RenderTask(QRunnable):
    def __init__(self, revision, original, settings, path=None):
        super().__init__()
        self.revision = revision
        self.original = original
        self.settings = settings
        self.path = path
        self.signals = RenderSignals()

    def run(self):
        try:
            result, faces = render_image(self.original, self.settings, preview=self.path is None)
            if self.path is None:
                output = to_qimage(result)
            else:
                save_image(result, self.path)
                output = self.path
            self.signals.finished.emit(self.revision, output, faces, "")
        except Exception as error:
            self.signals.finished.emit(self.revision, None, 0, str(error))
