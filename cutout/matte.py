from base64 import b64decode, b64encode
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from os import cpu_count
from struct import unpack_from
from threading import Lock

import cv2
import numpy as np

from fileio.images import rgb_on_white
from geometry.operations import resize_for_preview, resize_image


MAX_MATTE_EDGE = 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
MODEL_NAME = "u2net"
_session_lock = Lock()


class CutoutStage(Enum):
    PREPARE_MODEL = "准备抠图模型"
    DOWNLOAD_MODEL = "下载抠图模型"
    INFERENCE = "本地抠图"


@dataclass(frozen=True)
class CutoutSettings:
    matte_png: str = ""
    color: tuple[int, int, int] | None = None


@lru_cache(maxsize=2)
def decode_matte(encoded: str) -> np.ndarray:
    if len(encoded) > 6_000_000:
        raise ValueError("主体蒙版过大。")
    payload = b64decode(encoded, validate=True)
    if len(payload) < 33 or not payload.startswith(PNG_HEADER):
        raise ValueError("主体蒙版格式无效。")
    width, height = unpack_from(">II", payload, 16)
    if not (0 < width <= MAX_MATTE_EDGE and 0 < height <= MAX_MATTE_EDGE):
        raise ValueError("主体蒙版尺寸无效。")
    try:
        pixels = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error as error:
        raise ValueError("主体蒙版数据无效。") from error
    if pixels is None or pixels.shape != (height, width, 4) or pixels.dtype != np.uint8:
        raise ValueError("主体蒙版数据无效。")
    rgba = cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGBA)
    rgba.setflags(write=False)
    return rgba


@lru_cache(maxsize=1)
def _session():
    from onnxruntime import SessionOptions
    from rembg import new_session

    options = SessionOptions()
    options.intra_op_num_threads = min(4, cpu_count() or 1)
    options.inter_op_num_threads = 1
    return new_session(MODEL_NAME, sess_opts=options, providers=["CPUExecutionProvider"])


def estimate_matte(image: np.ndarray, report_stage: Callable[[CutoutStage], None] | None = None) -> str:
    if report_stage is not None:
        report_stage(CutoutStage.PREPARE_MODEL)
    try:
        from rembg import remove
    except (ImportError, SystemExit) as error:
        raise RuntimeError("请先在项目虚拟环境安装 requirements-cutout.txt，然后重试。") from error

    with _session_lock:
        if report_stage is not None and _session.cache_info().currsize == 0:
            from rembg.sessions.u2net import U2netSession

            if U2netSession.resolve_existing(f"{MODEL_NAME}.onnx") is None:
                report_stage(CutoutStage.DOWNLOAD_MODEL)
                U2netSession.download_models()
                report_stage(CutoutStage.PREPARE_MODEL)
        session = _session()
    if report_stage is not None:
        report_stage(CutoutStage.INFERENCE)
    sample = rgb_on_white(resize_for_preview(image, MAX_MATTE_EDGE))
    cutout = np.asarray(remove(sample, session=session, alpha_matting=True))
    if cutout.shape != (*sample.shape[:2], 4) or not cutout[..., 3].any():
        raise ValueError("没有识别到可用的主体。可以尝试轮廓更清楚的图片。")
    # Keep the estimated foreground colors for soft edges and compress the invisible background.
    bgra = cv2.cvtColor(cutout, cv2.COLOR_RGBA2BGRA)
    bgra[bgra[..., 3] == 0, :3] = 0
    ok, png = cv2.imencode(".png", bgra)
    if not ok:
        raise ValueError("无法保存主体蒙版。")
    return b64encode(png).decode("ascii")


def apply_matte(image: np.ndarray, encoded: str) -> np.ndarray:
    if not encoded:
        return image
    height, width = image.shape[:2]
    estimated = resize_image(decode_matte(encoded), (width, height), cv2.INTER_LINEAR)
    alpha = estimated[..., 3]
    result = np.empty((height, width, 4), dtype=np.uint8)
    result[..., :3] = image[..., :3]
    if image.shape[2] == 4:
        result[..., 3] = (image[..., 3].astype(np.uint16) * alpha + 127) // 255
    else:
        soft = (alpha > 0) & (alpha < 255)
        result[soft, :3] = estimated[soft, :3]
        result[..., 3] = alpha
    return result


def apply_background(image: np.ndarray, color: tuple[int, int, int] | None) -> np.ndarray:
    if color is None or image.shape[2] == 3:
        return image
    result = np.empty((*image.shape[:2], 3), dtype=np.uint8)
    background = np.array(color, dtype=np.uint16)
    for top in range(0, image.shape[0], 128):
        block = image[top:top + 128]
        alpha = block[..., 3:].astype(np.uint16)
        result[top:top + 128] = (block[..., :3] * alpha + background * (255 - alpha) + 127) // 255
    return result
