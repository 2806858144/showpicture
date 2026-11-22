from dataclasses import dataclass

import cv2
import numpy as np


MAX_BRUSH_DIAMETER = 300


@dataclass(frozen=True)
class RepairStroke:
    points: tuple[tuple[float, float], ...]
    diameter: int

    def is_valid(self) -> bool:
        return (1 <= self.diameter <= MAX_BRUSH_DIAMETER and bool(self.points)
                and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in self.points))


def repair_spots(original: np.ndarray, strokes: tuple[RepairStroke, ...]) -> np.ndarray:
    if not strokes:
        return original
    result = original.copy()
    height, width = original.shape[:2]
    for stroke in strokes:
        pixels = np.rint(np.asarray(stroke.points) * (width, height) - 0.5).astype(np.int32)
        np.clip(pixels, (0, 0), (width - 1, height - 1), out=pixels)
        radius = max(2, min(7, stroke.diameter // 6))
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
        repaired = cv2.inpaint(region, mask, radius, cv2.INPAINT_NS)
        region[covered] = repaired[covered]
    return result
