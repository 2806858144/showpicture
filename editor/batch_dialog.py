from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from fileio.images import IMAGE_FILTER
from .batch_export import BatchExportTask, BatchOptions
from .parameter_groups import ParameterGroups, group_names
from .pipeline import EditSettings
from .widgets import DropdownBox, StepSpinBox


class BatchExportDialog(QDialog):
    def __init__(self, pool, current, copied, styles, source_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("批量导出")
        self.resize(700, 640)
        self.pool = pool
        self.current = current
        self.copied = copied
        self.styles = [None, *(style for _, style in styles)]
        self.start_dir = str(source_path.parent) if source_path is not None else ""
        self.directory = None
        self.task = None
        self.successes = self.failures = 0

        self.add_button = QPushButton("添加图片…")
        self.add_button.clicked.connect(self.add_files)
        self.remove_button = QPushButton("移除所选")
        self.remove_button.clicked.connect(self.remove_files)
        self.count = QLabel()
        self.count.setObjectName("fileInfo")
        files_bar = QHBoxLayout()
        files_bar.addWidget(self.add_button)
        files_bar.addWidget(self.remove_button)
        files_bar.addStretch()
        files_bar.addWidget(self.count)
        self.files = QTreeWidget()
        self.files.setObjectName("batchFiles")
        self.files.setAccessibleName("批量导出文件")
        self.files.setHeaderLabels(("原图", "结果"))
        self.files.setRootIsDecorated(False)
        self.files.setUniformRowHeights(True)
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.files.header().resizeSection(0, 225)
        self.files.itemSelectionChanged.connect(self.update_availability)
        self.files.setMinimumHeight(130)

        self.settings_panel = QWidget()
        self.form = QFormLayout(self.settings_panel)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.parameter_source = DropdownBox()
        self.parameter_source.setAccessibleName("固定参数来源")
        if copied:
            self.parameter_source.addItem("已复制的参数", "copied")
        if current is not None:
            self.parameter_source.addItem("当前图片的参数", "current")
        self.parameter_source.addItem("无固定参数", "none")
        self.groups = ParameterGroups()
        self.copied_groups = QLabel(group_names(copied))
        self.copied_groups.setObjectName("fileInfo")
        self.form.addRow("固定参数", self.parameter_source)
        self.form.addRow("工具组", self.groups)
        self.form.addRow("工具组", self.copied_groups)
        self.style = DropdownBox()
        self.style.setAccessibleName("随图匹配的调色风格")
        self.style.addItem("使用固定调色参数")
        self.style.addItems([name for name, _ in styles])
        self.style.setToolTip("选择风格后，每张图会单独匹配全局调色。")
        self.form.addRow("调色风格", self.style)
        self.parameter_source.currentIndexChanged.connect(self.update_groups)

        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setAccessibleName("输出文件夹")
        self.folder.setPlaceholderText("选择输出文件夹")
        choose_folder = QPushButton("选择…")
        choose_folder.clicked.connect(self.select_directory)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(choose_folder)
        self.form.addRow("输出文件夹", folder_row)

        self.long_edge = StepSpinBox()
        self.long_edge.setAccessibleName("输出长边")
        self.long_edge.setRange(0, 12000)
        self.long_edge.setSpecialValueText("保持原尺寸")
        self.long_edge.setSuffix(" 像素")
        self.long_edge.setValue(2048)
        self.form.addRow("输出长边", self.long_edge)
        self.format = DropdownBox()
        self.format.setAccessibleName("文件格式")
        self.format.addItem("PNG", b"png")
        self.format.addItem("JPEG", b"jpeg")
        self.quality = StepSpinBox()
        self.quality.setAccessibleName("JPEG 质量")
        self.quality.setRange(1, 100)
        self.quality.setValue(95)
        self.form.addRow("文件格式", self.format)
        self.form.addRow("JPEG 质量", self.quality)
        self.format.currentIndexChanged.connect(self.update_format)

        self.naming = DropdownBox()
        self.naming.setAccessibleName("命名方式")
        self.naming.addItem("原文件名 + 后缀", "suffix")
        self.naming.addItem("前缀 + 编号", "sequence")
        self.suffix = QLineEdit("-edited")
        self.suffix.setAccessibleName("文件名后缀")
        self.prefix = QLineEdit("image-")
        self.prefix.setAccessibleName("文件名前缀")
        self.form.addRow("命名方式", self.naming)
        self.form.addRow("文件名后缀", self.suffix)
        self.form.addRow("文件名前缀", self.prefix)
        self.naming.currentIndexChanged.connect(self.update_naming)

        self.progress = QProgressBar()
        self.progress.setObjectName("batchProgress")
        self.progress.hide()
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(self.summary.fontMetrics().height() + 4)
        self.summary.hide()
        self.start_button = QPushButton("开始导出")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_batch)
        self.close_button = QPushButton("关闭")
        self.close_button.clicked.connect(self.reject)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.close_button)
        actions.addWidget(self.start_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addLayout(files_bar)
        layout.addWidget(self.files, 1)
        layout.addWidget(self.settings_panel)
        layout.addWidget(self.progress)
        layout.addWidget(self.summary)
        layout.addLayout(actions)
        self.update_groups()
        self.update_format()
        self.update_naming()
        self.update_availability()

    def update_groups(self):
        source = self.parameter_source.currentData()
        self.form.setRowVisible(self.groups, source == "current")
        self.form.setRowVisible(self.copied_groups, source == "copied")

    def update_format(self):
        self.form.setRowVisible(self.quality, self.format.currentData() == b"jpeg")

    def update_naming(self):
        sequence = self.naming.currentData() == "sequence"
        self.form.setRowVisible(self.prefix, sequence)
        self.form.setRowVisible(self.suffix, not sequence)

    def update_availability(self):
        count = self.files.topLevelItemCount()
        idle = self.task is None
        self.count.setText(f"{count} 张图片")
        self.settings_panel.setEnabled(idle)
        self.add_button.setEnabled(idle)
        self.remove_button.setEnabled(idle and bool(self.files.selectedItems()))
        self.start_button.setEnabled(idle and count > 0 and self.directory is not None)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "添加批量导出的图片", self.start_dir, IMAGE_FILTER)
        if not paths:
            return
        self.start_dir = str(Path(paths[0]).parent)
        known = {str(path).casefold() for path in self.sources()}
        for filename in paths:
            path = Path(filename).absolute()
            if str(path).casefold() in known:
                continue
            item = QTreeWidgetItem((path.name, "待处理"))
            item.setData(0, Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(0, str(path))
            self.files.addTopLevelItem(item)
            known.add(str(path).casefold())
        self.update_availability()

    def remove_files(self):
        for item in self.files.selectedItems():
            self.files.takeTopLevelItem(self.files.indexOfTopLevelItem(item))
        self.update_availability()

    def sources(self):
        return tuple(Path(self.files.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole))
                     for i in range(self.files.topLevelItemCount()))

    def select_directory(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出文件夹", str(self.directory or self.start_dir))
        if path:
            self.directory = Path(path)
            self.folder.setText(path)
            self.folder.setToolTip(path)
            self.update_availability()

    def start_batch(self):
        sources = self.sources()
        if self.task is not None or not sources or self.directory is None:
            return
        naming = self.naming.currentData()
        affix = self.prefix.text() if naming == "sequence" else self.suffix.text()
        options = BatchOptions(self.directory, self.long_edge.value(), self.format.currentData(),
                               self.quality.value(), naming, affix)
        try:
            options.validate()
        except (OSError, ValueError) as error:
            self.summary.setText(str(error))
            self.summary.show()
            return
        source = self.parameter_source.currentData()
        parameters = {}
        if source == "current":
            parameters = self.groups.capture(self.current)
        elif source == "copied":
            parameters = self.copied
        edits = replace(EditSettings(), **parameters)
        self.successes = self.failures = 0
        for index in range(len(sources)):
            item = self.files.topLevelItem(index)
            item.setText(1, "待处理")
            item.setToolTip(1, "")
        self.progress.setRange(0, len(sources))
        self.progress.setValue(0)
        self.progress.show()
        self.summary.setText("正在导出…")
        self.summary.show()
        self.close_button.setText("停止")
        self.task = BatchExportTask(sources, edits, self.styles[self.style.currentIndex()], options)
        self.task.signals.item_finished.connect(self.finish_item)
        self.task.signals.finished.connect(self.finish_batch)
        self.update_availability()
        self.pool.start(self.task)

    def finish_item(self, index, destination, error):
        item = self.files.topLevelItem(index)
        if error:
            self.failures += 1
            item.setText(1, f"失败 · {error}")
            item.setToolTip(1, f"{item.toolTip(0)}\n{error}")
        else:
            self.successes += 1
            item.setText(1, f"已导出 · {destination.name}")
            item.setToolTip(1, str(destination))
        self.progress.setValue(index + 1)

    def finish_batch(self, stopped, error):
        self.task = None
        total = self.files.topLevelItemCount()
        remaining = total - self.successes - self.failures
        for index in range(total - remaining, total):
            self.files.topLevelItem(index).setText(1, "未处理")
        if error:
            self.summary.setText(f"无法批量导出 · {error}")
        else:
            outcome = "已停止" if stopped else "批量导出结束"
            self.summary.setText(f"{outcome} · 成功 {self.successes} 张，失败 {self.failures} 张，未处理 {remaining} 张")
        self.close_button.setText("关闭")
        self.close_button.setEnabled(True)
        self.update_availability()

    def reject(self):
        if self.task is None:
            super().reject()
            return
        self.task.stop.set()
        self.summary.setText("正在停止…")
        self.close_button.setEnabled(False)
