import cv2
import numpy as np


def reduce_noise(image: np.ndarray, strength: int, scale: float) -> np.ndarray:
    if not strength:
        return image
    amount = strength / 100
    filtered = cv2.bilateralFilter(image, 0, 6 + 44 * amount, max(0.55, 1.8 * scale))
    return cv2.addWeighted(image, 1 - amount, filtered, amount, 0)


def apply_detail(image: np.ndarray, smooth: int, sharpen: int, scale: float) -> np.ndarray:
    result = image
    if smooth:
        sigma = max(0.35, 3 * scale)
        blurred = cv2.GaussianBlur(result, (0, 0), sigma)
        alpha = smooth / 100
        result = cv2.addWeighted(result, 1 - alpha, blurred, alpha, 0)
    if sharpen:
        sigma = max(0.35, 1.5 * scale)
        blurred = cv2.GaussianBlur(result, (0, 0), sigma)
        alpha = sharpen / 55
        result = cv2.addWeighted(result, 1 + alpha, blurred, -alpha, 0)
    return result
