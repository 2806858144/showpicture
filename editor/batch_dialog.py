from pathlib import Path
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from fileio.images import IMAGE_FILTER
from .i18n import tr
from .batch_export import BatchEntry, BatchExportTask, BatchOptions
from .parameter_groups import ParameterGroups, apply_parameters, group_names
from .pipeline import EditSettings
from .squish_switch import SquishSwitch
from .widgets import DropdownBox, StepSpinBox


class BatchExportDialog(QDialog):
    def __init__(self, pool, current, copied, styles, source_path, parent=None, *, queue=None, initial=None):
        super().__init__(parent)
        self.setWindowTitle(tr("批量导出") if queue is None else tr("导出队列"))
        self.resize(700, 640)
        self.pool = pool
        self.current = current
        self.copied = copied
        self.queue = queue
        initial = initial or {}
        self.exported = {}
        self.failed = set()
        self.styles = [None, *(style for _, style in styles)]
        self.start_dir = str(source_path.parent) if source_path is not None else ""
        self.directory = None
        self.task = None
        self.active_rows = []
        self.successes = self.failures = 0

        self.add_button = QPushButton(tr("添加图片…"))
        self.add_button.clicked.connect(self.add_files)
        self.remove_button = QPushButton(tr("移除所选"))
        self.remove_button.clicked.connect(self.remove_files)
        self.count = QLabel()
        self.count.setObjectName("fileInfo")
        files_bar = QHBoxLayout()
        files_bar.addWidget(self.add_button)
        self.add_button.setVisible(queue is None)
        files_bar.addWidget(self.remove_button)
        files_bar.addStretch()
        files_bar.addWidget(self.count)
        self.files = QTreeWidget()
        self.files.setObjectName("batchFiles")
        self.files.setAccessibleName(tr("批量导出文件"))
        self.files.setHeaderLabels((tr("原图"), tr("结果")))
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
        self.parameter_source.setAccessibleName(tr("固定参数来源"))
        if copied:
            self.parameter_source.addItem(tr("已复制的参数"), "copied")
        if current is not None:
            self.parameter_source.addItem(tr("当前图片的参数"), "current")
        self.parameter_source.addItem(tr("无固定参数"), "none")
        colors = getattr(parent, "colors", None)
        self.groups = ParameterGroups(colors=colors) if queue is None else None
        self.copied_groups = QLabel(group_names(copied))
        self.copied_groups.setObjectName("fileInfo")
        self.form.addRow(tr("固定参数"), self.parameter_source)
        if self.groups is not None:
            self.form.addRow(tr("工具组"), self.groups)
        self.form.addRow(tr("工具组"), self.copied_groups)
        self.style = DropdownBox()
        self.style.setAccessibleName(tr("随图匹配的调色风格"))
        self.style.addItem(tr("使用固定调色参数"))
        self.style.addItems([name for name, _ in styles])
        self.style.setToolTip(tr("选择风格后，每张图会单独匹配全局调色。"))
        self.form.addRow(tr("调色风格"), self.style)
        self.copy_tone = SquishSwitch("将当前全局调色参数应用到队列中的每张图片", colors=colors)
        self.form.addRow(self.copy_tone)
        self.form.setRowVisible(self.copy_tone, queue is not None and current is not None)
        self.copy_tone.setChecked(current is not None and initial.get("copy_current_tone", False))
        self.parameter_source.currentIndexChanged.connect(self.update_groups)

        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setAccessibleName(tr("输出文件夹"))
        self.folder.setPlaceholderText(tr("选择输出文件夹"))
        choose_folder = QPushButton(tr("选择…"))
        choose_folder.clicked.connect(self.select_directory)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(choose_folder)
        self.form.addRow(tr("输出文件夹"), folder_row)

        self.long_edge = StepSpinBox()
        self.long_edge.setAccessibleName(tr("输出长边"))
        self.long_edge.setRange(0, 12000)
        self.long_edge.setSpecialValueText(tr("保持原尺寸"))
        self.long_edge.setSuffix(tr(" 像素"))
        self.long_edge.setValue(initial.get("long_edge", 2048 if queue is None else 0))
        self.form.addRow(tr("输出长边"), self.long_edge)
        self.format = DropdownBox()
        self.format.setAccessibleName(tr("文件格式"))
        self.format.addItem("PNG", b"png")
        self.format.addItem("JPEG", b"jpeg")
        self.quality = StepSpinBox()
        self.quality.setAccessibleName(tr("JPEG 质量"))
        self.quality.setRange(1, 100)
        self.format.setCurrentIndex(1 if initial.get("format") == "jpeg" else 0)
        self.quality.setValue(initial.get("quality", 95))
        self.form.addRow(tr("文件格式"), self.format)
        self.form.addRow(tr("JPEG 质量"), self.quality)
        self.format.currentIndexChanged.connect(self.update_format)

        self.naming = DropdownBox()
        self.naming.setAccessibleName(tr("命名方式"))
        self.naming.addItem(tr("原文件名 + 后缀"), "suffix")
        self.naming.addItem(tr("前缀 + 编号"), "sequence")
        self.suffix = QLineEdit("-edited")
        self.suffix.setAccessibleName(tr("文件名后缀"))
        self.prefix = QLineEdit("image-")
        self.prefix.setAccessibleName(tr("文件名前缀"))
        self.form.addRow(tr("命名方式"), self.naming)
        self.form.addRow(tr("文件名后缀"), self.suffix)
        self.form.addRow(tr("文件名前缀"), self.prefix)
        self.naming.currentIndexChanged.connect(self.update_naming)

        self.progress = QProgressBar()
        self.progress.setObjectName("batchProgress")
        self.progress.hide()
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(self.summary.fontMetrics().height() + 4)
        self.summary.hide()
        self.start_button = QPushButton(tr("开始导出"))
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_batch)
        self.close_button = QPushButton(tr("关闭"))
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
        if queue is not None:
            for path in queue:
                self.add_source(path)
        self.update_availability()

    def update_groups(self):
        if self.queue is not None:
            for field in (self.parameter_source, self.copied_groups, self.style):
                self.form.setRowVisible(field, False)
            return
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
        count = self.files.topLevelItemCount() if self.queue is None else len(self.queue)
        idle = self.task is None
        self.count.setText(tr("{count} 张图片" if self.queue is None else "待导出 {count} 张", count=count))
        self.settings_panel.setEnabled(idle)
        self.add_button.setEnabled(idle)
        self.remove_button.setEnabled(idle and bool(self.files.selectedItems()))
        self.start_button.setEnabled(idle and count > 0 and self.directory is not None)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("添加批量导出的图片"), self.start_dir, tr(IMAGE_FILTER))
        if not paths:
            return
        self.start_dir = str(Path(paths[0]).parent)
        known = {str(path).casefold() for path in self.sources()}
        for filename in paths:
            path = Path(filename).absolute()
            if str(path).casefold() in known:
                continue
            self.add_source(path)
            known.add(str(path).casefold())
        self.update_availability()

    def remove_files(self):
        for item in self.files.selectedItems():
            if self.queue is not None:
                path = self.source_for(item)
                self.queue.pop(path, None)
                self.failed.discard(path)
            self.files.takeTopLevelItem(self.files.indexOfTopLevelItem(item))
        self.update_availability()

    def add_source(self, path):
        item = QTreeWidgetItem((path.name, tr("待处理")))
        item.setData(0, Qt.ItemDataRole.UserRole, str(path))
        item.setToolTip(0, str(path))
        self.files.addTopLevelItem(item)

    @staticmethod
    def source_for(item):
        return Path(item.data(0, Qt.ItemDataRole.UserRole))

    def sources(self):
        return tuple(self.source_for(self.files.topLevelItem(i))
                     for i in range(self.files.topLevelItemCount()))

    def select_directory(self):
        path = QFileDialog.getExistingDirectory(self, tr("选择输出文件夹"), str(self.directory or self.start_dir))
        if path:
            self.directory = Path(path)
            self.folder.setText(path)
            self.folder.setToolTip(path)
            self.update_availability()

    def start_batch(self):
        if self.task is not None or self.directory is None:
            return
        rows = [self.files.topLevelItem(i) for i in range(self.files.topLevelItemCount())]
        if self.queue is not None:
            rows = [item for item in rows if self.source_for(item) in self.queue]
        if not rows:
            return
        naming = self.naming.currentData()
        affix = self.prefix.text() if naming == "sequence" else self.suffix.text()
        options = BatchOptions(self.directory, self.long_edge.value(), self.format.currentData(),
                               self.quality.value(), naming, affix)
        try:
            options.validate()
        except (OSError, ValueError) as error:
            self.summary.setText(tr(str(error)))
            self.summary.show()
            return
        sources = tuple(self.source_for(item) for item in rows)
        if self.queue is None:
            source = self.parameter_source.currentData()
            parameters = {}
            if source == "current":
                parameters = self.groups.capture(self.current)
            elif source == "copied":
                parameters = self.copied
            edits = apply_parameters(EditSettings(), parameters)
            entries = tuple(BatchEntry(path, edits) for path in sources)
            style = self.styles[self.style.currentIndex()]
        else:
            entries = tuple(BatchEntry(path, self.queue[path]) for path in sources)
            if self.copy_tone.isChecked():
                entries = tuple(BatchEntry(e.source, replace(e.edits, tone=self.current.tone)) for e in entries)
            style = None
        self.successes = self.failures = 0
        self.active_rows = rows
        for item in rows:
            item.setText(1, tr("待处理"))
            item.setToolTip(1, "")
        self.progress.setRange(0, len(sources))
        self.progress.setValue(0)
        self.progress.show()
        self.summary.setText(tr("正在导出…"))
        self.summary.show()
        self.close_button.setText(tr("停止"))
        self.task = BatchExportTask(entries, style, options)
        self.task.signals.item_finished.connect(self.finish_item)
        self.task.signals.finished.connect(self.finish_batch)
        self.update_availability()
        self.pool.start(self.task)

    def finish_item(self, index, destination, error):
        item = self.active_rows[index]
        if error:
            self.failures += 1
            if self.queue is not None:
                self.failed.add(self.source_for(item))
            item.setText(1, tr("失败 · {error}", error=tr(error)))
            item.setToolTip(1, f"{item.toolTip(0)}\n{tr(error)}")
        else:
            self.successes += 1
            if self.queue is not None:
                path = self.source_for(item)
                self.exported[path] = self.task.entries[index].edits
                self.queue.pop(path)
                self.failed.discard(path)
            item.setText(1, tr("已导出 · {file}", file=destination.name))
            item.setToolTip(1, str(destination))
        self.progress.setValue(index + 1)

    def finish_batch(self, stopped, error):
        self.task = None
        total = len(self.active_rows)
        remaining = total - self.successes - self.failures
        for index in range(total - remaining, total):
            self.active_rows[index].setText(1, tr("未处理"))
        self.active_rows = []
        if error:
            self.summary.setText(tr("无法批量导出 · {error}", error=tr(error)))
        else:
            outcome = tr("已停止") if stopped else tr("批量导出结束")
            self.summary.setText(tr("{outcome} · 成功 {successes} 张，失败 {failures} 张，未处理 {remaining} 张",
                                    outcome=outcome, successes=self.successes, failures=self.failures, remaining=remaining))
        self.close_button.setText(tr("关闭"))
        self.close_button.setEnabled(True)
        self.update_availability()

    def reject(self):
        if self.task is None:
            super().reject()
            return
        self.task.stop.set()
        self.summary.setText(tr("正在停止…"))
        self.close_button.setEnabled(False)
