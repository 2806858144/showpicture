import json
from dataclasses import replace
from math import ceil

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPointF, QRectF, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QSizePolicy, QStyle, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from fileio.images import has_transparency, to_array, to_qimage
from overlay.annotations import add_overlays
from tone.local import MASK_NAMES
from .assistant_avatar import AvatarButton
from .assistant_background import BackgroundEdit
from .assistant_client import (
    AssistantClient, FIELDS, INSTRUCTIONS, LOCAL_FIELDS, NONNEGATIVE_FIELDS, endpoint, endpoint_origin,
    http_host_kind, parse_plan, slider_values,
)
from .i18n import tr
from .assistant_identity import Identity, IdentityDialog, avatar_icon
from .assistant_conversation import AdjustmentCard, Conversation, show_user_text_menu
from .tool_navigation import tool_icon
from .widgets import DropdownBox, KeyboardFocusButton, KeyboardFocusToolButton, save_cancel_buttons


def credential(address, new_value=None):
    import keyring

    if new_value is None:
        return keyring.get_password("ShowPicture Assistant", address) or ""
    if new_value:
        keyring.set_password("ShowPicture Assistant", address, new_value)
    elif keyring.get_password("ShowPicture Assistant", address):
        keyring.delete_password("ShowPicture Assistant", address)


class AssistantConfig(QDialog):
    def __init__(self, panel):
        super().__init__(panel.window())
        self.panel = panel
        identity = panel.identity
        self.setWindowTitle(identity.title)
        self.setWindowIcon(avatar_icon(identity.avatar, identity.photo))
        self.setObjectName("assistantConnection")
        self.request = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(0)
        self.address = QLineEdit(panel.address)
        self.address.setCursorPosition(0)
        self.address.setPlaceholderText("https://…/v1")
        self.model = QLineEdit(panel.model)
        self.secret = QLineEdit(panel.secret)
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_edited = False
        self.loaded_secret_address = panel.address
        self.secret.textEdited.connect(self.mark_secret_edited)
        self.reveal = KeyboardFocusButton(tr("显示"))
        self.reveal.setCheckable(True)
        self.reveal.setAutoDefault(False)
        self.reveal.setAccessibleName(tr("显示或隐藏密钥"))
        self.reveal.toggled.connect(self.toggle_secret)
        for title, field in ((tr("接口地址"), self.address), (tr("模型名称"), self.model), ("API Key", self.secret)):
            label = QLabel(title)
            label.setBuddy(field)
            layout.addWidget(label)
            layout.addSpacing(5)
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(field, 1)
            if field is self.secret:
                row.addWidget(self.reveal)
            layout.addLayout(row)
            layout.addSpacing(16)
            field.textChanged.connect(self.clear_result)

        self.lan_notice = QLabel(tr("局域网 HTTP 会以明文发送 API Key 和请求内容。"))
        self.lan_notice.setWordWrap(True)
        layout.addWidget(self.lan_notice)
        self.address.textChanged.connect(self.update_lan_notice)
        self.address.editingFinished.connect(self.sync_secret)
        self.update_lan_notice()
        checks = QHBoxLayout()
        checks.setSpacing(10)
        self.test = KeyboardFocusButton(tr("测试连接"))
        self.test.setAutoDefault(False)
        self.test.clicked.connect(self.test_connection)
        checks.addWidget(self.test)
        self.status = QLabel()
        self.status.setObjectName("connectionStatus")
        checks.addWidget(self.status, 1)
        layout.addLayout(checks)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setContentsMargins(0, 5, 0, 0)
        self.error.hide()
        layout.addWidget(self.error)
        layout.addSpacing(18)
        divider = QFrame()
        divider.setObjectName("settingsDivider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(14)
        buttons, save = save_cancel_buttons(self)
        buttons.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        buttons.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        save.setObjectName("primary")
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(buttons)
        layout.addLayout(footer)
        self.resize(440, self.sizeHint().height())

    def mark_secret_edited(self):
        self.secret_edited = True

    def update_lan_notice(self):
        try:
            scheme, host, _ = endpoint_origin(self.address.text())
        except ValueError:
            self.lan_notice.hide()
        else:
            self.lan_notice.setVisible(scheme == "http" and http_host_kind(host) == "lan")

    def sync_secret(self):
        if self.secret_edited:
            return
        try:
            address = endpoint(self.address.text())
        except ValueError:
            return
        if address == self.loaded_secret_address:
            return
        if self.panel.address and endpoint_origin(address) == endpoint_origin(self.panel.address):
            secret = self.panel.secret
        else:
            try:
                secret = credential(address)
            except Exception:
                secret = ""
        self.secret.setText(secret)
        self.loaded_secret_address = address

    def toggle_secret(self, visible):
        self.secret.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        self.reveal.setText(tr("隐藏" if visible else "显示"))

    def clear_result(self):
        request, self.request = self.request, None
        if request is not None:
            request.abort()
        self.test.setEnabled(True)
        self.status.clear()
        self.error.hide()

    def show_error(self, message):
        self.status.clear()
        self.error.setText(message)
        self.error.show()

    def values(self):
        model = self.model.text().strip()
        if not model:
            raise ValueError(tr("请填写模型名称。"))
        address = endpoint(self.address.text())
        self.sync_secret()
        return address, model, self.secret.text().strip()

    def test_connection(self):
        try:
            values = self.values()
        except ValueError as error:
            self.show_error(str(error))
            return
        self.error.hide()
        self.test.setEnabled(False)
        self.status.setText(tr("正在连接…"))

        def finished(_, error):
            if self.request is not reply:
                return
            self.request = None
            self.test.setEnabled(True)
            if error:
                self.show_error(error)
            else:
                self.status.setText("✓  " + tr("连接成功。"))

        reply = self.panel.client.request(*values, [{"role": "user", "content": "Reply OK."}], finished)
        self.request = reply

    def done(self, result):
        self.clear_result()
        super().done(result)

    def accept(self):
        try:
            address, model, secret = self.values()
            credential(address, secret)
        except ValueError as error:
            self.show_error(str(error))
            return
        except Exception:
            self.show_error(tr("无法保存 API Key 到系统凭据库。"))
            return
        target_changed = (address, model) != (self.panel.address, self.panel.model)
        self.panel.address, self.panel.model, self.panel.secret = address, model, secret
        self.panel.editor.preferences.setValue("assistant/address", address)
        self.panel.editor.preferences.setValue("assistant/model", model)
        if target_changed:
            self.panel.reset_session()
        super().accept()


def preview_image(editor, edge):
    image = editor.edited_preview
    if max(image.width(), image.height()) > edge:
        image = image.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    if editor.current_edits.texts:
        image = to_qimage(add_overlays(to_array(image), *editor.current_edits.texts))
    return image


def preview_url(editor):
    image = preview_image(editor, 768)
    image_format = "PNG" if has_transparency(image) else "JPEG"
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, image_format, 85 if image_format == "JPEG" else -1):
        raise ValueError(tr("预览图编码失败。"))
    return f"data:image/{image_format.lower()};base64," + bytes(buffer.data().toBase64()).decode("ascii")


def attachment_icon(color, ratio):
    pixmap = QPixmap(round(20 * ratio), round(20 * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    painter.drawRoundedRect(2, 3, 16, 14, 3, 3)
    painter.drawPoint(7, 7)
    painter.drawLine(4, 15, 10, 9)
    painter.drawLine(10, 9, 16, 15)
    painter.end()
    return pixmap


class SendButton(KeyboardFocusToolButton):
    def paintEvent(self, event):
        colors = self.window().colors
        focused = self.style_option().state & QStyle.StateFlag.State_HasFocus
        fill = "accent_hover" if self.underMouse() or focused else "accent"
        ink = "accent_text" if self.isEnabled() else "disabled_text"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        radius = min(self.width(), self.height()) / 2 - 1
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors[fill if self.isEnabled() else "control"]))
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.setPen(QPen(QColor(colors[ink]), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.property("stopping"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors[ink]))
            painter.drawRoundedRect(QRectF(-4, -4, 8, 8), 1.3, 1.3)
        else:
            painter.drawLine(0, 6, 0, -6)
            painter.drawLine(0, -6, -5, -1)
            painter.drawLine(0, -6, 5, -1)
        painter.end()


class AssistantInput(QPlainTextEdit):
    def contextMenuEvent(self, event):
        show_user_text_menu(self, event)


class AssistantPanel(QWidget):
    faces_checked = Signal(object, int, str)

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.identity = Identity.load(editor.preferences)
        self.client = AssistantClient(self)
        self.address = editor.preferences.value("assistant/address", "", type=str)
        self.model = editor.preferences.value("assistant/model", "", type=str)
        self.secret = ""
        self.key_loaded = False
        self.messages = []
        self.request = None
        self.face_check = None
        self.background_job = None
        self.pending_message = None
        self.pending_prompt = ""
        self.pending_context = None
        self.retrying_wrapper = None
        self.retry_target = None
        self.success_retry = None
        self.faces_checked.connect(self.face_check_finished, Qt.ConnectionType.QueuedConnection)
        self.proposal = None
        self.selection = None
        self.auto_scope = True
        self.scope_revision = 0
        self.undo_card = self.undo_before = self.undo_after = None
        self.setObjectName("assistantPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(9)
        self.header = header = QHBoxLayout()
        header.setSpacing(5)
        self.identity_button = AvatarButton()
        self.identity_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.identity_button.setMinimumWidth(57)
        self.identity_button.clicked.connect(self.edit_identity)
        header.addWidget(self.identity_button, 1)
        self.new_conversation = KeyboardFocusButton("+")
        self.new_conversation.setObjectName("assistantAction")
        self.new_conversation.setFixedWidth(28)
        self.new_conversation.clicked.connect(self.reset_session)
        header.addWidget(self.new_conversation)
        self.config = KeyboardFocusButton()
        self.config.setObjectName("assistantConfig")
        self.config.clicked.connect(self.configure)
        header.addWidget(self.config)
        layout.addLayout(header)
        self.conversation = Conversation()
        self.editing_message = None
        self.saved_input = ""
        self.conversation.edit_requested.connect(self.edit_message)
        self.conversation.retry_requested.connect(self.retry_last)
        self.conversation.example_selected.connect(self.use_example)
        layout.addWidget(self.conversation, 1)
        self.scope_row = QWidget()
        target_row = QHBoxLayout(self.scope_row)
        target_row.setContentsMargins(0, 0, 0, 0)
        self.scope_label = QLabel("调整范围")
        self.scope = DropdownBox()
        self.scope.addItems(["整张图片", "选中区域"])
        self.scope_label.setBuddy(self.scope)
        target_row.addWidget(self.scope_label)
        target_row.addWidget(self.scope, 1)
        layout.addWidget(self.scope_row)
        self.scope.currentIndexChanged.connect(self.scope_changed)
        self.scope.activated.connect(self.remember_scope)
        editor.local_tone.view_changed.connect(self.sync_selection)
        self.composer = composer = QFrame()
        composer.setObjectName("assistantComposer")
        box = QVBoxLayout(composer)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(3)
        self.input = AssistantInput()
        self.input.setObjectName("assistantInput")
        self.input.setPlaceholderText("描述你想要的效果…")
        self.input.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.document().setDocumentMargin(2)
        self.input.document().documentLayout().documentSizeChanged.connect(self.resize_input)
        self.input.installEventFilter(self)
        self.resize_input()
        box.addWidget(self.input)
        actions = QHBoxLayout()
        self.attach = KeyboardFocusButton()
        self.attach.setObjectName("assistantAttach")
        self.attach.setCheckable(True)
        self.attach.setIconSize(QSize(20, 20))
        self.attach.setToolTip("将当前效果的缩略图发送到配置的接口")
        self.attach.toggled.connect(self.refresh_thumbnail)
        self.attach.toggled.connect(self.update_send)
        actions.addWidget(self.attach)
        actions.addStretch()
        self.cancel_edit = KeyboardFocusButton("取消编辑")
        self.cancel_edit.setObjectName("assistantAction")
        self.cancel_edit.clicked.connect(self.finish_edit)
        self.cancel_edit.hide()
        actions.addWidget(self.cancel_edit)
        self.send = SendButton()
        self.send.setObjectName("assistantSend")
        self.send.setFixedSize(32, 32)
        self.send.setAccessibleName("发送")
        self.send.setToolTip("发送")
        self.send.clicked.connect(self.send_or_stop)
        self.input.textChanged.connect(self.update_send)
        actions.addWidget(self.send)
        box.addLayout(actions)
        layout.addWidget(composer)
        self.update_send()

    def resize_input(self):
        doc = self.input.document()
        lines = max(1, min(3, doc.lineCount()))
        height = ceil(lines * self.input.fontMetrics().height() + 2 * doc.documentMargin()) + 2
        if self.input.height() != height:
            self.input.setFixedHeight(height)

    def update_input_hint(self, preedit):
        # Qt draws preedit text before it becomes part of the document.
        self.input.setPlaceholderText("" if preedit else tr("描述你想要的效果…"))

    def eventFilter(self, watched, event):
        if (watched is self.input and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and event.key() == Qt.Key.Key_Escape and self.editing_message is not None and not self.busy
                and not (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
                and not self.input.textCursor().block().layout().preeditAreaText()):
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self.finish_edit()
            return True
        if (watched is self.input and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            if modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
                event.accept()
                if event.type() == QEvent.Type.ShortcutOverride:
                    return True
                if self.input.textCursor().block().layout().preeditAreaText():
                    return super().eventFilter(watched, event)
                if modifiers == Qt.KeyboardModifier.ShiftModifier:
                    self.input.insertPlainText("\n")
                elif not event.isAutoRepeat() and not self.busy:
                    self.submit()
                return True
        if watched is self.input and event.type() == QEvent.Type.InputMethod:
            self.update_input_hint(event.preeditString())
        elif watched is self.input and event.type() == QEvent.Type.FocusOut:
            self.update_input_hint("")
        if watched is self.input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.composer.setProperty("editing", event.type() == QEvent.Type.FocusIn)
            self.composer.style().unpolish(self.composer)
            self.composer.style().polish(self.composer)
            self.composer.update()
        return super().eventFilter(watched, event)

    def edit_message(self, widget, text):
        if self.busy or widget.property("historyIndex") is None:
            return
        if self.editing_message is not None and self.editing_message is not widget:
            self.clear_retry_button(only_ephemeral=True)
        if self.editing_message is None:
            self.saved_input = self.input.toPlainText()
        self.editing_message = widget
        self.cancel_edit.show()
        self.use_example(text)

    def finish_edit(self):
        if self.editing_message is not None:
            self.clear_retry_button(only_ephemeral=True)
            self.editing_message = None
            self.cancel_edit.hide()
            self.input.setPlainText(self.saved_input)
            self.saved_input = ""

    def use_example(self, prompt):
        self.input.setPlainText(prompt)
        self.input.moveCursor(QTextCursor.MoveOperation.End)
        self.input.setFocus()

    @property
    def busy(self):
        return self.pending_message is not None or self.retrying_wrapper is not None

    def update_send(self):
        busy = self.busy
        caption = tr("停止请求" if busy else "发送")
        self.send.setProperty("stopping", busy)
        self.send.setToolTip(caption)
        self.send.setAccessibleName(caption)
        self.send.setEnabled(busy or bool(self.input.toPlainText().strip()))
        self.send.update()
        self.cancel_edit.setEnabled(not busy)
        self.attach.setEnabled(not busy and self.editor.original is not None)
        self.conversation.set_editing_enabled(not busy)
        self.new_conversation.setEnabled(not busy and bool(self.conversation.feed.count()
                                                            or self.input.toPlainText() or self.attach.isChecked()))

    def send_or_stop(self):
        if self.busy:
            self.stop_request()
        else:
            self.submit()

    def check_faces(self, edits, done):
        analysis = self.editor.face_analysis
        self.face_check = done

        def detect():
            try:
                count = len(analysis.for_frame(edits, 1, 1))
            except Exception as error:
                self.faces_checked.emit(done, 0, str(error) or type(error).__name__)
            else:
                self.faces_checked.emit(done, count, "")

        self.editor.pool.start(detect)

    @Slot(object, int, str)
    def face_check_finished(self, done, count, error):
        if done is not self.face_check or self.editor.closing:
            return
        self.face_check = None
        done(count, error)

    def refresh_thumbnail(self):
        if self.attach.isChecked() and self.editor.original is not None:
            image = preview_image(self.editor, 64)
            self.attach.setIconSize(QSize(28, 20))
            self.attach.setIcon(QIcon(QPixmap.fromImage(image)))
            self.attach.setText(tr("已附图") + "  ×")
            self.attach.setToolTip(tr("移除附图"))
        else:
            self.attach.setIconSize(QSize(18, 18))
            self.attach.setIcon(self.photo_icon)
            self.attach.setText(tr("附图"))
            self.attach.setToolTip(tr("将当前效果的缩略图发送到配置的接口"))

    def edit_identity(self):
        dialog = IdentityDialog(self.identity, self.window())
        if dialog.exec():
            self.identity = dialog.identity
            self.identity.save(self.editor.preferences)
            self.refresh_identity()
            self.input.setFocus(Qt.FocusReason.OtherFocusReason)
        dialog.deleteLater()

    def refresh_identity(self):
        name = self.identity.title
        icon = avatar_icon(self.identity.avatar, self.identity.photo)
        self.identity_button.setText(name.replace("&", "&&"))
        self.identity_button.set_identity(self.identity)
        if self.conversation.waiting is not None:
            self.conversation.waiting.icon = icon
            self.conversation.waiting.setAccessibleName(tr("等待回复…"))
            self.conversation.waiting.update()
        self.identity_button.setToolTip(tr("编辑{name}的名字和头像", name=name))
        self.identity_button.setAccessibleName(self.identity_button.toolTip())
        self.conversation.mark.setPixmap(icon.pixmap(QSize(44, 44), self.devicePixelRatioF()))
        self.editor.tool_navigation.set_assistant_identity(name, icon)
        self.update_config_caption()

    def refresh(self):
        self.sync_selection()
        self.update_input_hint(self.input.textCursor().block().layout().preeditAreaText())
        colors = self.editor.colors
        ratio = self.devicePixelRatioF()
        self.photo_icon = QIcon(attachment_icon(colors["muted"], ratio))
        self.send.update()
        self.refresh_thumbnail()
        self.resize_input()
        self.refresh_identity()
        configured = bool(self.address and self.model)
        self.config.setIcon(tool_icon(9, self.editor.colors["muted"], self.devicePixelRatioF()) if configured else QIcon())
        caption = tr("助手配置" if configured else "连接模型")
        self.config.setAccessibleName(caption)
        self.config.setToolTip(caption + (" · " + self.model if configured else ""))
        title = tr("新对话")
        self.new_conversation.setAccessibleName(title)
        self.new_conversation.setToolTip(title)
        self.cancel_edit.setText(tr("取消编辑"))
        self.conversation.refresh(self.editor.original is not None)
        self.update_send()

    def update_config_caption(self):
        if self.address and self.model:
            self.config.setText("")
            return
        caption = tr("连接模型")
        margins = self.layout().contentsMargins()
        name_width = min(144, self.identity_button.sizeHint().width())
        button_width = self.config.fontMetrics().horizontalAdvance(caption) + 16
        minimum = (margins.left() + margins.right() + 2 * self.header.spacing()
                   + self.new_conversation.width() + name_width + button_width)
        self.config.setText(caption if self.width() >= minimum else tr("连接"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_config_caption()

    def expire_proposal(self):
        if self.proposal is not None:
            self.proposal.set_state("expired")
            self.proposal = None

    def invalidate_target(self):
        self.scope_revision += 1
        self.expire_proposal()

    def scope_changed(self):
        self.invalidate_target()
        self.update_scope_visibility()

    def remember_scope(self):
        self.auto_scope = False

    def update_scope_visibility(self):
        editor = self.editor
        self.scope_row.setVisible(editor.original is not None
                                  and (bool(editor.local_tone.masks) or self.scope.currentIndex() == 1))

    def sync_selection(self):
        panel = self.editor.local_tone
        mask = panel.active_mask()
        row = panel.layer_list.currentRow()
        selection = ((row, len(panel.masks), mask.kind, mask.center, mask.extent, mask.feather,
                      mask.inverted, mask.visible, self.editor.current_edits.composition_key())
                     if mask is not None else None)
        if selection != self.selection:
            self.selection = selection
            if self.scope.currentIndex() == 1:
                self.invalidate_target()
            elif mask is not None and mask.visible and self.auto_scope:
                self.auto_scope = False
                self.scope.setCurrentIndex(1)
        caption = tr("选中区域")
        if mask is not None:
            caption = tr("区域 {number} · {kind}", number=row + 1, kind=tr(MASK_NAMES[mask.kind]))
        self.scope.setItemText(1, caption)
        self.update_scope_visibility()
        if self.proposal is not None:
            edits = self.editor.current_edits
            if self.proposal.face_frame is not None and self.proposal.face_frame != edits.composition_key():
                self.expire_proposal()
            else:
                self.proposal.set_before(edits, mask if self.proposal.mask_index is not None else None)

    def reset_document_scope(self):
        self.selection = None
        self.auto_scope = True
        self.scope.setCurrentIndex(0)

    def sync_undo(self):
        if self.undo_card is None:
            return
        editor = self.editor
        applied = editor.current_edits is self.undo_after or any(edit is self.undo_after for edit in editor.history)
        undone = any(edit is self.undo_after for edit in editor.redo_history)
        available = (editor.history and editor.history[-1] is self.undo_before
                     and editor.current_edits is self.undo_after)
        redo_available = (editor.redo_history and editor.redo_history[-1] is self.undo_after
                          and editor.current_edits is self.undo_before)
        self.undo_card.button.setEnabled(bool((available or redo_available) and editor.edit_history.group_start is None))
        state = "undone" if undone else "applied" if applied else self.undo_card.state
        self.undo_card.set_state(state)

    def load_secret(self):
        if self.address and not self.key_loaded:
            try:
                self.secret = credential(self.address)
            except Exception:
                self.conversation.append_message(tr("无法读取系统凭据库，请检查助手配置。"))
            else:
                self.key_loaded = True

    def configure(self):
        self.load_secret()
        dialog = AssistantConfig(self)
        result = dialog.exec()
        dialog.deleteLater()
        if result:
            self.key_loaded = True
        self.refresh()
        return bool(result)

    def stop_request(self, *, keep_message=True):
        active, self.request = self.request, None
        if active is not None:
            active.abort()
        self.face_check = None
        if self.background_job is not None:
            self.background_job.cancel()
        self.identity_button.set_activity("idle")
        if not keep_message:
            self.retrying_wrapper = None
            self.pending_context = None
            self.conversation.end_wait()
            self.restore_pending_input()
            return
        if self.retrying_wrapper is not None:
            retrying, self.retrying_wrapper = self.retrying_wrapper, None
            if self.pending_message is not None:
                self.restore_pending_input()
            else:
                self.pending_context = None
                self.pending_prompt = ""
            if isValid(retrying):
                self.conversation.replace_reply(retrying, tr("请求已取消。"), muted=True,
                                                copyable=False, retry_state="canceled")
            self.update_send()
            return
        context, self.pending_context = self.pending_context, None
        if context is not None and context["editing"] is None:
            self.pending_message = None
            self.pending_prompt = ""
            wrapper = self.conversation.append_message(tr("请求已取消。"), completes_request=True,
                                                       muted=True, copyable=False, retryable=True)
            self.retry_target = {"wrapper": wrapper, "bubble": context["bubble"], "prompt": context["prompt"],
                                 "attach": context["attach"], "editing": None, "index": context["index"],
                                 "remove_on_submit": False}
            self.update_send()
            return
        self.conversation.end_wait()
        self.restore_pending_input()

    def restore_pending_input(self):
        bubble, self.pending_message = self.pending_message, None
        self.pending_context = None
        if bubble is not None:
            self.conversation.remove_message(bubble)
            if not self.input.toPlainText():
                self.input.setPlainText(self.pending_prompt)
        self.pending_prompt = ""
        self.update_send()

    def clear_retry_button(self, *, remove_wrapper=False, only_ephemeral=False):
        success, self.success_retry = self.success_retry, None
        if success is not None and isValid(success):
            self.conversation.hide_retry(success)
        if self.retry_target is None:
            return
        if only_ephemeral and not self.retry_target.get("remove_on_submit"):
            return
        target, self.retry_target = self.retry_target, None
        wrapper = target["wrapper"]
        if not isValid(wrapper):
            return
        if remove_wrapper or target.get("remove_on_submit"):
            self.conversation.remove_message(wrapper)
        else:
            self.conversation.hide_retry(wrapper)

    def reset_session(self):
        self.stop_request(keep_message=False)
        self.clear_retry_button(remove_wrapper=True)
        self.messages.clear()
        self.finish_edit()
        self.conversation.clear()
        self.input.clear()
        self.proposal = self.undo_card = self.undo_before = self.undo_after = None
        self.attach.setChecked(False)
        self.update_send()

    def retry_last(self, wrapper):
        if self.busy or self.retry_target is None or self.retry_target["wrapper"] is not wrapper:
            return
        target = self.retry_target
        editing = target["editing"]
        if editing is not None:
            prompt = self.input.toPlainText().strip() or target["prompt"]
            attach = self.editor.original is not None and (self.attach.isChecked() or target["attach"])
        else:
            prompt = target["prompt"]
            attach = self.editor.original is not None and target["attach"]
        self._send_request(prompt, attach, editing=editing, index=target["index"], retrying=target)

    def submit(self):
        prompt = self.input.toPlainText().strip()
        if not prompt or self.busy:
            return
        editing = self.editing_message
        index = len(self.messages) if editing is None else editing.property("historyIndex")
        attach = self.editor.original is not None and self.attach.isChecked()
        self._send_request(prompt, attach, editing=editing, index=index)

    def _send_request(self, prompt, attach, *, editing, index, retrying=None):
        if not self.address or not self.model:
            if not self.configure():
                return
            if retrying is None:
                self.input.setPlainText(prompt)
        self.load_secret()
        editor = self.editor
        loaded = editor.original is not None
        attach = loaded and attach

        def abort_before_send(reason):
            if retrying is not None:
                self.conversation.replace_reply(retrying["wrapper"], reason, muted=False,
                                                copyable=True, retry_state="failed")
            else:
                self.conversation.append_message(reason)

        if attach and (editor.preview_pending or editor.preview_error):
            abort_before_send(tr("当前预览尚未就绪，请稍后发送或取消附图。"))
            return
        local = loaded and self.scope.currentIndex() == 1
        fields = LOCAL_FIELDS if local else FIELDS
        mask_index = editor.local_tone.layer_list.currentRow() if local else None
        mask = editor.local_tone.active_mask() if local else None
        if local and (mask is None or not mask.visible):
            abort_before_send(tr("请在「局部调色」中选中并显示一个蒙版，再发送。"))
            return
        edits = editor.settings() if loaded else None
        base = slider_values(fields, edits, mask) if loaded else {}
        state = {"document": loaded, "target": "selected_mask" if local else "whole_image",
                 "sliders": base, "attached": attach}
        if loaded and not local:
            ready = bool(edits.cutout.matte_png) or editor.source_has_alpha
            state["background"] = ("#%02X%02X%02X" % edits.cutout.color if edits.cutout.color is not None
                                   else "transparent" if ready else "original")
        if local:
            state["mask"] = {"number": mask_index + 1, "kind": mask.kind, "center": mask.center,
                             "extent": mask.extent, "feather": mask.feather, "inverted": mask.inverted}
        context = json.dumps(state)
        revision = self.scope_revision
        content = [{"type": "text", "text": prompt}]
        if attach:
            try:
                content.append({"type": "image_url", "image_url": {"url": preview_url(editor)}})
            except ValueError as error:
                abort_before_send(str(error))
                return
        messages = [{"role": "system", "content": INSTRUCTIONS + "\nCurrent editor state: " + context},
                    *self.messages[max(0, index - 16):index], {"role": "user", "content": content if attach else prompt}]
        if retrying is None:
            self.clear_retry_button()
            bubble = self.conversation.append_message(prompt, user=True)
            bubble.setProperty("historyIndex", index)
            self.pending_message, self.pending_prompt = bubble, prompt
            self.pending_context = {"bubble": bubble, "prompt": prompt, "attach": attach,
                                    "editing": editing, "index": index}
            self.input.clear()
        else:
            retry_wrapper = retrying["wrapper"]
            self.retrying_wrapper = retry_wrapper
            retry_wrapper.retry_error.hide()
            retry_wrapper.retry_button.set_loading()
            if editing is not None:
                bubble = self.conversation.append_message(prompt, user=True, before=retry_wrapper)
                bubble.setProperty("historyIndex", index)
                self.pending_message, self.pending_prompt = bubble, prompt
                self.pending_context = {"bubble": bubble, "prompt": prompt, "attach": attach,
                                        "editing": editing, "index": index}
                self.input.clear()
            else:
                bubble = retrying["bubble"]
                self.pending_context = {"bubble": bubble, "prompt": prompt, "attach": attach,
                                        "editing": None, "index": index}

        def fail(message):
            self.identity_button.set_activity("idle")
            if self.retrying_wrapper is not None:
                wrapper, self.retrying_wrapper = self.retrying_wrapper, None
                if editing is not None and self.pending_message is not None:
                    self.restore_pending_input()
                else:
                    self.pending_context = None
                    self.pending_prompt = ""
                self.conversation.replace_reply(wrapper, message, muted=False, copyable=True, retry_state="failed")
                self.update_send()
                return
            self.pending_context = None
            if editing is None:
                self.pending_message = None
                self.pending_prompt = ""
                wrapper = self.conversation.append_message(message, completes_request=True,
                                                           copyable=True, retryable=True)
                self.retry_target = {"wrapper": wrapper, "bubble": bubble, "prompt": prompt, "attach": attach,
                                     "editing": None, "index": index, "remove_on_submit": False}
                self.update_send()
                return
            self.restore_pending_input()
            wrapper = self.conversation.append_message(message, completes_request=True,
                                                       copyable=True, retryable=True)
            self.retry_target = {"wrapper": wrapper, "bubble": None, "prompt": prompt, "attach": attach,
                                 "editing": editing, "index": index, "remove_on_submit": True}
            self.update_send()

        def present(action, message, changes):
            self.expire_proposal()
            if editing is not None:
                del self.messages[index:]
                self.conversation.remove_from(editing, keep=bubble)
                if self.undo_card is not None and self.conversation.feed.indexOf(self.undo_card) < 0:
                    self.undo_card = self.undo_before = self.undo_after = None
                self.editing_message = None
                self.cancel_edit.hide()
                if not self.input.toPlainText():
                    self.input.setPlainText(self.saved_input)
                self.saved_input = ""
            bubble.setProperty("historyIndex", index)
            self.pending_message = self.pending_context = None
            self.pending_prompt = ""
            if attach:
                self.attach.setChecked(False)
            self.identity_button.set_activity("reply")
            if self.retrying_wrapper is not None:
                wrapper, self.retrying_wrapper = self.retrying_wrapper, None
                self.retry_target = None
                self.success_retry = wrapper
                self.conversation.replace_reply(wrapper, message, muted=False, copyable=True, retry_state="success")
            else:
                self.conversation.append_message(message, completes_request=True)
            plan = json.dumps({"action": action, "message": message, "changes": changes}, ensure_ascii=False)
            self.messages.extend(({"role": "user", "content": prompt}, {"role": "assistant", "content": plan}))
            self.update_send()
            if action in ("suggest", "apply"):
                latest = editor.settings()
                current = editor.local_tone.active_mask() if local else None
                face_frame = edits.composition_key() if "beauty" in changes else None
                card = AdjustmentCard(changes, latest, mask=current, mask_index=mask_index, face_frame=face_frame)
                self.conversation.append_card(card)
                card.requested.connect(lambda: self.card_action(card))
                self.proposal = card
                current_values = slider_values(changes, latest, current)
                if (action == "apply" and editor.edit_history.group_start is None
                        and all(value == base[key] for key, value in current_values.items())):
                    self.card_action(card)

        def finished(content, error):
            if self.request is not reply or editor.closing:
                return
            self.request = None
            try:
                if error:
                    raise ValueError()
                action, message, changes = parse_plan(content, fields)
                if changes and not loaded:
                    raise ValueError()
            except ValueError:
                fail(error or tr("回复中的编辑方案无效，请重新发送。"))
                return
            if changes and revision != self.scope_revision:
                fail(tr("调整范围已更改，请确认范围后重新发送。"))
                return
            if action == "background":
                def completed(job, error):
                    if error:
                        fail(error)
                        return
                    result = (tr("已恢复原背景。") if job.restore_original else
                              tr("背景已设为{color}。", color=tr(job.caption)))
                    present(action, f"{message}\n\n{result}", changes)
                    if job.target != job.before:
                        if self.undo_card is not None:
                            self.undo_card.button.setEnabled(False)
                            self.undo_card.refresh()
                        card = AdjustmentCard({}, job.target, background=job.caption)
                        self.conversation.append_card(card)
                        card.requested.connect(lambda: self.card_action(card))
                        self.undo_card = card
                        self.undo_before, self.undo_after = editor.history[-1], editor.current_edits
                        self.sync_undo()

                self.background_job = BackgroundEdit(self, changes["color"], edits, revision, completed)
                self.background_job.start()
                return
            if changes.get("beauty", 0) <= 0:
                present(action, message, changes)
                return

            def after_detection(count, detection_error):
                if revision != self.scope_revision or edits.composition_key() != editor.current_edits.composition_key():
                    fail(tr("调整范围已更改，请确认范围后重新发送。"))
                elif detection_error:
                    fail(tr("人脸检测失败：{reason}", reason=detection_error))
                elif count == 0:
                    remaining = {key: value for key, value in changes.items() if key != "beauty"}
                    if remaining:
                        present(action, f"{message}\n\n{tr('未检测到人脸，已跳过人脸磨皮。')}", remaining)
                    else:
                        present("chat", tr("未检测到人脸"), {})
                else:
                    present(action, message, changes)

            self.check_faces(edits, after_detection)

        reply = self.client.request(self.address, self.model, self.secret, messages, finished)
        self.request = reply
        self.identity_button.set_activity("thinking")
        if retrying is None:
            self.conversation.begin_wait(self.identity_button.icon())
        self.update_send()

    def card_action(self, card):
        editor = self.editor
        if card is self.undo_card:
            self.sync_undo()
            if card.button.isEnabled():
                if card.state == "undone":
                    editor.redo()
                else:
                    editor.undo()
            return
        if card is not self.proposal:
            return
        editor.end_history_group()
        edits = editor.settings()
        current = None
        if card.mask_index is None:
            tone = {key: value for key, value in card.changes.items() if key not in NONNEGATIVE_FIELDS}
            detail = {key: value for key, value in card.changes.items() if key in NONNEGATIVE_FIELDS}
            target = replace(edits, tone=replace(edits.tone, **tone), **detail)
        else:
            index = card.mask_index
            masks = list(edits.local_masks)
            current = masks[index]
            masks[index] = replace(current, **card.changes)
            target = replace(edits, local_masks=tuple(masks))
        card.set_before(edits, current)
        if self.undo_card:
            self.undo_card.button.setEnabled(False)
            self.undo_card.refresh()
        self.proposal = self.undo_card = self.undo_before = self.undo_after = None
        if target != edits:
            editor.apply_settings(target)
            self.undo_card = card
            self.undo_before = editor.history[-1]
            self.undo_after = editor.current_edits
            self.sync_undo()
        else:
            card.button.setEnabled(False)
            card.set_state("applied")
