from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSaveFile
from PySide6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter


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
