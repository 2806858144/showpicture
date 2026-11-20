import cv2
from PySide6.QtCore import QBuffer, QIODevice, QObject, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QImageReader

from fileio.images import encode_image, save_encoded, save_image, to_qimage
from .pipeline import render_image


class RenderSignals(QObject):
    finished = Signal(int, object, int, str)


def brightness_histogram(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cv2.calcHist([gray], [0], None, [256], [0, 256]).ravel()


class RenderTask(QRunnable):
    def __init__(self, revision, original, settings, path=None, encoded=None, *, full_preview=False):
        super().__init__()
        self.revision = revision
        self.original = original
        self.settings = settings
        self.path = path
        self.encoded = encoded
        self.full_preview = full_preview
        self.signals = RenderSignals()

    def run(self):
        try:
            faces = 0
            if self.encoded is not None:
                save_encoded(self.encoded, self.path)
                output = self.path
            else:
                result, faces = render_image(
                    self.original, self.settings, preview=self.path is None and not self.full_preview,
                    include_overlays=self.path is not None,
                )
                if self.path is None:
                    output = to_qimage(result), brightness_histogram(result)
                else:
                    save_image(result, self.path)
                    output = self.path
            self.signals.finished.emit(self.revision, output, faces, "")
        except Exception as error:
            self.signals.finished.emit(self.revision, None, 0, str(error))


class ExportPreviewSignals(QObject):
    finished = Signal(object, object, object, str)


class ExportPreviewTask(QRunnable):
    def __init__(self, original, settings, image, image_format, quality):
        super().__init__()
        self.original = original
        self.settings = settings
        self.image = image
        self.image_format = image_format
        self.quality = quality
        self.signals = ExportPreviewSignals()

    def run(self):
        image = self.image
        try:
            if image is None:
                rendered, _ = render_image(self.original, self.settings, preview=False)
                image = to_qimage(rendered)
            data = encode_image(image, self.image_format, self.quality)
            size = image.size()
            if size.width() > 480 or size.height() > 240:
                size.scale(QSize(480, 240), Qt.AspectRatioMode.KeepAspectRatio)
                size = size.expandedTo(QSize(1, 1))
            buffer = QBuffer()
            buffer.setData(data)
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer, self.image_format)
            reader.setScaledSize(size)
            thumbnail = reader.read()
            if thumbnail.isNull():
                raise ValueError(reader.errorString())
            self.signals.finished.emit(image, data, thumbnail, "")
        except Exception as error:
            self.signals.finished.emit(image, None, None, str(error))
