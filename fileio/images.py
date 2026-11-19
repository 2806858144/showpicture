from pathlib import Path

import numpy as np
from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter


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
    file = QSaveFile(path)
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    writer = QImageWriter(file, image_format)
    if image_format == b"jpeg":
        writer.setQuality(95)
    if not writer.write(to_qimage(image)):
        file.cancelWriting()
        raise OSError(writer.errorString())
    if not file.commit():
        raise OSError(file.errorString())
