"""Local ADE20K sky segmentation using the quantized SegFormer B0 ONNX release."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import cv2
import numpy as np
from PySide6.QtCore import QStandardPaths

from fileio.images import rgb_on_white


URL = (
    "https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512/resolve/"
    "d3e5499fa8701ff0453ca940a8dfeae39b2f1504/onnx/model_quantized.onnx"
)
DIGEST = "9a98d6daf3d926869ab8cc4c2ed7374a2bc23b889bb7ca3b0915d15e3c4756bb"


def model_path():
    cache = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericCacheLocation)
    return Path(cache) / "ShowPicture" / "models" / "segformer-b0-ade-quantized.onnx"


def cached_model(path):
    return path.is_file() and sha256(path.read_bytes()).hexdigest() == DIGEST


def sky_model(path, allow_download, stopped):
    if cached_model(path):
        return path
    if not allow_download:
        raise ValueError("天空模型尚未就绪，请重新发送以确认下载。")
    path.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(URL, timeout=30) as response:
        data = response.read(4418864)
    if stopped.is_set():
        raise InterruptedError
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("天空模型校验失败。")
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        tmp.write(data)
    try:
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return path


@lru_cache(maxsize=1)
def session(path):
    try:
        from onnxruntime import InferenceSession, SessionOptions
    except ImportError as error:
        raise ValueError("请先安装 onnxruntime 以启用天空识别。") from error
    options = SessionOptions()
    options.intra_op_num_threads = 2
    return InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def sky_alpha(image, allow_download, stopped):
    model = session(sky_model(model_path(), allow_download, stopped))
    pixels = (
        cv2.resize(rgb_on_white(image), (512, 512), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    )
    pixels -= np.float32([0.485, 0.456, 0.406])
    pixels /= np.float32([0.229, 0.224, 0.225])
    logits = model.run(None, {model.get_inputs()[0].name: pixels.transpose(2, 0, 1)[None]})[0][0]
    alpha = (logits.argmax(axis=0) == 2).astype(np.uint8) * 255
    if not alpha.any():
        raise ValueError("未识别到天空。")
    h, w = image.shape[:2]
    scale = min(1, 1024 / max(h, w))
    return cv2.resize(
        alpha, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_LINEAR
    )
