from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath
import re
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QSize, Signal

from fileio.images import encode_image, load_image, save_new_encoded, scale_image, to_qimage
from tone.styles import fit_style
from .i18n import tr
from .pipeline import EditSettings, color_analysis_image, render_image


@dataclass(frozen=True)
class BatchOptions:
    directory: Path
    long_edge: int
    image_format: bytes
    quality: int
    naming: str
    affix: str

    def validate(self):
        if not self.directory.is_dir():
            raise ValueError("请选择有效的输出文件夹。")
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', self.affix):
            raise ValueError("文件名前缀和后缀不能包含路径分隔符或特殊符号。")

    def dimensions(self, width, height):
        if not self.long_edge:
            return QSize(width, height)
        ratio = self.long_edge / max(width, height)
        return QSize(max(1, round(width * ratio)), max(1, round(height * ratio)))

    def stem_for(self, source: Path, index: int) -> str:
        if self.naming == "sequence":
            return f"{self.affix}{index + 1:03d}"
        return f"{source.stem}{self.affix}"

    @property
    def extension(self):
        return ".jpg" if self.image_format == b"jpeg" else ".png"


def reserve_destination(options: BatchOptions, stem: str, used: set[str]) -> Path:
    filename = stem + options.extension
    if PureWindowsPath(filename).is_reserved():
        raise ValueError(tr("不能使用文件名 {file}。", file=filename))
    number = 2
    while filename.casefold() in used:
        filename = f"{stem}-{number}{options.extension}"
        number += 1
    used.add(filename.casefold())
    return options.directory / filename


class BatchSignals(QObject):
    item_finished = Signal(int, object, str)
    finished = Signal(bool, str)


@dataclass(frozen=True)
class BatchEntry:
    source: Path
    edits: EditSettings


class BatchExportTask(QRunnable):
    def __init__(self, entries: tuple[BatchEntry, ...], style, options: BatchOptions):
        super().__init__()
        self.entries = entries
        self.style = style
        self.options = options
        self.stop = Event()
        self.signals = BatchSignals()

    def run(self):
        try:
            self.options.validate()
            directory = self.options.directory.resolve()
            options = replace(self.options, directory=directory)
            used = {entry.name.casefold() for entry in directory.iterdir()}
        except (OSError, RuntimeError, ValueError) as error:
            self.signals.finished.emit(False, str(error))
            return
        for entry in self.entries:
            path = entry.source
            try:
                if path.parent.resolve() == directory:
                    used.add(path.name.casefold())
            except (OSError, RuntimeError):
                # Report unreadable paths on their own rows when processing the images.
                continue

        for index, entry in enumerate(self.entries):
            if self.stop.is_set():
                break
            try:
                stem = options.stem_for(entry.source, index)
                destination = reserve_destination(options, stem, used)
                data = self.encode_entry(entry)
                while not self.stop.is_set():
                    try:
                        save_new_encoded(data, destination)
                    except FileExistsError:
                        destination = reserve_destination(options, stem, used)
                    else:
                        self.signals.item_finished.emit(index, destination, "")
                        break
            except Exception as error:
                self.signals.item_finished.emit(index, None, str(error) or type(error).__name__)
        self.signals.finished.emit(self.stop.is_set(), "")

    def encode_entry(self, entry: BatchEntry):
        original = load_image(str(entry.source))
        edits = entry.edits
        if self.style is not None:
            tone = fit_style(color_analysis_image(original, edits), self.style)
            edits = replace(edits, tone=tone)
        rendered, _ = render_image(original, edits, preview=False)
        height, width = rendered.shape[:2]
        output = scale_image(to_qimage(rendered), self.options.dimensions(width, height))
        return encode_image(output, self.options.image_format, self.options.quality)
