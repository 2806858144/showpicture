"""Local conversation archive. Each save updates one conversation in a transaction."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSettings, QStandardPaths, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QVBoxLayout)

from fileio.drafts import decode_edit_settings
from .assistant_state import EditGuard
from .assistant_conversation import AdjustmentCard, GeneratedImageCard, PreviewChoiceCard
from .i18n import tr
from .widgets import KeyboardFocusButton


class ChatStore:
    def __init__(self, preferences):
        if preferences.format() == QSettings.Format.IniFormat:
            directory = Path(preferences.fileName()).parent
        else:
            directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "ShowPicture"
        self.path = directory / "assistant-history.sqlite3"

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=2)
        db.execute("""CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL, updated TEXT NOT NULL,
            revision INTEGER NOT NULL, payload TEXT NOT NULL)""")
        return db

    def save(self, key, revision, title, source, payload):
        timestamp = datetime.now().astimezone().isoformat(timespec="microseconds")
        with closing(self.connect()) as db, db:
            if key and db.execute("""UPDATE chats SET source=?, updated=?, revision=revision+1, payload=?
                                     WHERE id=? AND revision=?""", (source, timestamp, payload, key, revision)).rowcount:
                return key, revision + 1
            # Another window may have changed this conversation. Preserve both branches.
            key = uuid4().hex
            db.execute("INSERT INTO chats VALUES (?,?,?,?,1,?)", (key, title, source, timestamp, payload))
            return key, 1

    def entries(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT id,title,source,updated FROM chats ORDER BY updated DESC").fetchall()

    def get(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT title, revision, payload FROM chats WHERE id=?", (key,)).fetchone()
        if row is None:
            raise ValueError(tr("会话已删除。"))
        return row[0], row[1], json.loads(row[2])

    def rename(self, key, title):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE chats SET title=? WHERE id=?", (title, key))

    def delete(self, key):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM chats WHERE id=?", (key,))


def image_data(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError(tr("无法保存会话图片。"))
    return bytes(buffer.data().toBase64()).decode("ascii")


def read_image(data):
    image = QImage.fromData(QByteArray.fromBase64(data.encode("ascii")))
    if image.isNull():
        raise ValueError(tr("无法读取会话图片。"))
    return image


def transcript(conversation):
    rows = []
    for index in range(conversation.feed.count()):
        widget = conversation.feed.itemAt(index).widget()
        widget = getattr(widget, "reply_wrapper", widget)
        if hasattr(widget, "message_text"):
            rows.append({"kind": "message", "text": widget.message_text, "user": widget.bubble_frame is not None,
                         "time": widget.stamp_label.text(), "index": widget.property("historyIndex")})
        elif isinstance(widget, GeneratedImageCard):
            if not hasattr(widget, "stored_image"):
                widget.stored_image = image_data(widget.image)
            rows.append({"kind": "image", "image": widget.stored_image})
        elif isinstance(widget, PreviewChoiceCard):
            if not hasattr(widget, "stored_options"):
                widget.stored_options = [[name, image_data(pix.toImage()), steps]
                                         for (name, pix), steps in zip(widget.choices, widget.steps)]
            rows.append({"kind": "choices", "options": widget.stored_options, "index": widget.index,
                         "recipe": getattr(widget, "archive_recipe", None)})
        elif isinstance(widget, AdjustmentCard):
            rows.append({"kind": "message", "text": " · ".join([widget.target_label.text(), *[
                f"{widget.names[k].text()} {v:+}" for k, v in widget.changes.items()], widget.status.text()]),
                         "user": False, "time": "", "index": None})
    return rows


def replay(panel, rows):
    conversation = panel.conversation
    for row in rows:
        if row["kind"] == "message":
            wrapper = conversation.append_message(row["text"], user=row["user"])
            wrapper.stamp_label.setText(row["time"])
            index = row.get("index")
            if row["user"] and isinstance(index, int) and index < len(panel.messages) and panel.messages[index]["content"] == row["text"]:
                wrapper.setProperty("historyIndex", index)
        elif row["kind"] == "choices":
            card = PreviewChoiceCard([(name, None, read_image(data), steps) for name, data, steps in row["options"]])
            card.select(row["index"])
            recipe = row.get("recipe")
            card.archive_recipe = recipe
            enabled = False
            if recipe and not panel.detached:
                before = decode_edit_settings(recipe["before"])
                guard = EditGuard(panel, before, panel.scope_revision)
                enabled = guard.current() and not guard.hidden
                if enabled:
                    card.requested.connect(lambda index, c=card, g=guard, r=recipe:
                                           panel.apply_archived_choice(c, g, r, index))
            card.apply.setEnabled(enabled)
            card.refresh()
            conversation.append_card(card)
        elif row["kind"] == "image":
            conversation.append_card(GeneratedImageCard(read_image(row["image"])))


class ChatList(QListWidget):
    open_requested = Signal(str)

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        self.pressed_key = item.data(Qt.ItemDataRole.UserRole)[0] if item and event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        key = item.data(Qt.ItemDataRole.UserRole)[0] if item else None
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and key and key == getattr(self, "pressed_key", None):
            self.open_requested.emit(key)
        self.pressed_key = None

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return) and self.currentItem():
            self.open_requested.emit(self.currentItem().data(Qt.ItemDataRole.UserRole)[0])
            return
        super().keyPressEvent(event)


class HistorySidebar(QFrame):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setFixedWidth(220)
        self.heading = QLabel()
        self.close_button = KeyboardFocusButton("×")
        self.close_button.setFixedWidth(28)
        self.close_button.clicked.connect(lambda: panel.history_button.setChecked(False))
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        header.addWidget(self.close_button)
        self.list = ChatList()
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.show_menu)
        self.list.open_requested.connect(self.open_conversation)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 8, 10)
        layout.addLayout(header)
        layout.addWidget(self.empty)
        layout.addWidget(self.list, 1)
        self.hide()
        self.retranslate()

    def retranslate(self):
        self.heading.setText(tr("历史会话"))
        self.close_button.setAccessibleName(tr("隐藏会话历史"))
        self.close_button.setToolTip(tr("隐藏会话历史"))
        self.empty.setText(tr("还没有保存的对话。"))
        self.list.setAccessibleName(tr("历史会话"))

    def refresh(self):
        try:
            rows = self.panel.chat_store.entries()
        except (sqlite3.Error, OSError) as error:
            self.empty.setText(tr("无法访问本地会话记录：{reason}", reason=str(error)))
            self.empty.show()
            self.list.clear()
            return
        top = self.list.verticalScrollBar().value()
        self.list.clear()
        for key, title, source, updated in rows:
            date = datetime.fromisoformat(updated).astimezone().strftime("%Y-%m-%d %H:%M")
            association = Path(source).name if source else tr("无关联照片")
            item = QListWidgetItem(f"{title}\n{association}  ·  {date}")
            item.setToolTip(source or association)
            item.setData(Qt.ItemDataRole.UserRole, (key, title))
            self.list.addItem(item)
            if key == self.panel.chat_id:
                self.list.setCurrentItem(item)
        self.list.verticalScrollBar().setValue(top)
        self.empty.setText(tr("还没有保存的对话。"))
        self.empty.setVisible(not rows)

    def open_conversation(self, key):
        try:
            self.panel.open_chat(key)
        except (OSError, TypeError, ValueError, sqlite3.Error) as error:
            self.panel.history_error(error)
        self.refresh()

    def show_menu(self, position):
        item = self.list.itemAt(position)
        if not item or self.panel.busy:
            return
        key, title = item.data(Qt.ItemDataRole.UserRole)
        source = item.toolTip()
        menu = QMenu(self)
        rename = menu.addAction(tr("重命名"))
        delete = menu.addAction(tr("删除"))
        action = menu.exec(self.list.viewport().mapToGlobal(position))
        try:
            if action is rename:
                self.rename(key, title, source)
            elif action is delete:
                self.remove(key, title)
        except (sqlite3.Error, OSError) as error:
            self.panel.history_error(error)
        finally:
            menu.deleteLater()
            self.refresh()

    def rename(self, key, title, source):
        value, ok = QInputDialog.getText(self, tr("重命名会话"), tr("会话名称"), text=title)
        if ok and value.strip():
            name = value.strip()[:100]
            self.panel.chat_store.rename(key, name)
            if key == self.panel.chat_id and self.panel.chat_caption.isVisible():
                self.panel.chat_caption.setText(f"{name} · {Path(source).name}")

    def remove(self, key, title):
        if QMessageBox.question(self, tr("删除会话"), tr("删除「{title}」的本地对话记录？", title=title),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.panel.chat_store.delete(key)
            if key == self.panel.chat_id:
                self.panel.reset_session(archive=False)
