from dataclasses import dataclass

import cv2
import numpy as np


MAX_BRUSH_DIAMETER = 300
REPAIR_SAMPLE_DIAMETER = 96
DEFAULT_REPAIR_ALGORITHM = "ns"
REPAIR_ALGORITHMS = {"ns": cv2.INPAINT_NS, "telea": cv2.INPAINT_TELEA}


@dataclass(frozen=True)
class RepairStroke:
    points: tuple[tuple[float, float], ...]
    diameter: int
    algorithm: str = DEFAULT_REPAIR_ALGORITHM

    def is_valid(self) -> bool:
        return (self.algorithm in REPAIR_ALGORITHMS and 1 <= self.diameter <= MAX_BRUSH_DIAMETER and bool(self.points)
                and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in self.points))


def _repair_region(region, mask, covered, diameter, radius, method):
    if diameter <= REPAIR_SAMPLE_DIAMETER:
        return cv2.inpaint(region, mask, radius, method)
    height, width = mask.shape
    scale = REPAIR_SAMPLE_DIAMETER / diameter
    size = max(1, round(width * scale)), max(1, round(height * scale))
    small_mask = cv2.resize(mask, size, interpolation=cv2.INTER_AREA)
    small_mask = (small_mask > 0).astype(np.uint8) * 255
    if small_mask.all():
        return cv2.inpaint(region, mask, 7, method)
    sample = cv2.resize(region, size, interpolation=cv2.INTER_AREA)
    fixed = cv2.inpaint(sample, small_mask, max(2, round(radius * scale)), method)
    result = cv2.resize(fixed, (width, height), interpolation=cv2.INTER_LINEAR)

    # Feather at the brush boundary. Keep nearby detail only where it agrees with untouched pixels.
    distance, labels = cv2.distanceTransformWithLabels(
        mask, cv2.DIST_L2, cv2.DIST_MASK_5, labelType=cv2.DIST_LABEL_PIXEL,
    )
    feather = min(12, diameter // 20)
    edge = covered & (distance < feather)
    colors = np.zeros((int(labels.max()) + 1, 3), dtype=np.uint8)
    colors[labels[~covered]] = region[~covered]
    outside = colors[labels[edge]]
    original = region[edge]
    similar = np.max(np.abs(original.astype(np.int16) - outside), axis=1) <= 12
    boundary = np.where(similar[:, None], original, outside)
    mix = np.clip((distance[edge, None] - 1) / (feather - 1), 0, 1)
    mix = mix * mix * (3 - 2 * mix)
    result[edge] = np.rint(result[edge] * mix + boundary * (1 - mix)).astype(np.uint8)
    return result


def repair_spots(original: np.ndarray, strokes: tuple[RepairStroke, ...]) -> np.ndarray:
    if not strokes:
        return original
    result = original.copy()
    height, width = original.shape[:2]
    for stroke in strokes:
        pixels = np.rint(np.asarray(stroke.points) * (width, height) - 0.5).astype(np.int32)
        np.clip(pixels, (0, 0), (width - 1, height - 1), out=pixels)
        radius = 15 if stroke.diameter > REPAIR_SAMPLE_DIAMETER else max(2, min(7, stroke.diameter // 6))
        margin = (stroke.diameter + 1) // 2 + radius + 2
        left, top = np.maximum(0, pixels.min(axis=0) - margin)
        right, bottom = np.minimum((width, height), pixels.max(axis=0) + margin + 1)
        region = result[top:bottom, left:right]
        path = pixels - np.array((left, top), dtype=np.int32)
        mask = np.zeros(region.shape[:2], dtype=np.uint8)
        if len(path) == 1:
            cv2.circle(mask, tuple(path[0]), stroke.diameter // 2, 255, thickness=-1)
        else:
            cv2.polylines(mask, [path], False, 255, thickness=stroke.diameter)
        covered = mask != 0
        if covered.all():
            continue
        repaired = _repair_region(region, mask, covered, stroke.diameter, radius, REPAIR_ALGORITHMS[stroke.algorithm])
        region[covered] = repaired[covered]
    return result
