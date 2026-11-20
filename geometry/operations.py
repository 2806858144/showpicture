import cv2
import numpy as np
from dataclasses import dataclass


@dataclass(frozen=True)
class Corrections:
    angle: float = 0
    horizontal: int = 0
    vertical: int = 0
    mirror_x: bool = False
    mirror_y: bool = False


def correct_geometry(image: np.ndarray, settings: Corrections) -> np.ndarray:
    if settings.mirror_x:
        image = image[:, ::-1]
    if settings.mirror_y:
        image = image[::-1]
    h, w = image.shape[:2]
    if min(w, h) < 2 or not (settings.angle or settings.horizontal or settings.vertical):
        return image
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
    matrix = center @ warp @ np.linalg.inv(center)
    return cv2.warpPerspective(image, matrix, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)


def rotate_right_angles(image: np.ndarray, quarter_turns: int) -> np.ndarray:
    return np.rot90(image, -quarter_turns)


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


def resize_for_preview(image: np.ndarray, max_edge: int = 1200) -> np.ndarray:
    height, width = image.shape[:2]
    scale = max_edge / max(height, width)
    if scale >= 1:
        return image
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)
