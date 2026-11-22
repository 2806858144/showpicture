from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox, QVBoxLayout,
)

from .pipeline import output_size
from .worker import ExportPreviewTask


class ExportDialog(QDialog):
    def __init__(self, original, settings, pool, parent=None, *, face_analysis=None):
        super().__init__(parent)
        self.setWindowTitle("导出图片")
        self.original = original
        self.settings = settings
        self.pool = pool
        self.face_analysis = face_analysis
        self.image = None
        self.data = None
        self.task = None
        self.pending_options = None
        self.closed = False

        self.format = QComboBox()
        self.format.addItem("PNG", b"png")
        self.format.addItem("JPEG", b"jpeg")
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(95)
        self.preview = QLabel("正在生成导出预览…")
        self.preview.setObjectName("exportPreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        unit = self.fontMetrics().height()
        self.preview.setMinimumSize(QSize(unit * 24, unit * 13))
        self.size_label = QLabel("正在计算…")
        height, width = original.shape[:2]
        width, height = output_size(width, height, settings)
        options = QFormLayout()
        options.addRow("文件格式", self.format)
        options.addRow("JPEG 质量", self.quality)
        options.addRow("输出尺寸", QLabel(f"{width} × {height} 像素"))
        options.addRow("文件大小", self.size_label)

        buttons = QDialogButtonBox()
        self.save_button = buttons.addButton("选择保存位置…", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setObjectName("primary")
        self.save_button.setEnabled(False)
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.preview)
        layout.addLayout(options)
        layout.addWidget(buttons)

        self.timer = QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.prepare_preview)
        self.format.currentIndexChanged.connect(self.schedule_preview)
        self.quality.valueChanged.connect(self.schedule_preview)
        self.schedule_preview()
        self.prepare_preview()

    def options(self) -> tuple[bytes, int]:
        image_format = self.format.currentData()
        return image_format, self.quality.value() if image_format == b"jpeg" else 0

    def schedule_preview(self) -> None:
        self.quality.setEnabled(self.format.currentData() == b"jpeg")
        self.data = None
        self.save_button.setEnabled(False)
        self.size_label.setText("正在计算…")
        self.timer.start()

    def prepare_preview(self) -> None:
        self.timer.stop()
        if self.task is not None:
            return
        self.pending_options = self.options()
        self.task = ExportPreviewTask(self.original, self.settings, self.image, *self.pending_options,
                                      face_analysis=self.face_analysis)
        self.task.signals.finished.connect(self.finish_preview)
        self.pool.start(self.task)

    def finish_preview(self, image, data, thumbnail, error) -> None:
        self.task = None
        if self.closed:
            return
        self.image = image
        if self.pending_options != self.options():
            if not self.timer.isActive():
                self.prepare_preview()
            return
        self.timer.stop()
        if error:
            self.preview.setText("无法生成导出预览")
            self.size_label.setText("编码失败")
            self.size_label.setToolTip(error)
            return
        self.data = data
        self.preview.setPixmap(QPixmap.fromImage(thumbnail))
        unit = "MiB" if data.size() >= 1024 ** 2 else "KiB"
        divisor = 1024 ** 2 if unit == "MiB" else 1024
        size = f"{data.size() / divisor:,.1f} {unit}" if data.size() >= 1024 else f"{data.size()} 字节"
        self.size_label.setText(size)
        self.size_label.setToolTip(f"{data.size():,} 字节")
        self.save_button.setEnabled(True)

    def done(self, result: int) -> None:
        self.closed = True
        self.timer.stop()
        super().done(result)
