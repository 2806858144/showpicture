import cv2
import numpy as np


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
