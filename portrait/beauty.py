from pathlib import Path

import cv2
import numpy as np

from geometry.operations import resize_for_preview


MODEL = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")


def detect_faces(image: np.ndarray) -> np.ndarray:
    sample = resize_for_preview(image, 800)
    height, width = sample.shape[:2]
    if min(height, width) < 16:
        return np.empty((0, 15), dtype=np.float32)
    # Load model bytes so OpenCV never has to interpret a Windows path with CJK characters.
    detector = cv2.FaceDetectorYN.create(
        "onnx", MODEL.read_bytes(), b"", (width, height), 0.78, 0.3, 100
    )
    _, faces = detector.detect(cv2.cvtColor(sample, cv2.COLOR_RGB2BGR))
    if faces is None:
        return np.empty((0, 15), dtype=np.float32)
    faces[:, :14:2] *= image.shape[1] / width
    faces[:, 1:14:2] *= image.shape[0] / height
    return faces


def beautify_faces(image: np.ndarray, strength: int) -> tuple[np.ndarray, int]:
    faces = detect_faces(image)
    if not len(faces) or not strength:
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

        diameter = min(19, max(5, (round(face_width / 22) // 2) * 2 + 1))
        filtered = cv2.bilateralFilter(region, diameter, 35, diameter / 2)
        alpha = (mask * strength / 100)[..., None]
        destination = result[top:bottom, left:right]
        destination[:] = np.rint(destination * (1 - alpha) + filtered * alpha).astype(np.uint8)
    return result, len(faces)
