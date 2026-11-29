from PySide6.QtCore import QEvent, QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QWidgetItem

from .dropdown_motion import DropdownMotion, NativeDropdownMotion, without_native_effect
from .liquid_glass import GlassPane, MENU_GLASS, glass_enabled
from .theme_transition import motion_enabled
from .widgets import DropdownButton


class GlassMenu(QMenu):
    def __init__(self, owner, title=""):
        super().__init__(title, owner)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.glass = GlassPane(self, owner.window, MENU_GLASS)
        self.aboutToShow.connect(self.sync_glass_style)

    def sync_glass_style(self):
        enabled = glass_enabled(self)
        if self.property("liquidGlass") == enabled:
            return
        self.setProperty("liquidGlass", enabled)
        self.style().unpolish(self)
        self.style().polish(self)

    def paintEvent(self, event):
        if self.property("liquidGlass"):
            painter = QPainter(self)
            self.glass.paint(painter)
            painter.end()
        super().paintEvent(event)


class AnimatedDropdownMenu(GlassMenu):
    preparing = Signal()

    def __init__(self, trigger):
        super().__init__(trigger)
        self.setObjectName("animatedDropdownMenu")
        self.trigger = trigger
        self.closing = False
        self.pending_action = None
        self.pressed_action = None
        self.motion = DropdownMotion(self)
        self.motion.frame_changed.connect(self.render_motion)
        self.motion.finished.connect(self.finish_motion)

    def toggle(self):
        if self.isVisible() and not self.closing:
            self.dismiss()
        else:
            self.open()

    def open(self):
        if self.isVisible():
            if self.closing and self.pending_action is None:
                self.closing = False
                self.play()
            return
        if not self.trigger.isVisible() or not self.trigger.isEnabled():
            return

        self.preparing.emit()
        self.setMaximumSize(self.trigger.screen().availableGeometry().size())
        self.motion.opacity = self.motion.slide = 0.0
        animate = motion_enabled(self)
        self.setWindowOpacity(0.0 if animate else 1.0)

        with without_native_effect(Qt.UIEffect.UI_AnimateMenu):
            self.popup(self.popup_position())

        self.anchor = self.pos()
        QApplication.instance().installEventFilter(self)
        self.trigger.setDown(False)
        self.play(animate)

    def popup_position(self):
        trigger = self.trigger
        rect = QWidgetItem(trigger).geometry().translated(-trigger.pos())
        origin = trigger.mapToGlobal(rect.topLeft())
        screen = trigger.screen().availableGeometry()
        size = self.sizeHint().boundedTo(self.maximumSize())
        if origin.y() + rect.height() + size.height() <= screen.bottom() + 1:
            origin += QPoint(0, rect.height())
        elif origin.y() - size.height() >= screen.top():
            origin -= QPoint(0, size.height())
        if trigger.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            origin += QPoint(rect.width() - size.width(), 0)
        return self.keep_on_screen(origin, size)

    def keep_on_screen(self, point, size):
        screen = self.trigger.screen().availableGeometry()
        x = max(screen.left(), min(point.x(), screen.right() + 1 - size.width()))
        y = max(screen.top(), min(point.y(), screen.bottom() + 1 - size.height()))
        return QPoint(x, y)

    def play(self, animate=None):
        if animate is None:
            animate = motion_enabled(self)
        self.motion.play(closing=self.closing, animate=animate)

    def render_motion(self):
        self.setWindowOpacity(self.motion.opacity)
        self.move(self.keep_on_screen(self.motion.position(self.anchor), self.size()))
        self.trigger.set_menu_expansion(self.motion.slide)

    def dismiss(self, action=None):
        if not self.isVisible() or self.closing:
            return
        self.closing = True
        self.pending_action = action
        self.pressed_action = None
        self.play()

    def finish_motion(self):
        if self.closing:
            self.hide()

    def hideEvent(self, event):
        self.motion.animation.stop()
        QApplication.instance().removeEventFilter(self)
        action, self.pending_action = self.pending_action, None
        self.closing = False
        self.pressed_action = None
        self.trigger.setDown(False)
        self.trigger.set_menu_expansion(0.0)
        super().hideEvent(event)
        self.trigger.refresh_dropdown_hover()
        if action is not None:
            # Deliver the action after Qt has finished releasing the popup's input grab.
            QTimer.singleShot(0, action, action.trigger)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.trigger and (kind == QEvent.Type.Hide or
                                        kind == QEvent.Type.EnabledChange and not self.trigger.isEnabled()):
            self.hide()
        elif watched is self.trigger.window() and kind in (QEvent.Type.Move, QEvent.Type.Resize):
            self.hide()
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            point = event.globalPosition().toPoint()
            if not self.rect().contains(self.mapFromGlobal(point)):
                if (event.button() == Qt.MouseButton.LeftButton
                        and self.trigger.rect().contains(self.trigger.mapFromGlobal(point))):
                    self.toggle()
                    return True
                self.dismiss()
        return super().eventFilter(watched, event)

    def event(self, event):
        if getattr(self, "closing", False) and event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseMove, QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.ContextMenu,
        ):
            return True
        return super().event(event)

    def mousePressEvent(self, event):
        self.pressed_action = self.actionAt(event.position().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event):
        action, self.pressed_action = self.pressed_action, None
        if (event.button() == Qt.MouseButton.LeftButton and action is not None
                and action is self.actionAt(event.position().toPoint())
                and action.isEnabled() and not action.isSeparator()):
            self.dismiss(action)
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        action = self.activeAction()
        activates = key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) or (
            key == Qt.Key.Key_Space and self.style().styleHint(QStyle.StyleHint.SH_Menu_SpaceActivatesItem, None, self)
        )
        if key == Qt.Key.Key_Escape:
            self.dismiss()
        elif activates and action is not None and action.isEnabled() and not action.isSeparator():
            self.dismiss(action)
        else:
            super().keyPressEvent(event)
            return
        event.accept()


class AnimatedDropdownButton(DropdownButton):
    def __init__(self, text):
        super().__init__(text)
        self.popup_menu = AnimatedDropdownMenu(self)
        self.pressed.connect(self.popup_menu.toggle)

    def menu(self):
        return self.popup_menu

    def showMenu(self):
        self.popup_menu.open()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.showMenu()
            event.accept()
            return
        super().keyPressEvent(event)


class AnimatedMenuBarMenu(GlassMenu):
    def __init__(self, title, menu_bar):
        super().__init__(menu_bar, title)
        self.popup_motion = NativeDropdownMotion(menu_bar, self)
        self.native_effect_suspended = False
        self.aboutToShow.connect(self.prepare_open)

    def prepare_open(self):
        self.popup_motion.prepare()
        effect = Qt.UIEffect.UI_AnimateMenu
        if QApplication.isEffectEnabled(effect):
            self.native_effect_suspended = True
            QApplication.setEffectEnabled(effect, False)
            QTimer.singleShot(0, self, self.restore_native_effect)

    def restore_native_effect(self):
        if self.native_effect_suspended:
            self.native_effect_suspended = False
            QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateMenu, True)

    def showEvent(self, event):
        super().showEvent(event)
        self.restore_native_effect()
        self.popup_motion.start_open()

    def setVisible(self, visible):
        if not visible:
            self.popup_motion.prepare_close()
        super().setVisible(visible)
