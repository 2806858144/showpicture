import cv2
import numpy as np

from geometry.operations import resize_for_preview


def dark_channel(rgb: np.ndarray, size: int) -> np.ndarray:
    return cv2.erode(rgb.min(axis=2), np.ones((size, size), dtype=np.uint8))


def guided_filter(guide: np.ndarray, values: np.ndarray, radius: int) -> np.ndarray:
    size = (radius * 2 + 1,) * 2
    mean_guide = cv2.boxFilter(guide, -1, size)
    mean_values = cv2.boxFilter(values, -1, size)
    variance = cv2.boxFilter(guide * guide, -1, size) - mean_guide**2
    covariance = cv2.boxFilter(guide * values, -1, size) - mean_guide * mean_values
    slope = covariance / (np.maximum(variance, 0) + 0.001)
    intercept = mean_values - slope * mean_guide
    return cv2.boxFilter(slope, -1, size) * guide + cv2.boxFilter(intercept, -1, size)


def dehaze_full(image: np.ndarray) -> np.ndarray:
    """计算满强度（100%）去雾结果，便于缓存后按强度线性混合。"""
    sample = resize_for_preview(image, 1000).astype(np.float32) / 255
    patch_radius = max(1, round(max(sample.shape[:2]) * 0.007))
    patch = patch_radius * 2 + 1
    dark = dark_channel(sample, patch).ravel()
    count = max(1, round(dark.size * 0.001))
    brightest_indices = np.argpartition(dark, -count)[-count:]
    candidates = sample.reshape(-1, 3)[brightest_indices]
    atmosphere = np.maximum(candidates[np.argmax(candidates.sum(axis=1))], 0.1)

    transmission = 1 - 0.95 * dark_channel(sample / atmosphere, patch)
    guide = cv2.cvtColor(sample, cv2.COLOR_RGB2GRAY)
    transmission = guided_filter(guide, transmission, patch_radius * 4)
    height, width = image.shape[:2]
    transmission = cv2.resize(transmission, (width, height))
    transmission = np.clip(transmission, 0.18, 1)[..., None]
    original = image.astype(np.float32) / 255
    restored = (original - atmosphere) / transmission + atmosphere
    np.clip(restored, 0, 1, out=restored)
    restored *= 255.0
    np.rint(restored, out=restored)
    return restored.astype(np.uint8)


def blend_haze(image: np.ndarray, restored: np.ndarray, strength: int) -> np.ndarray:
    if not strength:
        return image
    if strength >= 100:
        return restored
    blend = strength / 100
    return cv2.addWeighted(image, 1 - blend, restored, blend, 0)


def remove_haze(image: np.ndarray, strength: int) -> np.ndarray:
    if not strength:
        return image
    return blend_haze(image, dehaze_full(image), strength)
