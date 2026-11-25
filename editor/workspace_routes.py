from PySide6.QtCore import QAbstractAnimation, QEasingCurve, Qt, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

from .theme_transition import motion_enabled


class WorkspaceRoutes(QStackedWidget):
    """Keep the tools page behind the theme route while its opacity changes."""

    def __init__(self):
        super().__init__()
        self.focus_policies = {}
        self.animation = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=200)
        self.animation.setEasingCurve(QEasingCurve.Type.Linear)
        self.animation.finished.connect(self.finish_transition)

    def set_theme_route(self, tools, theme):
        self.tools = tools
        self.theme = theme
        theme.setParent(self)
        theme.hide()
        theme.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.opacity = QGraphicsOpacityEffect(theme)
        self.opacity.setEnabled(False)
        theme.setGraphicsEffect(self.opacity)
        self.animation.valueChanged.connect(self.opacity.setOpacity)

    def navigate(self, page):
        current = self.currentWidget()
        animate = self.isVisible() and motion_enabled(self)
        direction = QAbstractAnimation.Direction.Forward if page is self.theme else QAbstractAnimation.Direction.Backward
        if self.animation.state() != QAbstractAnimation.State.Stopped:
            if animate and page in (self.tools, self.theme):
                self.animation.setDirection(direction)
            else:
                self.settle(page)
            return
        if page is current:
            return
        if not animate or {current, page} != {self.tools, self.theme}:
            self.settle(page)
            return

        if page is self.theme:
            self.mount_theme()
            self.theme.setGeometry(self.contentsRect())
            # Render the complete incoming layout before the first visible frame.
            self.theme.grab()
            self.opacity.setOpacity(0)
            self.opacity.setEnabled(True)
            self.setCurrentWidget(self.theme)
        else:
            self.opacity.setOpacity(1)
            self.opacity.setEnabled(True)
        self.show_underlay()
        self.animation.setDirection(direction)
        self.animation.start()

    def mount_theme(self):
        if self.indexOf(self.theme) == -1:
            self.addWidget(self.theme)

    def show_underlay(self):
        self.tools.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # The covered page stays painted but is absent from keyboard traversal.
        self.focus_policies = {
            widget: widget.focusPolicy() for widget in self.tools.findChildren(QWidget)
            if widget.focusPolicy() != Qt.FocusPolicy.NoFocus
        }
        for widget in self.focus_policies:
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tools.setGeometry(self.contentsRect())
        self.tools.show()
        self.tools.stackUnder(self.theme)

    def finish_transition(self):
        entering = self.animation.direction() == QAbstractAnimation.Direction.Forward
        self.settle(self.theme if entering else self.tools)

    def settle(self, page):
        self.animation.stop()
        if page is self.theme:
            self.mount_theme()
        if page is not self.tools:
            self.tools.hide()
        self.tools.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        for widget, policy in self.focus_policies.items():
            widget.setFocusPolicy(policy)
        self.focus_policies.clear()
        self.setCurrentWidget(page)
        self.opacity.setEnabled(False)
        if page is not self.theme and self.indexOf(self.theme) != -1:
            self.removeWidget(self.theme)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.animation.state() != QAbstractAnimation.State.Stopped:
            self.tools.setGeometry(self.contentsRect())
