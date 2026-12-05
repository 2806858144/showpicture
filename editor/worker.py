from threading import Event

import cv2
from PySide6.QtCore import QBuffer, QIODevice, QObject, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QImage, QImageReader

from cutout.matte import adjusted_alpha, estimate_matte
from filters.presets import FACE_PRESETS, FilterSettings, thumbnail
from fileio.images import encode_image, has_transparency, rgb_on_white, save_encoded, save_image, scale_image, to_qimage
from geometry.operations import preview_size, resize_for_preview
from portrait.beauty import beautify_faces
from .pipeline import EditSettings, render_composition, render_image


class RenderSignals(QObject):
    finished = Signal(int, object, int, str)


class CutoutSignals(QObject):
    stage_changed = Signal(object)
    finished = Signal(str, str)


class ColorAnalysisSignals(QObject):
    finished = Signal(object, str)


class ColorAnalysisTask(QRunnable):
    def __init__(self, analysis, settings, operation):
        super().__init__()
        self.analysis = analysis
        self.settings = settings
        self.operation = operation
        self.signals = ColorAnalysisSignals()

    def run(self):
        try:
            result = self.operation(self.analysis, self.settings)
        except Exception as error:
            self.signals.finished.emit(None, str(error) or type(error).__name__)
        else:
            self.signals.finished.emit(result, "")


class CutoutTask(QRunnable):
    def __init__(self, original):
        super().__init__()
        self.original = original
        self.signals = CutoutSignals()
        self.cancelled = Event()

    def report_stage(self, stage):
        if self.cancelled.is_set():
            raise InterruptedError
        self.signals.stage_changed.emit(stage)

    def run(self):
        try:
            matte = "" if self.cancelled.is_set() else estimate_matte(self.original, self.report_stage)
        except Exception as error:
            self.signals.finished.emit("", str(error) or type(error).__name__)
        else:
            self.signals.finished.emit(matte, "")


def brightness_histogram(rgb):
    mask = (rgb[..., 3] != 0).astype("uint8") if rgb.shape[2] == 4 else None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cv2.calcHist([gray], [0], mask, [256], [0, 256]).ravel()


def matte_thumbnail(cutout):
    if not cutout.matte_png:
        return QImage()
    alpha = adjusted_alpha(*cutout.matte_key())
    size = preview_size(alpha.shape[1], alpha.shape[0], 256)
    thumbnail = cv2.resize(alpha, size, interpolation=cv2.INTER_AREA)
    return QImage(thumbnail.data, *size, thumbnail.strides[0], QImage.Format.Format_Grayscale8).copy()


class FaceThumbnailSignals(QObject):
    finished = Signal(object, object)


class FaceThumbnailTask(QRunnable):
    def __init__(self, source, face_analysis):
        super().__init__()
        self.source = source
        self.face_analysis = face_analysis
        self.signals = FaceThumbnailSignals()

    def run(self):
        previews = {}
        try:
            image = rgb_on_white(resize_for_preview(self.source, 480))
            height, width = image.shape[:2]
            faces = self.face_analysis.for_frame(EditSettings(), width, height)
            if len(faces):
                x, y, w, h = max(faces, key=lambda face: face[2] * face[3])[:4]
                left, right = max(0, int(x - w * 0.3)), min(width, int(x + w * 1.3))
                top, bottom = max(0, int(y - h * 0.2)), min(height, int(y + h * 1.2))
                if left < right and top < bottom:
                    for key in FACE_PRESETS:
                        filtered, _ = beautify_faces(image, 0, faces, face_filter=FilterSettings(key))
                        previews[key] = to_qimage(thumbnail(filtered[top:bottom, left:right]))
        except (cv2.error, OSError, ValueError):
            # Presets remain usable if their optional thumbnails cannot be generated.
            pass
        self.signals.finished.emit(self.source, previews)


INTERACTIVE_PREVIEW_EDGE = 720
STANDARD_PREVIEW_EDGE = 1200


class RenderTask(QRunnable):
    def __init__(self, revision, original, settings, path=None, encoded=None, *, full_preview=False,
                 interactive=False, fast_geometry=False, face_analysis=None, preview_cache=None,
                 split_comparison=False, before=None):
        super().__init__()
        self.revision = revision
        self.original = original
        self.settings = settings
        self.path = path
        self.encoded = encoded
        self.full_preview = full_preview
        self.interactive = interactive and not full_preview and path is None
        self.fast_geometry = fast_geometry and self.interactive
        self.max_preview_edge = INTERACTIVE_PREVIEW_EDGE if self.interactive else STANDARD_PREVIEW_EDGE
        self.face_analysis = face_analysis
        self.preview_cache = preview_cache
        self.split_comparison = split_comparison
        self.before = before
        self.signals = RenderSignals()

    def run(self):
        try:
            faces = 0
            if self.encoded is not None:
                save_encoded(self.encoded, self.path)
                output = self.path
            else:
                preview = self.path is None and not self.full_preview
                result, faces = render_image(
                    self.original, self.settings, preview=preview,
                    include_overlays=self.path is not None,
                    face_analysis=self.face_analysis,
                    preview_cache=self.preview_cache if self.path is None else None,
                    max_preview_edge=self.max_preview_edge,
                    fast_geometry=self.fast_geometry,
                )
                if self.path is None:
                    before = self.before
                    if self.split_comparison and before is None:
                        before = to_qimage(render_composition(
                            self.original, self.settings, preview=preview,
                            max_preview_edge=self.max_preview_edge,
                        ))
                    output = to_qimage(result), brightness_histogram(result), before, matte_thumbnail(self.settings.cutout)
                else:
                    save_image(result, self.path)
                    output = self.path
            self.signals.finished.emit(self.revision, output, faces, "")
        except Exception as error:
            self.signals.finished.emit(self.revision, None, 0, str(error))


class ExportPreviewSignals(QObject):
    finished = Signal(object, object, object, bool, str)


class ExportPreviewTask(QRunnable):
    def __init__(self, original, settings, image, image_format, quality, dimensions, *, face_analysis=None):
        super().__init__()
        self.original = original
        self.settings = settings
        self.image = image
        self.image_format = image_format
        self.quality = quality
        self.dimensions = QSize(*dimensions)
        self.face_analysis = face_analysis
        self.signals = ExportPreviewSignals()

    def run(self):
        image = self.image
        try:
            if image is None:
                rendered, _ = render_image(self.original, self.settings, preview=False,
                                           face_analysis=self.face_analysis)
                image = to_qimage(rendered)
            output = scale_image(image, self.dimensions)
            data = encode_image(output, self.image_format, self.quality)
            size = output.size()
            if size.width() > 480 or size.height() > 240:
                size.scale(QSize(480, 240), Qt.AspectRatioMode.KeepAspectRatio)
                size = size.expandedTo(QSize(1, 1))
            if self.image_format == b"png" and output.hasAlphaChannel():
                thumbnail = scale_image(output, size)
            else:
                buffer = QBuffer()
                buffer.setData(data)
                buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                reader = QImageReader(buffer, self.image_format)
                reader.setScaledSize(size)
                thumbnail = reader.read()
                if thumbnail.isNull():
                    raise ValueError(reader.errorString())
            self.signals.finished.emit(image, data, thumbnail, has_transparency(output), "")
        except Exception as error:
            self.signals.finished.emit(image, None, None, False, str(error))
