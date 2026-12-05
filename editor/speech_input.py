from base64 import b64encode
from collections import deque
import importlib.util
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tarfile
import tempfile
from threading import Event, Lock, Thread
from urllib.request import Request, urlopen

import numpy as np
from PySide6.QtCore import QObject, QStandardPaths, QTimer, Signal, Slot


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DICTATION_SCRIPT = PROJECT_ROOT / "assets" / "speech" / "dictation.ps1"
PROJECT_SPEECH_DIR = PROJECT_ROOT / "models" / "speech"
TARGET_SAMPLE_RATE = 16000
SENSE_VOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSE_VOICE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{SENSE_VOICE_DIR_NAME}.tar.bz2"
)
MODEL_FILENAME = "model.int8.onnx"
TOKENS_FILENAME = "tokens.txt"

_recognizer_lock = Lock()
_cached_recognizer = None
_cached_recognizer_dir = None


def sherpa_available() -> bool:
    return importlib.util.find_spec("sherpa_onnx") is not None


def _user_cache_model_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    root = Path(base) if base else (Path.home() / ".cache" / "ShowPicture")
    return root / "speech" / SENSE_VOICE_DIR_NAME


def speech_model_dir() -> Path:
    override = os.environ.get("SHOWPICTURE_SPEECH_MODEL_DIR", "").strip()
    if override:
        return Path(override)
    project_dir = PROJECT_SPEECH_DIR / SENSE_VOICE_DIR_NAME
    if model_files_ready(project_dir):
        return project_dir
    user_dir = _user_cache_model_dir()
    if model_files_ready(user_dir):
        return user_dir
    # 默认优先下载到项目内 models/speech/；若安装目录只读则回退到用户本地缓存目录。
    try:
        PROJECT_SPEECH_DIR.mkdir(parents=True, exist_ok=True)
        if os.access(PROJECT_SPEECH_DIR, os.W_OK):
            return project_dir
    except OSError:
        pass
    return user_dir


def model_files_ready(directory: Path | None = None) -> bool:
    target = directory or speech_model_dir()
    return (target / MODEL_FILENAME).is_file() and (target / TOKENS_FILENAME).is_file()


def download_sense_voice_model(cancel_event: Event | None = None, directory: Path | None = None) -> Path:
    target = directory or speech_model_dir()
    if model_files_ready(target):
        return target
    target.mkdir(parents=True, exist_ok=True)
    archive_fd, archive_name = tempfile.mkstemp(prefix="sense-voice-", suffix=".tar.bz2", dir=str(target.parent))
    os.close(archive_fd)
    archive_path = Path(archive_name)
    try:
        request = Request(SENSE_VOICE_URL, headers={"User-Agent": "ShowPicture"})
        with urlopen(request, timeout=30) as response, archive_path.open("wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("cancelled")
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("cancelled")
        needed = {MODEL_FILENAME, TOKENS_FILENAME}
        extracted = set()
        with tarfile.open(archive_path, "r:bz2") as archive:
            for member in archive.getmembers():
                name = Path(member.name).name
                if name not in needed or not member.isfile():
                    continue
                part_path = target / f"{name}.part"
                final_path = target / name
                with archive.extractfile(member) as source, part_path.open("wb") as dest:
                    if source is None:
                        continue
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise InterruptedError("cancelled")
                        block = source.read(256 * 1024)
                        if not block:
                            break
                        dest.write(block)
                part_path.replace(final_path)
                extracted.add(name)
                if extracted == needed:
                    break
        if extracted != needed:
            raise RuntimeError("语音模型压缩包缺少必要文件。")
        return target
    finally:
        archive_path.unlink(missing_ok=True)
        for name in (MODEL_FILENAME, TOKENS_FILENAME):
            (target / f"{name}.part").unlink(missing_ok=True)


def load_sense_voice_recognizer(directory: Path | None = None):
    global _cached_recognizer, _cached_recognizer_dir
    target = directory or speech_model_dir()
    with _recognizer_lock:
        if _cached_recognizer is not None and _cached_recognizer_dir == target:
            return _cached_recognizer
        import sherpa_onnx

        threads = max(1, min(4, os.cpu_count() or 1))
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(target / MODEL_FILENAME),
            tokens=str(target / TOKENS_FILENAME),
            num_threads=threads,
            sample_rate=TARGET_SAMPLE_RATE,
            provider="cpu",
            language="auto",
            use_itn=True,
        )
        _cached_recognizer = recognizer
        _cached_recognizer_dir = target
        return recognizer


def pcm_bytes_to_float16k(raw: bytes, sample_rate: int, channels: int, sample_format) -> np.ndarray:
    """将 QtMultimedia 采集的原始 PCM 字节转换为 16 kHz 单声道 float32（[-1, 1]）。"""
    if not raw:
        return np.empty(0, dtype=np.float32)
    from PySide6.QtMultimedia import QAudioFormat

    if sample_format == QAudioFormat.SampleFormat.Int16:
        usable = len(raw) - (len(raw) % 2)
        samples = np.frombuffer(raw[:usable], dtype=np.int16).astype(np.float32) / 32768.0
    elif sample_format == QAudioFormat.SampleFormat.Float:
        usable = len(raw) - (len(raw) % 4)
        samples = np.frombuffer(raw[:usable], dtype=np.float32).copy()
    elif sample_format == QAudioFormat.SampleFormat.Int32:
        usable = len(raw) - (len(raw) % 4)
        samples = np.frombuffer(raw[:usable], dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sample_format == QAudioFormat.SampleFormat.UInt8:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        return np.empty(0, dtype=np.float32)

    if channels > 1:
        usable = len(samples) - (len(samples) % channels)
        if usable <= 0:
            return np.empty(0, dtype=np.float32)
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)

    if sample_rate != TARGET_SAMPLE_RATE and samples.size > 1:
        out_len = max(1, round(samples.size * TARGET_SAMPLE_RATE / sample_rate))
        src_x = np.linspace(0.0, 1.0, samples.size, dtype=np.float32)
        dst_x = np.linspace(0.0, 1.0, out_len, dtype=np.float32)
        samples = np.interp(dst_x, src_x, samples).astype(np.float32)

    return np.ascontiguousarray(samples, dtype=np.float32)


def normalize_speech_audio(samples: np.ndarray) -> np.ndarray | None:
    """过滤极低纯底噪，并对弱音做温和自动增益以提升远场/轻声识别率。"""
    if samples.size < int(TARGET_SAMPLE_RATE * 0.12):
        return None
    peak = float(np.max(np.abs(samples)))
    if peak < 0.008:
        return None
    if peak < 0.5:
        gain = min(8.0, 0.7 / peak)
        samples = np.clip(samples * gain, -1.0, 1.0)
    return np.ascontiguousarray(samples, dtype=np.float32)


def recognize_audio(recognizer, samples: np.ndarray) -> str:
    prepared = normalize_speech_audio(samples)
    if prepared is None:
        return ""
    stream = recognizer.create_stream()
    stream.accept_waveform(TARGET_SAMPLE_RATE, prepared)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


class SpeechInput(QObject):
    state_changed = Signal(str)
    text_ready = Signal(str)
    failed = Signal(str)
    _record = Signal(object, str, str)
    _local_event = Signal(int, str, str)

    # 自适应静音分段参数（16 kHz）
    PRE_ROLL_SAMPLES = int(TARGET_SAMPLE_RATE * 0.35)
    SILENCE_FLUSH_SAMPLES = int(TARGET_SAMPLE_RATE * 0.85)
    MIN_SEGMENT_SAMPLES = int(TARGET_SAMPLE_RATE * 0.25)
    MAX_SEGMENT_SAMPLES = int(TARGET_SAMPLE_RATE * 18.0)

    def __init__(self, parent):
        super().__init__(parent)
        self.process = None
        self.state = "idle"
        self.received_text = False
        self._session_id = 0
        self._cancel_event = None
        self._audio_source = None
        self._audio_io = None
        self._audio_format = None
        self._recognizer = None
        self._decode_queue = None
        self._pre_roll = deque()
        self._pre_roll_len = 0
        self._speech_chunks = []
        self._speech_len = 0
        self._silence_len = 0
        self._in_speech = False
        self._noise_floor = 0.008
        self._record.connect(self.read_record)
        self._local_event.connect(self._handle_local_event)
        self.limit = QTimer(self, singleShot=True, interval=60_000)
        self.limit.timeout.connect(self.stop)
        self.shutdown_limit = QTimer(self, singleShot=True, interval=5000)
        self.shutdown_limit.timeout.connect(self.expire)

    @property
    def available(self):
        return sherpa_available() or sys.platform == "win32"

    def set_state(self, state):
        if self.state != state:
            self.state = state
            self.state_changed.emit(state)

    def start(self, language):
        if not self.available or self.state != "idle":
            return
        if sherpa_available():
            self._start_local()
        else:
            self._start_windows_sapi(language)

    # ---- 本地 sherpa-onnx + QtMultimedia 后端 ----

    def _start_local(self):
        self._session_id += 1
        session_id = self._session_id
        self.received_text = False
        self._reset_vad()
        self._cancel_event = Event()
        if _cached_recognizer is not None and _cached_recognizer_dir == speech_model_dir():
            self._recognizer = _cached_recognizer
            self._begin_audio_capture(session_id)
            return
        needs_download = not model_files_ready()
        self.set_state("downloading" if needs_download else "starting")
        cancel_event = self._cancel_event
        Thread(target=self._prepare_local_model, args=(session_id, cancel_event), daemon=True).start()

    def _prepare_local_model(self, session_id: int, cancel_event: Event):
        try:
            if not model_files_ready():
                download_sense_voice_model(cancel_event=cancel_event)
            if cancel_event.is_set():
                return
            self._local_event.emit(session_id, "loading", "")
            recognizer = load_sense_voice_recognizer()
            if cancel_event.is_set():
                return
            self._recognizer = recognizer
            self._local_event.emit(session_id, "ready", "")
        except InterruptedError:
            return
        except Exception as error:
            if not cancel_event.is_set():
                code = "download" if not model_files_ready() else "audio"
                self._local_event.emit(session_id, "error", code)

    def _begin_audio_capture(self, session_id: int):
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

            device = QMediaDevices.defaultAudioInput()
            if device.isNull():
                raise RuntimeError("no audio input device")
            fmt = QAudioFormat()
            fmt.setSampleRate(TARGET_SAMPLE_RATE)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not device.isFormatSupported(fmt):
                fmt = device.preferredFormat()
            source = QAudioSource(device, fmt, self)
            io_device = source.start()
            if io_device is None:
                raise RuntimeError("audio source start failed")
        except Exception:
            self._finish_local()
            self.failed.emit("audio")
            return

        self._audio_format = fmt
        self._audio_source = source
        self._audio_io = io_device
        io_device.readyRead.connect(self._on_audio_ready)

        decode_queue: Queue = Queue()
        self._decode_queue = decode_queue
        recognizer = self._recognizer
        cancel_event = self._cancel_event
        Thread(
            target=self._decode_worker,
            args=(session_id, recognizer, decode_queue, cancel_event),
            daemon=True,
        ).start()
        self.set_state("listening")
        self.limit.start()

    def _reset_vad(self):
        self._pre_roll.clear()
        self._pre_roll_len = 0
        self._speech_chunks.clear()
        self._speech_len = 0
        self._silence_len = 0
        self._in_speech = False
        self._noise_floor = 0.008

    def _on_audio_ready(self):
        if self._audio_io is None or self.state != "listening":
            return
        raw = bytes(self._audio_io.readAll())
        if not raw:
            return
        samples = pcm_bytes_to_float16k(
            raw,
            self._audio_format.sampleRate(),
            self._audio_format.channelCount(),
            self._audio_format.sampleFormat(),
        )
        if not samples.size:
            return

        rms = float(np.sqrt(np.mean(samples * samples)))
        start_threshold = max(0.015, self._noise_floor * 2.8)
        keep_threshold = max(0.010, self._noise_floor * 1.8)

        if not self._in_speech:
            if rms >= start_threshold:
                self._in_speech = True
                self._speech_chunks.extend(self._pre_roll)
                self._speech_chunks.append(samples)
                self._speech_len = self._pre_roll_len + samples.size
                self._pre_roll.clear()
                self._pre_roll_len = 0
                self._silence_len = 0
            else:
                self._pre_roll.append(samples)
                self._pre_roll_len += samples.size
                while self._pre_roll_len > self.PRE_ROLL_SAMPLES and len(self._pre_roll) > 1:
                    dropped = self._pre_roll.popleft()
                    self._pre_roll_len -= dropped.size
                self._noise_floor = min(0.04, self._noise_floor * 0.92 + rms * 0.08)
        else:
            self._speech_chunks.append(samples)
            self._speech_len += samples.size
            if rms >= keep_threshold:
                self._silence_len = 0
            else:
                self._silence_len += samples.size
            if (self._silence_len >= self.SILENCE_FLUSH_SAMPLES and self._speech_len >= self.MIN_SEGMENT_SAMPLES) or (
                self._speech_len >= self.MAX_SEGMENT_SAMPLES
            ):
                self._flush_speech_segment()

    def _flush_speech_segment(self):
        if not self._speech_chunks or self._decode_queue is None:
            return
        segment = np.concatenate(self._speech_chunks)
        self._speech_chunks.clear()
        self._speech_len = 0
        self._silence_len = 0
        self._in_speech = False
        self._decode_queue.put(segment)

    def _decode_worker(self, session_id: int, recognizer, decode_queue: Queue, cancel_event: Event):
        try:
            while True:
                item = decode_queue.get()
                if item is None or cancel_event.is_set():
                    break
                text = recognize_audio(recognizer, item)
                if text and not cancel_event.is_set():
                    self._local_event.emit(session_id, "text", text)
            if not cancel_event.is_set():
                self._local_event.emit(session_id, "done", "")
        except Exception:
            if not cancel_event.is_set():
                self._local_event.emit(session_id, "error", "audio")

    def _stop_audio_capture(self):
        if self._audio_io is not None:
            try:
                self._audio_io.readyRead.disconnect(self._on_audio_ready)
            except (RuntimeError, TypeError):
                pass
            self._audio_io = None
        if self._audio_source is not None:
            try:
                self._audio_source.stop()
            except RuntimeError:
                pass
            self._audio_source.deleteLater()
            self._audio_source = None
        self._audio_format = None

    def _finish_local(self):
        self._stop_audio_capture()
        self._reset_vad()
        self._decode_queue = None
        self._cancel_event = None
        self.limit.stop()
        self.shutdown_limit.stop()
        self.set_state("idle")

    @Slot(int, str, str)
    def _handle_local_event(self, session_id: int, kind: str, payload: str):
        if session_id != self._session_id:
            return
        if kind == "loading" and self.state == "downloading":
            self.set_state("starting")
        elif kind == "ready" and self.state in ("downloading", "starting"):
            self._begin_audio_capture(session_id)
        elif kind == "text" and payload.strip():
            self.received_text = True
            self.text_ready.emit(payload.strip())
        elif kind == "error":
            self._finish_local()
            self.failed.emit(payload)
        elif kind == "done":
            had_text = self.received_text
            self._finish_local()
            if not had_text:
                self.failed.emit("empty")

    # ---- Windows System.Speech 回退后端 ----

    def _start_windows_sapi(self, language):
        powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        try:
            script = DICTATION_SCRIPT.read_text(encoding="utf-8")
            locale = "zh" if language.startswith("zh") else "en"
            command = b64encode(f"& {{\n{script}\n}} -Language {locale}".encode("utf-16le")).decode("ascii")
            process = subprocess.Popen(
                [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            self.failed.emit("audio")
            return
        self.process = process
        self.received_text = False
        self.set_state("starting")
        self.limit.start()
        Thread(target=self.read_output, args=(process,), daemon=True).start()

    def read_output(self, process):
        try:
            with process.stdout:
                for line in process.stdout:
                    kind, _, text = line.decode("utf-8", errors="replace").rstrip("\r\n").partition("\t")
                    self._record.emit(process, kind, text)
            self._record.emit(process, "exit", str(process.wait()))
        except RuntimeError:
            # The owner can be destroyed while the subprocess is exiting.
            pass
        finally:
            if process.stdin is not None:
                process.stdin.close()

    @Slot(object, str, str)
    def read_record(self, process, kind, text):
        if process is not self.process:
            return
        if kind == "ready" and self.state == "starting":
            self.set_state("listening")
        elif kind == "text" and text.strip():
            self.received_text = True
            self.text_ready.emit(text.strip())
        elif kind == "error":
            self.cancel()
            self.failed.emit(text)
        elif kind == "exit":
            self.finish()
            if text != "0":
                self.failed.emit("audio")
            elif not self.received_text:
                self.failed.emit("empty")

    # ---- 统一控制接口 ----

    def stop(self):
        if self.state in ("idle", "stopping"):
            return
        if self.process is not None:
            self.set_state("stopping")
            self.limit.stop()
            self.shutdown_limit.start()
            try:
                self.process.stdin.write(b"stop\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass
            return
        if self.state in ("downloading", "starting"):
            self.cancel()
            return
        # 本地录音模式：读取尾部剩余采样并送入识别队列
        self._on_audio_ready()
        self._stop_audio_capture()
        self.set_state("stopping")
        self.limit.stop()
        self.shutdown_limit.start()
        if self._speech_chunks:
            self._flush_speech_segment()
        elif self._pre_roll and not self.received_text:
            self._speech_chunks.extend(self._pre_roll)
            self._pre_roll.clear()
            self._pre_roll_len = 0
            self._flush_speech_segment()
        if self._decode_queue is not None:
            self._decode_queue.put(None)

    def finish(self):
        self.process = None
        self.limit.stop()
        self.shutdown_limit.stop()
        self.set_state("idle")

    def expire(self):
        self.cancel()
        self.failed.emit("audio")

    def cancel(self):
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._decode_queue is not None:
            self._decode_queue.put(None)
        if self._audio_source is not None or self.state in ("downloading", "starting", "listening", "stopping"):
            if self.process is None:
                self._session_id += 1
                self._finish_local()
                return
        process = self.process
        if process is None:
            return
        self.finish()
        try:
            process.kill()
        except OSError:
            pass
