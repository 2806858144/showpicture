from PySide6.QtCore import QEvent, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QGridLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from editor.i18n import tr
from editor.widgets import DragScrollArea, PanelTabBar, SliderRow, panel_heading
from editor.worker import FaceThumbnailTask
from fileio.images import rgb_on_white, to_qimage
from .presets import (
    FACE_PRESETS, FACE_THEMES, IMAGE_PRESETS, IMAGE_THEMES, THUMBNAIL_SIZE,
    FilterSettings, apply_image_filter, thumbnail,
)


class FilterTile(QWidget):
    def __init__(self, preview: QToolButton, star: QToolButton):
        super().__init__()
        self.setObjectName("filterTile")
        self.preview, self.star = preview, star
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(preview, 0, 0)
        caption_action = QVBoxLayout()
        caption_action.setContentsMargins(0, 0, 4, 4)
        caption_action.addWidget(star, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addLayout(caption_action, 0, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        star.hide()
        preview.installEventFilter(self)
        star.installEventFilter(self)

    def enterEvent(self, event) -> None:
        self.star.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.star.setVisible(self.preview.hasFocus() or self.star.hasFocus())
        super().leaveEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self.star.show()
        elif event.type() == QEvent.Type.FocusOut:
            QTimer.singleShot(0, self, self.sync_star)
        return super().eventFilter(watched, event)

    def sync_star(self) -> None:
        self.star.setVisible(self.underMouse() or self.preview.hasFocus() or self.star.hasFocus())


class FilterPanel(QWidget):
    changed = Signal()
    IMAGE, FACE, FAVORITES = range(3)

    def __init__(self, preferences, pool):
        super().__init__()
        self.preferences = preferences
        self.pool = pool
        self.presets = IMAGE_PRESETS | FACE_PRESETS
        self.favorites = [key for key in dict.fromkeys(preferences.value("filters/favorites", [], type=list))
                          if key in self.presets]
        self.edits = [FilterSettings(), FilterSettings()]
        self.mode = self.IMAGE
        self.syncing = False
        self.source = self.face_analysis = None
        self.face_count = None
        self.requested_thumbnails = False
        self.tiles = {}
        self.favorite_buttons = {}
        self.clear_buttons = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 16, 0, 0)
        layout.setSpacing(8)
        header = QVBoxLayout()
        header.setContentsMargins(16, 0, 16, 0)
        header.setSpacing(8)
        layout.addLayout(header)
        self.tabs = PanelTabBar()
        self.tabs.setAccessibleName("滤镜类别")
        for label in ("滤镜", "人脸滤镜", "收藏"):
            self.tabs.addTab(label)
        header.addWidget(self.tabs)

        self.intensity = SliderRow("强度", 0, 100, 100)
        self.intensity.slider.valueChanged.connect(self.change_strength)
        header.addWidget(self.intensity)
        self.face_info = QLabel()
        self.face_info.setObjectName("filterHint")
        header.addWidget(self.face_info)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        for mode, themes in ((self.IMAGE, IMAGE_THEMES), (self.FACE, FACE_THEMES)):
            content, page = self.make_page()
            button = QPushButton("无滤镜" if mode == self.IMAGE else "无人脸滤镜")
            button.setObjectName("filterClear")
            button.setCheckable(True)
            button.clicked.connect(lambda _, mode=mode: self.select_preset("", mode))
            page.addWidget(button)
            self.clear_buttons.append(button)
            if mode == self.FACE:
                hint = QLabel("仅作用于检测到的人脸")
                hint.setObjectName("filterHint")
                page.addWidget(hint)
            for title, presets in themes:
                _, grid = self.make_group(page, title)
                for index, preset in enumerate(presets):
                    grid.addWidget(self.make_tile(preset), index // 2, index % 2)
            page.addStretch()
            self.pages.addWidget(DragScrollArea(content))

        content, page = self.make_page()
        self.empty_favorites = QLabel("将鼠标移到滤镜上，点击 ☆ 收藏。")
        self.empty_favorites.setObjectName("filterHint")
        self.empty_favorites.setWordWrap(True)
        page.addWidget(self.empty_favorites)
        self.favorite_groups = (self.make_group(page, "普通滤镜"), self.make_group(page, "人脸滤镜"))
        self.favorite_tiles = {key: self.make_tile(preset) for key, preset in self.presets.items()}
        for key, tile in self.favorite_tiles.items():
            tile.setParent(self.favorite_groups[self.preset_mode(key)][0])
            tile.hide()
        page.addStretch()
        self.pages.addWidget(DragScrollArea(content))
        self.tabs.currentChanged.connect(self.show_page)
        self.intensity.slider.installEventFilter(self)
        self.intensity.value.installEventFilter(self)
        self.update_favorites()
        self.set_settings(*self.edits)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Wheel:
            return self.pages.currentWidget().scroll_parameter_wheel(event)
        return super().eventFilter(watched, event)

    @staticmethod
    def make_page():
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 0, 16, 16)
        layout.setSpacing(8)
        return content, layout

    @staticmethod
    def make_group(page, title):
        group = QWidget()
        layout = QVBoxLayout(group)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(7)
        layout.addWidget(panel_heading(title))
        grid = QGridLayout()
        grid.setSpacing(6)
        for column in range(2):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        page.addWidget(group)
        return group, grid

    def make_tile(self, preset):
        button = QToolButton()
        button.setObjectName("filterPreset")
        button.setCheckable(True)
        button.setText(preset.name)
        button.setToolTip(preset.name)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        button.setIconSize(QSize(*THUMBNAIL_SIZE))
        button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        button.setFixedHeight(THUMBNAIL_SIZE[1] + 38)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.clicked.connect(lambda _: self.select_preset(preset.key, self.preset_mode(preset.key)))
        self.tiles.setdefault(preset.key, []).append(button)

        star = QToolButton()
        star.setObjectName("filterFavorite")
        star.setCheckable(True)
        star.setFixedSize(22, 22)
        star.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        star.clicked.connect(lambda checked: self.toggle_favorite(preset.key, checked))
        self.favorite_buttons.setdefault(preset.key, []).append(star)
        return FilterTile(button, star)

    @staticmethod
    def preset_mode(key):
        return FilterPanel.FACE if key in FACE_PRESETS else FilterPanel.IMAGE

    def update_favorites(self):
        self.update_favorite_captions()
        self.empty_favorites.setVisible(not self.favorites)
        for mode, (group, grid) in enumerate(self.favorite_groups):
            while grid.count():
                grid.takeAt(0).widget().hide()
            keys = [key for key in self.favorites if self.preset_mode(key) == mode]
            for index, key in enumerate(keys):
                tile = self.favorite_tiles[key]
                grid.addWidget(tile, index // 2, index % 2)
                tile.show()
            group.setVisible(bool(keys))

    def update_favorite_captions(self):
        for key, buttons in self.favorite_buttons.items():
            saved = key in self.favorites
            name = tr(self.presets[key].name)
            for button in buttons:
                button.setChecked(saved)
                button.setText("★" if saved else "☆")
                label = tr("取消收藏：{name}" if saved else "收藏：{name}", name=name)
                button.setAccessibleName(label)
                button.setToolTip(label)

    def retranslate(self):
        self.update_favorite_captions()
        self.set_face_count(self.face_count)

    def toggle_favorite(self, key, checked):
        if checked and key not in self.favorites:
            self.favorites.append(key)
        elif not checked and key in self.favorites:
            self.favorites.remove(key)
        self.preferences.setValue("filters/favorites", self.favorites)
        self.update_favorites()
        self.show_page(self.tabs.currentIndex())

    def set_settings(self, image_filter, face_filter):
        previous_face = self.edits[self.FACE]
        self.edits[:] = image_filter, face_filter
        if previous_face != face_filter:
            self.face_count = None
            self.face_info.clear()
        for mode, button in enumerate(self.clear_buttons):
            button.setChecked(not self.edits[mode].preset_id)
        for key, buttons in self.tiles.items():
            for button in buttons:
                button.setChecked(key == self.edits[self.preset_mode(key)].preset_id)
        self.sync_intensity()

    def settings(self):
        return tuple(self.edits)

    def select_preset(self, key, mode):
        self.mode = mode
        if key == self.edits[mode].preset_id:
            self.set_settings(*self.edits)
            return
        updated = self.edits.copy()
        updated[mode] = FilterSettings(key)
        self.set_settings(*updated)
        self.changed.emit()

    def show_page(self, index):
        self.pages.setCurrentIndex(index)
        if index != self.FAVORITES:
            self.mode = index
        elif self.edits[self.mode].preset_id not in self.favorites:
            self.mode = next((mode for mode, edit in enumerate(self.edits) if edit.preset_id in self.favorites), self.IMAGE)
        self.sync_intensity()
        self.request_face_thumbnails()

    def sync_intensity(self):
        edit = self.edits[self.mode]
        available = bool(edit.preset_id)
        if self.tabs.currentIndex() == self.FAVORITES:
            available = edit.preset_id in self.favorites
        self.intensity.setVisible(available)
        label = "人脸滤镜强度" if self.mode == self.FACE else "滤镜强度"
        self.intensity.title.setText(tr(label if self.tabs.currentIndex() == self.FAVORITES else "强度"))
        self.intensity.slider.setAccessibleName(tr(label))
        self.syncing = True
        self.intensity.slider.setValue(edit.strength)
        self.syncing = False
        self.face_info.setVisible(available and self.mode == self.FACE and bool(self.face_info.text()))

    def change_strength(self, strength):
        if self.syncing:
            return
        current = self.edits[self.mode]
        self.edits[self.mode] = FilterSettings(current.preset_id, strength)
        if not strength and self.mode == self.FACE:
            self.set_face_count(None)
        self.changed.emit()

    def set_face_count(self, count):
        self.face_count = count
        label = "" if count is None else tr("检测到 {count} 张人脸", count=count) if count else tr("未检测到人脸")
        self.face_info.setText(label)
        self.sync_intensity()

    def set_source(self, source, face_analysis):
        self.source, self.face_analysis = source, face_analysis
        self.requested_thumbnails = False
        sample = rgb_on_white(thumbnail(source))
        for key in IMAGE_PRESETS:
            self.set_icon(key, to_qimage(apply_image_filter(sample, FilterSettings(key))))
        original = to_qimage(sample)
        for key in FACE_PRESETS:
            self.set_icon(key, original)
        self.request_face_thumbnails()

    def set_icon(self, key, image):
        icon = QIcon(QPixmap.fromImage(image))
        for button in self.tiles[key]:
            button.setIcon(icon)

    def request_face_thumbnails(self):
        page = self.tabs.currentIndex()
        show_faces = page == self.FACE or (page == self.FAVORITES and any(key in FACE_PRESETS for key in self.favorites))
        if self.source is None or self.requested_thumbnails or not self.isVisible() or not show_faces:
            return
        self.requested_thumbnails = True
        task = FaceThumbnailTask(self.source, self.face_analysis)
        task.signals.finished.connect(self.finish_face_thumbnails)
        self.pool.start(task, -1)

    def finish_face_thumbnails(self, source, images):
        if source is self.source:
            for key, image in images.items():
                self.set_icon(key, image)

    def showEvent(self, event):
        super().showEvent(event)
        self.request_face_thumbnails()
