from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QVBoxLayout,
)

from fileio.images import format_file_size
from .assistant_export import requested_size
from .i18n import tr
from .pipeline import output_size
from .theme import DARK
from .widgets import DropdownBox, StepSpinBox, checkerboard_brush
from .worker import ExportPreviewTask


class ExportDialog(QDialog):
    def __init__(self, original, settings, pool, parent=None, *, face_analysis=None, initial=None):
        super().__init__(parent)
        self.setWindowTitle(tr("导出图片"))
        self.original = original
        self.settings = settings
        self.pool = pool
        self.face_analysis = face_analysis
        self.colors = getattr(parent, "colors", DARK)
        self.image = None
        self.data = None
        self.task = None
        self.pending_options = None
        self.transparent_size = None
        self.closed = False

        self.format = DropdownBox()
        self.format.setAccessibleName(tr("文件格式"))
        self.format.addItem("PNG", b"png")
        self.format.addItem("JPEG", b"jpeg")
        self.jpeg_background_notice = QLabel(tr("透明区域将填充为白色"))
        self.jpeg_background_notice.setObjectName("fileInfo")
        format_options = QVBoxLayout()
        format_options.addWidget(self.format)
        format_options.addWidget(self.jpeg_background_notice)
        self.quality = StepSpinBox()
        self.quality.setAccessibleName(tr("JPEG 质量"))
        self.quality.setRange(1, 100)
        self.quality.setValue(95)
        self.scale = DropdownBox()
        self.scale.setAccessibleName(tr("输出缩放比例"))
        self.scale.addItem("100%", 100)
        self.scale.addItem("50%", 50)
        self.scale.addItem(tr("自定义"))
        self.custom_scale = StepSpinBox()
        self.custom_scale.setAccessibleName(tr("自定义缩放百分比"))
        self.custom_scale.setRange(1, 100)
        self.custom_scale.setSuffix("%")
        self.custom_scale.setValue(75)
        self.dimensions = QLabel()
        self.dimensions.setObjectName("fileInfo")
        scale_controls = QHBoxLayout()
        scale_controls.addWidget(self.scale, 1)
        scale_controls.addWidget(self.custom_scale, 1)
        scale_options = QVBoxLayout()
        scale_options.addLayout(scale_controls)
        scale_options.addWidget(self.dimensions)
        self.preview = QLabel(tr("正在生成导出预览…"))
        self.preview.setObjectName("exportPreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        unit = self.fontMetrics().height()
        self.preview.setMinimumSize(QSize(unit * 24, unit * 13))
        self.size_label = QLabel(tr("正在计算…"))
        height, width = original.shape[:2]
        self.full_size = output_size(width, height, settings)
        initial = initial or {}
        self.format.setCurrentIndex(1 if initial.get("format") == "jpeg" else 0)
        self.quality.setValue(initial.get("quality", 95))
        self.requested_dimensions = requested_size(*self.full_size, initial)
        if self.requested_dimensions:
            w, h = self.requested_dimensions
            self.scale.addItem(f"{w} × {h}", "pixels")
            self.scale.setCurrentIndex(self.scale.count() - 1)
        self.form = QFormLayout()
        self.form.addRow(tr("文件格式"), format_options)
        self.form.addRow(tr("JPEG 质量"), self.quality)
        self.form.addRow(tr("输出尺寸"), scale_options)
        self.form.addRow(tr("文件大小"), self.size_label)

        buttons = QDialogButtonBox()
        self.save_button = buttons.addButton(tr("选择保存位置…"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setObjectName("primary")
        self.save_button.setEnabled(False)
        buttons.addButton(tr("取消"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.preview)
        layout.addLayout(self.form)
        layout.addWidget(buttons)

        self.timer = QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.prepare_preview)
        self.format.currentIndexChanged.connect(self.schedule_preview)
        self.quality.valueChanged.connect(self.schedule_preview)
        self.scale.currentIndexChanged.connect(self.schedule_preview)
        self.custom_scale.valueChanged.connect(self.schedule_preview)
        self.schedule_preview()
        self.prepare_preview()

    def options(self) -> tuple[bytes, int, tuple[int, int]]:
        image_format = self.format.currentData()
        quality = self.quality.value() if image_format == b"jpeg" else 0
        percent = self.scale.currentData()
        if percent == "pixels":
            return image_format, quality, self.requested_dimensions
        if percent is None:
            percent = self.custom_scale.value()
        width, height = self.full_size
        dimensions = max(1, round(width * percent / 100)), max(1, round(height * percent / 100))
        return image_format, quality, dimensions

    def schedule_preview(self) -> None:
        image_format, _, dimensions = self.options()
        self.form.setRowVisible(self.quality, image_format == b"jpeg")
        self.update_jpeg_notice(image_format, dimensions)
        self.custom_scale.setVisible(self.scale.currentData() is None)
        width, height = dimensions
        self.dimensions.setText(tr("{width} × {height} 像素", width=width, height=height))
        self.data = None
        self.save_button.setEnabled(False)
        self.size_label.setText(tr("正在计算…"))
        self.size_label.setToolTip("")
        self.timer.start()

    def update_jpeg_notice(self, image_format, dimensions) -> None:
        self.jpeg_background_notice.setVisible(image_format == b"jpeg" and dimensions == self.transparent_size)

    def prepare_preview(self) -> None:
        self.timer.stop()
        if self.task is not None:
            return
        self.pending_options = self.options()
        self.task = ExportPreviewTask(self.original, self.settings, self.image, *self.pending_options,
                                      face_analysis=self.face_analysis)
        self.task.signals.finished.connect(self.finish_preview)
        self.pool.start(self.task)

    def finish_preview(self, image, data, thumbnail, transparent, error) -> None:
        self.task = None
        if self.closed:
            return
        self.image = image
        if not error:
            self.transparent_size = self.pending_options[2] if transparent else None
        options = self.options()
        self.update_jpeg_notice(options[0], options[2])
        if self.pending_options != options:
            if not self.timer.isActive():
                self.prepare_preview()
            return
        self.timer.stop()
        if error:
            self.preview.setText(tr("无法生成导出预览"))
            self.size_label.setText(tr("编码失败"))
            self.size_label.setToolTip(tr(error))
            return
        self.data = data
        if thumbnail.hasAlphaChannel():
            pixmap = QPixmap(thumbnail.size())
            painter = QPainter(pixmap)
            painter.fillRect(pixmap.rect(), checkerboard_brush(self.colors["checker_light"], self.colors["checker_dark"]))
            painter.drawImage(0, 0, thumbnail)
            painter.end()
        else:
            pixmap = QPixmap.fromImage(thumbnail)
        self.preview.setPixmap(pixmap)
        self.size_label.setText(tr("约 {size}", size=format_file_size(data.size())))
        self.size_label.setToolTip(tr("{size:,} 字节", size=data.size()))
        self.save_button.setEnabled(True)

    def done(self, result: int) -> None:
        self.closed = True
        self.timer.stop()
        super().done(result)
