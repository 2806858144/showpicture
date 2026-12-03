from dataclasses import dataclass
from math import ceil, cos, floor, radians, sin

import cv2
import numpy as np


CROP_RATIOS = ((1, 1), (4, 3), (16, 9), (3, 2), (7, 5))


@dataclass(frozen=True)
class Corrections:
    angle: float = 0
    horizontal: int = 0
    vertical: int = 0
    mirror_x: bool = False
    mirror_y: bool = False


def inverse_perspective(w: int, h: int, settings: Corrections) -> np.ndarray | None:
    if min(w, h) < 2 or not (settings.angle or settings.horizontal or settings.vertical):
        return None
    # Inverse mapping: contract the output rectangle into the source until all
    # four corners fit. A single resampling corrects tilt and keystone together.
    cx, cy = (w - 1) / 2, (h - 1) / 2
    theta = np.deg2rad(settings.angle)
    c, s = np.cos(theta), np.sin(theta)
    px, py = settings.horizontal / (400 * cx), settings.vertical / (400 * cy)
    scale = 1.0
    for x in (-cx, cx):
        for y in (-cy, cy):
            scale = max(scale, max(abs(c*x - s*y)/cx, abs(s*x + c*y)/cy) - px*x - py*y)
    center = np.array([[1, 0, cx], [0, 1, cy], [0, 0, 1]])
    warp = np.array([[c, -s, 0], [s, c, 0], [px, py, scale]])
    return center @ warp @ np.linalg.inv(center)


def correct_geometry(image: np.ndarray, settings: Corrections) -> np.ndarray:
    if settings.mirror_x:
        image = image[:, ::-1]
    if settings.mirror_y:
        image = image[::-1]
    h, w = image.shape[:2]
    matrix = inverse_perspective(w, h, settings)
    if matrix is None:
        return image
    return _resample(image, lambda source: cv2.warpPerspective(
        source, matrix, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE,
    ))


def rotate_right_angles(image: np.ndarray, quarter_turns: int) -> np.ndarray:
    return np.rot90(image, -quarter_turns)


def rotated_size(width: int, height: int, angle: float, *, crop_corners: bool = False) -> tuple[int, int]:
    if angle % 90 == 0:
        return (height, width) if angle % 180 else (width, height)
    c, s = abs(cos(radians(angle))), abs(sin(radians(angle)))
    if crop_corners:
        # Fit a centered rectangle of the same aspect ratio inside the rotated photo.
        # Measure from the outermost pixel centers to keep interpolation inside the photo.
        if min(width, height) == 1:
            return 1, 1
        x, y = width - 1, height - 1
        scale = min(x / (x * c + y * s), y / (x * s + y * c))
        return floor(x * scale) + 1, floor(y * scale) + 1
    return ceil(width * c + height * s), ceil(width * s + height * c)


def rotation_matrix(width: int, height: int, angle: float, *, crop_corners: bool = False):
    out_w, out_h = rotated_size(width, height, angle, crop_corners=crop_corners)
    matrix = cv2.getRotationMatrix2D(((width - 1) / 2, (height - 1) / 2), -angle, 1)
    matrix[:, 2] += ((out_w - width) / 2, (out_h - height) / 2)
    return matrix, (out_w, out_h)


def rotate_image(image: np.ndarray, angle: float, *, crop_corners: bool = False) -> np.ndarray:
    if angle % 90 == 0:
        return rotate_right_angles(image, int(angle // 90) % 4)
    height, width = image.shape[:2]
    matrix, size = rotation_matrix(width, height, angle, crop_corners=crop_corners)
    border = cv2.BORDER_REPLICATE if crop_corners else cv2.BORDER_CONSTANT
    return _resample(image, lambda source: cv2.warpAffine(source, matrix, size, borderMode=border))


def crop_bounds(width: int, height: int, box: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    left, top, right, bottom = box
    x1 = min(width - 1, round(left * width))
    y1 = min(height - 1, round(top * height))
    x2 = max(x1 + 1, round(right * width))
    y2 = max(y1 + 1, round(bottom * height))
    return x1, y1, x2, y2


def crop_to_box(image: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = crop_bounds(width, height, box)
    return image[y1:y2, x1:x2]


def preview_size(width: int, height: int, max_edge: int = 1200) -> tuple[int, int]:
    scale = min(1, max_edge / max(height, width))
    return max(1, round(width * scale)), max(1, round(height * scale))


def resize_for_preview(image: np.ndarray, max_edge: int = 1200) -> np.ndarray:
    height, width = image.shape[:2]
    return resize_image(image, preview_size(width, height, max_edge), cv2.INTER_AREA)


def resize_image(image: np.ndarray, size: tuple[int, int], interpolation: int) -> np.ndarray:
    if size == (image.shape[1], image.shape[0]):
        return image
    return _resample(image, lambda source: cv2.resize(source, size, interpolation=interpolation))


def _resample(image: np.ndarray, transform) -> np.ndarray:
    if image.shape[2] != 4:
        return transform(image)
    # Use 16 bits so multiplying by alpha retains 8-bit colors even at very low opacity.
    premultiplied = image.astype(np.uint16)
    premultiplied[..., :3] *= premultiplied[..., 3:]
    premultiplied[..., 3] *= 255
    result = transform(premultiplied)
    del premultiplied
    pixels = np.empty(result.shape, dtype=np.uint8)
    # Limit unpremultiplication temporaries for full-size exports.
    for top in range(0, result.shape[0], 128):
        block = result[top:top + 128]
        dest = pixels[top:top + 128]
        alpha = block[..., 3:]
        colors = block[..., :3].astype(np.float32) * 255
        np.divide(colors, alpha, out=colors, where=alpha != 0)
        colors[alpha[..., 0] == 0] = 0
        np.rint(colors, out=colors)
        np.clip(colors, 0, 255, out=colors)
        dest[..., :3] = colors
        dest[..., 3] = (alpha[..., 0] + 127) // 255
    return pixels
