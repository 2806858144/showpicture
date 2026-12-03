from functools import lru_cache
from math import ceil
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QThread

from filters.presets import FACE_PRESETS, FilterSettings
from geometry.operations import resize_for_preview
from tone.adjustments import apply_tone


MODEL = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")
DETECTION_SIZE = 800
DETECTION_MAX_EDGE = 2400
_DETECTOR_PROPERTY = "_showpicture_yunet"


def scale_faces(faces: np.ndarray, x_scale: float, y_scale: float) -> np.ndarray:
    scaled = faces.copy()
    scaled[:, :14:2] *= x_scale
    scaled[:, 1:14:2] *= y_scale
    return scaled


@lru_cache(maxsize=1)
def _model_bytes() -> bytes:
    # OpenCV does not need to interpret a Windows path with CJK characters.
    return MODEL.read_bytes()


def _thread_detector():
    # Qt-owned worker threads can enter Python with a new thread state for each runnable.
    thread = QThread.currentThread()
    detector = thread.property(_DETECTOR_PROPERTY)
    if detector is None:
        detector = cv2.FaceDetectorYN.create(
            "onnx", _model_bytes(), b"", (DETECTION_SIZE, DETECTION_SIZE), 0.78, 0.3, 100
        )
        thread.setProperty(_DETECTOR_PROPERTY, detector)
    return detector


def _detect_sample(detector, image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    if min(height, width) < 16:
        return np.empty((0, 15), dtype=np.float32)
    detector.setInputSize((width, height))
    _, faces = detector.detect(cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
    if faces is None:
        return np.empty((0, 15), dtype=np.float32)
    valid = (np.isfinite(faces).all(axis=1) & (faces[:, 2] > 0) & (faces[:, 3] > 0)
             & (faces[:, 14] >= detector.getScoreThreshold()) & (faces[:, 14] <= 1))
    return faces[valid]


def _tile_starts(length: int) -> tuple[int, ...]:
    extent = length - DETECTION_SIZE
    if extent <= 0:
        return (0,)
    steps = ceil(extent / (DETECTION_SIZE * 0.75))
    return tuple(round(extent * index / steps) for index in range(steps + 1))


def detect_faces(image: np.ndarray) -> np.ndarray:
    frame = resize_for_preview(image, DETECTION_MAX_EDGE)
    height, width = frame.shape[:2]
    detector = _thread_detector()
    overview = resize_for_preview(frame, DETECTION_SIZE)
    faces = scale_faces(_detect_sample(detector, overview), width / overview.shape[1], height / overview.shape[0])
    if max(height, width) > DETECTION_SIZE:
        candidates = [faces]
        for y in _tile_starts(height):
            for x in _tile_starts(width):
                tile = frame[y:y + DETECTION_SIZE, x:x + DETECTION_SIZE]
                tile_h, tile_w = tile.shape[:2]
                local = _detect_sample(detector, tile)
                left, top, face_w, face_h = local[:, :4].T
                # A partial face can get a box just inside a tile edge. Require
                # some context there and let an overlapping tile detect it.
                margin_x, margin_y = face_w * 0.08, face_h * 0.08
                complete = ((x == 0) | (left >= margin_x)) & ((y == 0) | (top >= margin_y))
                complete &= ((x + tile_w == width) | (left + face_w + margin_x <= tile_w))
                complete &= ((y + tile_h == height) | (top + face_h + margin_y <= tile_h))
                local = local[complete]
                local[:, [0, 4, 6, 8, 10, 12]] += x
                local[:, [1, 5, 7, 9, 11, 13]] += y
                candidates.append(local)
        faces = np.concatenate(candidates)
        if len(faces):
            keep = cv2.dnn.NMSBoxes(faces[:, :4].tolist(), faces[:, 14].tolist(), 0.0, 0.3)
            faces = faces[np.asarray(keep).ravel()]
    return scale_faces(faces, image.shape[1] / width, image.shape[0] / height)


def beautify_faces(
    image: np.ndarray, strength: int, faces: np.ndarray | None = None, *,
    face_filter: FilterSettings = FilterSettings(),
) -> tuple[np.ndarray, int]:
    preset = FACE_PRESETS.get(face_filter.preset_id)
    filter_strength = face_filter.strength / 100 if preset else 0
    smoothing = max(strength, preset.smoothing * filter_strength) if preset else strength
    if faces is None:
        faces = detect_faces(image)
    if not len(faces) or not smoothing:
        return image, len(faces)

    result = image.copy()
    height, width = image.shape[:2]
    for face in faces:
        x, y, face_width, face_height = face[:4]
        left, top = max(0, int(x)), max(0, int(y))
        right = min(width, int(np.ceil(x + face_width)))
        bottom = min(height, int(np.ceil(y + face_height)))
        if right <= left or bottom <= top:
            continue
        region = image[top:bottom, left:right]
        rows, cols = np.ogrid[top:bottom, left:right]
        cx, cy = x + face_width * 0.5, y + face_height * 0.52
        distance = ((cols - cx) / (face_width * 0.46)) ** 2
        distance = distance + ((rows - cy) / (face_height * 0.46)) ** 2
        mask = np.clip((1 - distance) / 0.45, 0, 1).astype(np.float32)

        for eye_x, eye_y in ((face[4], face[5]), (face[6], face[7])):
            eye_distance = ((cols - eye_x) / (face_width * 0.11)) ** 2
            eye_distance = eye_distance + ((rows - eye_y) / (face_height * 0.08)) ** 2
            mask *= np.clip(eye_distance - 0.5, 0, 1).astype(np.float32)
        mouth_x = (face[10] + face[12]) / 2
        mouth_y = (face[11] + face[13]) / 2
        mouth_distance = ((cols - mouth_x) / (face_width * 0.20)) ** 2
        mouth_distance = mouth_distance + ((rows - mouth_y) / (face_height * 0.09)) ** 2
        mask *= np.clip(mouth_distance - 0.5, 0, 1).astype(np.float32)

        sample = resize_for_preview(region, 400)
        sample_face_width = face_width * sample.shape[1] / region.shape[1]
        radius = max(1, round(sample_face_width * 0.055))
        filtered = cv2.bilateralFilter(sample, 2 * radius + 1, 55, radius * 0.85)
        if sample is not region:
            filtered = cv2.resize(filtered, (region.shape[1], region.shape[0]), interpolation=cv2.INTER_LINEAR)
        alpha = (mask * smoothing / 100)[..., None]
        destination = result[top:bottom, left:right]
        destination[:] = np.rint(destination * (1 - alpha) + filtered * alpha).astype(np.uint8)
        if filter_strength:
            toned = apply_tone(destination, preset.tone)
            alpha = (mask * filter_strength)[..., None]
            destination[:] = np.rint(destination * (1 - alpha) + toned * alpha).astype(np.uint8)
    return result, len(faces)
