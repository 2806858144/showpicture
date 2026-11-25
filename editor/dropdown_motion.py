from contextlib import contextmanager

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QSignalBlocker, Qt, QVariantAnimation, Signal
from PySide6.QtWidgets import QApplication, QLabel

from .theme_transition import ease_out_curve, motion_enabled


OPEN_OPACITY_MS = 120
OPEN_SLIDE_MS = 180
CLOSE_MS = 120
SLIDE_PX = 6


@contextmanager
def without_native_effect(effect):
    enabled = QApplication.isEffectEnabled(effect)
    if enabled:
        QApplication.setEffectEnabled(effect, False)
    try:
        yield
    finally:
        if enabled:
            QApplication.setEffectEnabled(effect, True)


class DropdownMotion(QObject):
    frame_changed = Signal()
    finished = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.opacity = self.slide = 0.0
        self.closing = False
        self.opacity_curve = ease_out_curve()
        self.open_curve = QEasingCurve(QEasingCurve.Type.OutCubic)
        self.close_curve = QEasingCurve(QEasingCurve.Type.InCubic)
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self.animation.valueChanged.connect(self.render)
        self.animation.finished.connect(self.finished)

    def play(self, *, closing, animate):
        self.animation.stop()
        self.closing = closing
        self.start_opacity, self.start_slide = self.opacity, self.slide
        with QSignalBlocker(self.animation):
            self.animation.setDuration(CLOSE_MS if closing else OPEN_SLIDE_MS)
            self.animation.setCurrentTime(0)
        self.render(0.0 if animate else 1.0)
        if animate:
            self.animation.start()
        else:
            self.finished.emit()

    def render(self, time):
        if self.closing:
            remaining = 1 - self.close_curve.valueForProgress(time)
            self.opacity = self.start_opacity * remaining
            self.slide = self.start_slide * remaining
        else:
            opacity_time = min(1.0, time * OPEN_SLIDE_MS / OPEN_OPACITY_MS)
            alpha = self.opacity_curve.valueForProgress(opacity_time)
            movement = self.open_curve.valueForProgress(time)
            self.opacity = self.start_opacity + (1 - self.start_opacity) * alpha
            self.slide = self.start_slide + (1 - self.start_slide) * movement
        self.frame_changed.emit()

    def position(self, anchor):
        return anchor - QPoint(0, round(SLIDE_PX * (1 - self.slide)))


class NativeDropdownMotion(QObject):
    def __init__(self, owner, popup, update_arrow=None):
        super().__init__(popup)
        self.owner = owner
        self.popup = popup
        self.update_arrow = update_arrow
        self.motion = DropdownMotion(self)
        self.motion.frame_changed.connect(self.render)
        self.motion.finished.connect(self.finish)
        self.exit_frame = None
        self.close_prepared = False
        self.animate = False
        self.opened = False
        self.owner.installEventFilter(self)
        self.owner.window().installEventFilter(self)
        self.popup.installEventFilter(self)
        QApplication.instance().applicationStateChanged.connect(self.application_state_changed)

    def prepare(self):
        self.animate = motion_enabled(self.owner)
        self.motion.animation.stop()
        if not self.close_prepared:
            self.motion.opacity = self.motion.slide = 0.0
        self.popup.setWindowOpacity(self.motion.opacity if self.animate else 1.0)

    def start_open(self):
        self.anchor = self.popup.pos()
        self.opened = True
        self.motion.play(closing=False, animate=self.animate)
        self.clear_exit_frame(keep_window=self.animate)
        if self.animate:
            self.warm_exit_frame()

    def warm_exit_frame(self):
        if self.exit_frame is None:
            flags = (Qt.WindowType.ToolTip | Qt.WindowType.WindowTransparentForInput
                     | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
            self.exit_frame = QLabel(self.owner.window(), flags)
            self.exit_frame.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.exit_frame.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.exit_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.popup.destroyed.connect(self.exit_frame.deleteLater)
        self.exit_frame.setGeometry(self.popup.geometry())
        self.exit_frame.setWindowOpacity(0.0)
        self.exit_frame.show()
        # Keep the transparent exit window behind the interactive popup.
        self.popup.raise_()

    def prepare_close(self):
        if not self.opened or not self.popup.isVisible():
            return
        # A keyboard dismissal must not arm Qt's outside-click replay.
        if QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self.popup.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        if (not self.motion.opacity or self.close_prepared or self.exit_frame is None or not self.owner.isVisible()
                or QApplication.applicationState() != Qt.ApplicationState.ApplicationActive
                or not motion_enabled(self.owner)):
            return
        window = self.exit_frame.windowHandle()
        if window is None or not window.isExposed():
            return

        # Qt unmaps the popup before sending Hide. Use the already exposed
        # transition window, so its first visible frame is ready before that.
        self.close_prepared = True
        self.motion.animation.stop()
        self.exit_frame.setPixmap(self.popup.grab())
        self.exit_frame.setGeometry(self.popup.geometry())
        self.exit_frame.setWindowOpacity(self.motion.opacity)
        QApplication.instance().installEventFilter(self)
        self.exit_frame.repaint()
        QApplication.sendPostedEvents(self.exit_frame, QEvent.Type.UpdateRequest)
        self.exit_frame.raise_()

    def start_close(self):
        self.opened = False
        # An external hide, such as a disappearing owner, has no prepared frame.
        self.motion.play(closing=True, animate=self.close_prepared)

    def render(self):
        surface = self.exit_frame if self.motion.closing else self.popup
        if surface is not None:
            surface.move(self.motion.position(self.anchor))
            surface.setWindowOpacity(self.motion.opacity)
        if self.update_arrow is not None:
            self.update_arrow(self.motion.slide)

    def finish(self):
        if self.motion.closing:
            self.clear_exit_frame()

    def clear_exit_frame(self, *, keep_window=False):
        self.close_prepared = False
        if self.exit_frame is not None:
            QApplication.instance().removeEventFilter(self)
            if keep_window:
                self.exit_frame.setWindowOpacity(0.0)
            else:
                self.exit_frame.hide()
            self.exit_frame.clear()

    def application_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.cancel_exit()

    def cancel_exit(self):
        if self.close_prepared:
            self.motion.play(closing=True, animate=False)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.popup and self.opened:
            if kind == QEvent.Type.Close:
                self.prepare_close()
            elif kind == QEvent.Type.Hide:
                self.start_close()
        elif kind == QEvent.Type.Show and watched is not self.popup and watched.isWidgetType():
            if (self.close_prepared
                    and watched.windowType() == Qt.WindowType.Popup
                    and self.exit_frame.geometry().intersects(watched.geometry().adjusted(0, -SLIDE_PX, 0, 0))):
                self.cancel_exit()
        elif (kind in (QEvent.Type.Hide, QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.WindowBlocked)
              and watched in (self.owner, self.owner.window())):
            self.cancel_exit()
        return super().eventFilter(watched, event)
