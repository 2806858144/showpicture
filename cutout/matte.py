from base64 import b64decode, b64encode
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from os import cpu_count
from pathlib import Path
from struct import unpack_from
from threading import Lock

import cv2
import numpy as np

from fileio.images import rgb_on_white
from geometry.operations import crop_to_box, preview_size, resize_for_preview, resize_image, rotate_right_angles


MAX_MATTE_EDGE = 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
MODEL_NAME = "u2net"
EDGE_SHIFT_LIMIT = 12
FEATHER_LIMIT = 12
_session_lock = Lock()


class CutoutStage(Enum):
    PREPARE_MODEL = "准备抠图模型"
    DOWNLOAD_MODEL = "下载抠图模型"
    INFERENCE = "本地抠图"
    FINISHING = "结束抠图任务"


class ModelStatus(Enum):
    CHECKING = "正在检查本地模型…"
    CACHED = "本地模型已缓存 · 可离线使用"
    DOWNLOAD_REQUIRED = "首次使用需下载约 176 MB 模型"
    MISSING_DEPENDENCIES = "尚未安装本地抠图依赖"


def model_status():
    try:
        from onnxruntime import get_available_providers
        from rembg.sessions.u2net import U2netSession

        if "CPUExecutionProvider" not in get_available_providers():
            return ModelStatus.MISSING_DEPENDENCIES
        path = U2netSession.resolve_existing(f"{MODEL_NAME}.onnx")
        if path and Path(path).is_file():
            return ModelStatus.CACHED
    except (ImportError, OSError, RuntimeError, SystemExit):
        return ModelStatus.MISSING_DEPENDENCIES
    return ModelStatus.DOWNLOAD_REQUIRED


@dataclass(frozen=True)
class CutoutSettings:
    matte_png: str = ""
    color: tuple[int, int, int] | None = None
    edge_shift: int = 0
    feather: int = 0

    def matte_key(self):
        return self.matte_png, self.edge_shift, self.feather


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


def encode_alpha(alpha):
    height, width = alpha.shape
    sample = cv2.resize(alpha, preview_size(width, height, MAX_MATTE_EDGE), interpolation=cv2.INTER_AREA)
    rgba = np.zeros((*sample.shape, 4), dtype=np.uint8)
    rgba[..., 3] = sample
    ok, png = cv2.imencode(".png", rgba)
    if not ok:
        raise ValueError("无法保存主体蒙版。")
    return b64encode(png).decode("ascii")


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


@lru_cache(maxsize=4)
def adjusted_alpha(encoded: str, edge_shift: int = 0, feather: int = 0) -> np.ndarray:
    alpha = decode_matte(encoded)[..., 3]
    if edge_shift:
        diameter = 2 * abs(edge_shift) + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
        operation = cv2.dilate if edge_shift > 0 else cv2.erode
        alpha = operation(alpha, kernel)
    if feather:
        alpha = cv2.GaussianBlur(alpha, (0, 0), feather / 2, borderType=cv2.BORDER_REPLICATE)
    alpha.setflags(write=False)
    return alpha


def apply_matte(image: np.ndarray, encoded: str, edge_shift: int = 0, feather: int = 0) -> np.ndarray:
    if not encoded:
        return image
    height, width = image.shape[:2]
    estimated = resize_image(decode_matte(encoded), (width, height), cv2.INTER_LINEAR)
    original_alpha = estimated[..., 3]
    alpha = original_alpha
    if edge_shift or feather:
        alpha = cv2.resize(adjusted_alpha(encoded, edge_shift, feather), (width, height), interpolation=cv2.INTER_LINEAR)
    return _compose_matte(image, estimated, original_alpha, alpha)


def apply_matte_cropped(
    image: np.ndarray, encoded: str, edge_shift: int = 0, feather: int = 0,
    rotation: int = 0, crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
) -> np.ndarray:
    """在已旋转裁剪并缩放后的预览图上直接合成主体蒙版，避免大图 RGBA 往返缩放。"""
    if not encoded:
        return image
    height, width = image.shape[:2]
    matte = crop_to_box(rotate_right_angles(decode_matte(encoded), rotation), crop)
    estimated = resize_image(matte, (width, height), cv2.INTER_LINEAR)
    original_alpha = estimated[..., 3]
    alpha = original_alpha
    if edge_shift or feather:
        adjusted = crop_to_box(rotate_right_angles(adjusted_alpha(encoded, edge_shift, feather), rotation), crop)
        alpha = cv2.resize(adjusted, (width, height), interpolation=cv2.INTER_LINEAR)
    return _compose_matte(image, estimated, original_alpha, alpha)


def _compose_matte(image: np.ndarray, estimated: np.ndarray, original_alpha: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    result = np.empty((height, width, 4), dtype=np.uint8)
    result[..., :3] = image[..., :3]
    if image.shape[2] == 4:
        result[..., 3] = (image[..., 3].astype(np.uint16) * alpha + 127) // 255
    else:
        soft = (alpha > 0) & (alpha < 255) & (original_alpha > 0) & (original_alpha < 255)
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
