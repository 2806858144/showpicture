import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import cv2
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSaveFile, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter

from editor.i18n import tr
from geometry.operations import resize_image


IMAGE_FILTER = "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;所有文件 (*)"


def format_file_size(size: int) -> str:
    if size < 1024:
        return tr("{size} 字节", size=size)
    if size < 1024 ** 2:
        return f"{size / 1024:,.1f} KiB"
    return f"{size / 1024 ** 2:,.1f} MiB"


def to_array(image: QImage) -> np.ndarray:
    channels = 4 if image.hasAlphaChannel() else 3
    pixel_format = QImage.Format.Format_RGBA8888 if channels == 4 else QImage.Format.Format_RGB888
    pixels = image.convertToFormat(pixel_format)
    rows = np.frombuffer(pixels.constBits(), dtype=np.uint8).reshape(pixels.height(), pixels.bytesPerLine())
    return rows[:, :pixels.width() * channels].reshape(pixels.height(), pixels.width(), channels).copy()


def to_qimage(image: np.ndarray) -> QImage:
    pixels = np.ascontiguousarray(image)
    height, width, channels = pixels.shape
    pixel_format = QImage.Format.Format_RGBA8888 if channels == 4 else QImage.Format.Format_RGB888
    return QImage(pixels.data, width, height, pixels.strides[0], pixel_format).copy()


def load_image(path: str) -> np.ndarray:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    return to_array(image)


def flatten_on_white(image: QImage) -> QImage:
    if not image.hasAlphaChannel():
        return image
    background = QImage(image.size(), QImage.Format.Format_RGB32)
    background.fill(QColor("white"))
    painter = QPainter(background)
    painter.drawImage(0, 0, image)
    painter.end()
    return background


def has_transparency(image: QImage) -> bool:
    if not image.hasAlphaChannel() or image.isNull():
        return False
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    rows = np.frombuffer(rgba.constBits(), dtype=np.uint8).reshape(rgba.height(), rgba.bytesPerLine())
    return bool(rows[:, 3:rgba.width() * 4:4].min() < 255)


def rgb_on_white(image: np.ndarray) -> np.ndarray:
    return to_array(flatten_on_white(to_qimage(image))) if image.shape[2] == 4 else image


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
        image = flatten_on_white(image)
    if not writer.write(image):
        raise OSError(writer.errorString())
    return buffer.data()


def scale_image(image: QImage, dimensions: QSize) -> QImage:
    if image.size() == dimensions:
        return image
    if dimensions.isEmpty():
        raise ValueError("无法创建所选尺寸的输出图像。")
    if image.hasAlphaChannel():
        reducing = dimensions.width() <= image.width() and dimensions.height() <= image.height()
        interpolation = cv2.INTER_AREA if reducing else cv2.INTER_LINEAR
        return to_qimage(resize_image(to_array(image), (dimensions.width(), dimensions.height()), interpolation))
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
