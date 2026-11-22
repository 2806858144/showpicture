import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSaveFile, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter


IMAGE_FILTER = "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;所有文件 (*)"


def format_file_size(size: int) -> str:
    if size < 1024:
        return f"{size} 字节"
    if size < 1024 ** 2:
        return f"{size / 1024:,.1f} KiB"
    return f"{size / 1024 ** 2:,.1f} MiB"


def to_array(image: QImage) -> np.ndarray:
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(rgb.constBits(), dtype=np.uint8).reshape(rgb.height(), rgb.bytesPerLine())
    return rows[:, : rgb.width() * 3].reshape(rgb.height(), rgb.width(), 3).copy()


def to_qimage(rgb: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(rgb)
    height, width = rgb.shape[:2]
    return QImage(rgb.data, width, height, rgb.strides[0], QImage.Format.Format_RGB888).copy()


def load_image(path: str) -> np.ndarray:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    if image.hasAlphaChannel():
        background = QImage(image.size(), QImage.Format.Format_RGB32)
        background.fill(QColor("white"))
        painter = QPainter(background)
        painter.drawImage(0, 0, image)
        painter.end()
        image = background
    return to_array(image)


def save_image(image: np.ndarray, path: str) -> None:
    formats = {".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg"}
    image_format = formats.get(Path(path).suffix.lower())
    if image_format is None:
        raise ValueError("请选择 PNG 或 JPEG 文件名。")
    save_encoded(encode_image(to_qimage(image), image_format, 95), path)


def encode_image(image: QImage, image_format: bytes, quality: int) -> QByteArray:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buffer, image_format)
    if image_format == b"jpeg":
        writer.setQuality(quality)
    if not writer.write(image):
        raise OSError(writer.errorString())
    return buffer.data()


def scale_image(image: QImage, dimensions: QSize) -> QImage:
    if image.size() == dimensions:
        return image
    result = image.scaled(dimensions, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if result.isNull():
        raise ValueError("无法创建所选尺寸的输出图像。")
    return result


def save_encoded(data: QByteArray, path: str) -> None:
    file = QSaveFile(path)
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    if file.write(data) != data.size():
        error = file.errorString()
        file.cancelWriting()
        raise OSError(error)
    if not file.commit():
        raise OSError(file.errorString())


def save_new_encoded(data: QByteArray, path: Path) -> None:
    # Publish a complete file without replacing an existing name, even if another writer took it.
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".showpicture-", delete=False) as file:
            temporary = Path(file.name)
            file.write(bytes(data))
        if os.name == "nt":
            temporary.rename(path)
            temporary = None
        else:
            os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
