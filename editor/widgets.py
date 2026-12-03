from functools import lru_cache

from PySide6.QtCore import Property, QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialogButtonBox,
    QDoubleSpinBox, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QPushButton, QScrollArea, QScrollBar, QSizePolicy, QSlider, QSpinBox,
    QStyle, QStyledItemDelegate, QStyleOptionButton, QStyleOptionComboBox, QStyleOptionSlider,
    QStyleOptionSpinBox, QStyleOptionToolButton, QStyleOptionViewItem, QStylePainter, QTabBar, QToolButton,
    QVBoxLayout, QWidget,
)

from .dropdown_motion import NativeDropdownMotion, without_native_effect
from .i18n import describe, tr
from .liquid_glass import GlassPane, MENU_GLASS, glass_enabled
from .shortcut_bindings import shortcut_matches
from .theme import DARK


@lru_cache(maxsize=4)
def checkerboard_brush(light: str, dark: str) -> QBrush:
    tile = QImage(16, 16, QImage.Format.Format_RGB32)
    tile.fill(QColor(light))
    painter = QPainter(tile)
    painter.fillRect(8, 0, 8, 8, QColor(dark))
    painter.fillRect(0, 8, 8, 8, QColor(dark))
    painter.end()
    return QBrush(tile)


def panel_heading(title: str) -> QLabel:
    label = QLabel(title)
    label.setObjectName("panelHeading")
    return label


def paint_check_mark(painter, bounds, ink):
    center = QRectF(bounds).center()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline(QPolygonF([
        center + QPointF(-3.4, 0), center + QPointF(-1.1, 2.4), center + QPointF(3.6, -2.6),
    ]))


class KeyboardFocusButton(QPushButton):
    """Keep keyboard focus feedback without painting mouse focus as a selection."""

    def initStyleOption(self, option):
        super().initStyleOption(option)
        if not option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            option.state &= ~QStyle.StateFlag.State_HasFocus


class DisclosureButton(KeyboardFocusButton):
    """Toggle a section without painting its expanded state as a selection."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setCheckable(True)
        self.setAutoDefault(False)

    def initStyleOption(self, option):
        super().initStyleOption(option)
        option.state &= ~QStyle.StateFlag.State_On


class KeyboardFocusToolButton(QToolButton):
    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def style_option(self):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        if not option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            option.state &= ~QStyle.StateFlag.State_HasFocus
        return option

    def paintEvent(self, event):
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, self.style_option())
        painter.end()


def save_cancel_buttons(dialog):
    buttons = QDialogButtonBox(dialog)
    save = KeyboardFocusButton(tr("保存"))
    cancel = KeyboardFocusButton(tr("取消"))
    cancel.setAutoDefault(False)
    buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
    save.setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons, save


class CheckBox(QCheckBox):
    def __init__(self, text):
        super().__init__(text)
        self._check_ink = QColor(DARK["accent_text"])

    def initStyleOption(self, option):
        super().initStyleOption(option)
        if not option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            option.state &= ~QStyle.StateFlag.State_HasFocus

    @Property(QColor)
    def checkInk(self):
        return self._check_ink

    @checkInk.setter
    def checkInk(self, color):
        self._check_ink = color

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.checkState() == Qt.CheckState.Checked:
            option = QStyleOptionButton()
            self.initStyleOption(option)
            indicator = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            painter = QPainter(self)
            paint_check_mark(painter, indicator, self._check_ink)


class CheckableItemDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.check_ink = QColor(DARK["accent_text"])

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        if item.checkState == Qt.CheckState.Checked:
            view = self.parent()
            indicator = view.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, item, view)
            painter.save()
            paint_check_mark(painter, indicator, self.check_ink)
            painter.restore()


class PanelTabBar(QTabBar):
    def __init__(self):
        super().__init__()
        self.setObjectName("panelTabs")
        self.setExpanding(True)
        self.setUsesScrollButtons(False)

    def tabSizeHint(self, index):
        hint_for_tab = super().tabSizeHint
        hint = hint_for_tab(index)
        hint.setWidth(max((hint_for_tab(row).width() for row in range(self.count())), default=hint.width()))
        return hint


def draw_chevron(painter: QPainter, center: QPointF, color: QColor, *, upward: bool = False) -> None:
    offset = -2 if upward else 2
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline(QPolygonF([
        center + QPointF(-4, -offset), center + QPointF(0, offset), center + QPointF(4, -offset),
    ]))


def draw_color_picker(painter: QPainter, center: QPointF, color: QColor) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(center)
    painter.rotate(45)
    painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawRoundedRect(QRectF(-2.5, -8, 5, 6.5), 1.5, 1.5)
    painter.drawLine(QPointF(-3.5, -1.5), QPointF(3.5, -1.5))
    painter.drawPolyline(QPolygonF([QPointF(-2, -1.5), QPointF(-2, 4), QPointF(0, 7), QPointF(2, 4), QPointF(2, -1.5)]))
    painter.restore()


def draw_dropdown_chevron(painter, option, *, rotation=0.0) -> None:
    rect = QRectF(option.rect)
    center = QPointF(rect.right() - 14, rect.center().y())
    painter.save()
    painter.translate(center)
    painter.rotate(rotation)
    draw_chevron(painter, QPointF(), option.palette.color(QPalette.ColorRole.ButtonText))
    painter.restore()


def paint_combo_box(painter, option):
    option.subControls &= ~QStyle.SubControl.SC_ComboBoxArrow
    painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
    painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class ComboPopupGlass(QWidget):
    def __init__(self, owner, popup):
        super().__init__(popup)
        self.setObjectName("comboPopupGlass")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.popup = popup
        self.viewport = owner.view().viewport()
        self.glass = GlassPane(self, owner.window, MENU_GLASS)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        popup.installEventFilter(self)
        self.lower()
        self.hide()

    def prepare(self, enabled):
        if self.popup.property("glassCombo") != enabled:
            self.popup.setProperty("glassCombo", enabled)
            self.popup.style().unpolish(self.popup)
            self.popup.style().polish(self.popup)
            view = self.viewport.parentWidget()
            view.style().unpolish(view)
            view.style().polish(view)
            self.viewport.setAutoFillBackground(not enabled)
        self.setGeometry(self.popup.rect())
        self.setVisible(enabled)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(self.popup.rect())
        elif event.type() == QEvent.Type.Move:
            self.glass.invalidate()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        self.glass.paint(painter)


class DropdownMouseFeedback:
    """Keep the trigger neutral after a click until the pointer leaves it."""

    _suppress_hover = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_hover = True
            self.update()
        super().mousePressEvent(event)

    def leaveEvent(self, event):
        if QApplication.activePopupWidget() is None:
            self.refresh_dropdown_hover()
        super().leaveEvent(event)

    def refresh_dropdown_hover(self):
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._suppress_hover = False
        self.update()

    def initStyleOption(self, option):
        super().initStyleOption(option)
        state = QStyle.StateFlag
        if not option.state & state.State_KeyboardFocusChange:
            option.state &= ~state.State_HasFocus
        if self._suppress_hover:
            option.state &= ~(state.State_MouseOver | state.State_Sunken)


class GlassDropdownBox(DropdownMouseFeedback, QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.popup_glass = None

    def showPopup(self):
        if self.count():
            if self.popup_glass is None:
                self.popup_glass = ComboPopupGlass(self, self.view().window())
            self.popup_glass.prepare(glass_enabled(self))
        super().showPopup()

    def hidePopup(self):
        super().hidePopup()
        self.refresh_dropdown_hover()


class NativeDropdownBox(GlassDropdownBox):
    def paintEvent(self, event) -> None:
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        paint_combo_box(painter, option)
        rect = QRectF(option.rect)
        color = option.palette.color(QPalette.ColorRole.ButtonText)
        painter.translate(rect.right() - 14, rect.center().y())
        painter.scale(0.7, 0.7)
        draw_chevron(painter, QPointF(0, -3.5), color, upward=True)
        draw_chevron(painter, QPointF(0, 3.5), color)


class DropdownBox(GlassDropdownBox):
    def __init__(self):
        super().__init__()
        self.popup_motion = None
        self.menu_expansion = 0.0

    def showPopup(self):
        if not self.count():
            return
        popup = self.view().window()
        if popup.isVisible():
            return
        if self.popup_motion is None:
            self.popup_motion = NativeDropdownMotion(self, popup, self.set_menu_expansion)
        self.popup_motion.prepare()
        with without_native_effect(Qt.UIEffect.UI_AnimateCombo):
            super().showPopup()
        if popup.isVisible():
            self.popup_motion.start_open()

    def hidePopup(self):
        if self.popup_motion is not None:
            self.popup_motion.prepare_close()
        super().hidePopup()

    def set_menu_expansion(self, value):
        if value != self.menu_expansion:
            self.menu_expansion = value
            self.update()

    def paintEvent(self, event) -> None:
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        paint_combo_box(painter, option)
        draw_dropdown_chevron(painter, option, rotation=180 * self.menu_expansion)


class DropdownButton(DropdownMouseFeedback, QPushButton):
    def __init__(self, text: str):
        super().__init__(text)
        self.setObjectName("dropdownButton")
        self.menu_expansion = 0.0

    def set_menu_expansion(self, value):
        if value != self.menu_expansion:
            self.menu_expansion = value
            self.update()

    def paintEvent(self, event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        draw_dropdown_chevron(painter, option, rotation=180 * self.menu_expansion)


class StepSpinBox(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setObjectName("stepSpinBox")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove, QEvent.Type.HoverLeave):
            self.update()
        return handled

    def paintEvent(self, event) -> None:
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_SpinBox
        up = QStyle.SubControl.SC_SpinBoxUp
        down = QStyle.SubControl.SC_SpinBoxDown
        subcontrols = option.subControls
        option.subControls &= ~(up | down)
        painter = QStylePainter(self)
        painter.drawComplexControl(control, option)
        option.subControls = subcontrols
        cursor = self.mapFromGlobal(QCursor.pos()) if self.underMouse() else None

        for part, step, upward in (
            (up, QSpinBox.StepEnabledFlag.StepUpEnabled, True),
            (down, QSpinBox.StepEnabledFlag.StepDownEnabled, False),
        ):
            bounds = self.style().subControlRect(control, option, part, self)
            area = QRectF(bounds)
            color = option.palette.color(QPalette.ColorRole.ButtonText)
            if not self.isEnabled() or not (option.stepEnabled & step):
                color.setAlphaF(0.45)
            elif cursor is not None and bounds.contains(cursor):
                highlight = QColor(color)
                highlight.setAlphaF(0.16)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(highlight)
                painter.drawRoundedRect(area.adjusted(1, 1, -1, -1), 4, 4)
            draw_chevron(painter, area.center(), color, upward=upward)


class ElidedLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.full_text = ""
        self.suffix = ""

    def set_full_text(self, text: str, *, suffix: str = "") -> None:
        if (text, suffix) != (self.full_text, self.suffix):
            self.full_text = text
            self.suffix = suffix
            self.update_text()

    def update_text(self) -> None:
        metrics = self.fontMetrics()
        text_width = max(0, self.contentsRect().width() - metrics.horizontalAdvance(self.suffix))
        text = metrics.elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, text_width)
        self.setText(text + self.suffix)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update_text()


class OpenImageButton(QToolButton):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("打开图片")
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.colors = DARK

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.setPen(QPen(QColor(self.colors["text"]), 1.4, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        folder = QPainterPath(QPointF(-8, 5.5))
        folder.lineTo(-8, -5.5)
        folder.lineTo(-2.5, -5.5)
        folder.lineTo(-0.5, -3.5)
        folder.lineTo(6.5, -3.5)
        folder.lineTo(6.5, -1)
        folder.moveTo(-8, 5.5)
        folder.lineTo(-5, -1)
        folder.lineTo(8.5, -1)
        folder.lineTo(5.5, 5.5)
        folder.lineTo(-8, 5.5)
        painter.drawPath(folder)


class CompareButton(QToolButton):
    def __init__(self, *, split: bool = False):
        super().__init__()
        self.setCheckable(split)
        if split:
            self.setAccessibleName("同构图对比（分割对比）")
            self.setToolTip("同构图对比（分割对比）\n拖动分割线，左侧修前，右侧修后")
        else:
            self.setAccessibleName("查看完整原图")
            self.setToolTip("按住查看完整原图，松开返回编辑效果。")
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.comparing = False
        self.colors = DARK

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        color = self.colors["accent_label" if self.comparing else "text"]
        if self.isChecked():
            color = self.colors["accent_text"]
        if not self.isEnabled():
            color = self.colors["disabled_text"]
        painter.setPen(QPen(QColor(color), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawRoundedRect(QRectF(-8, -6, 16, 12), 2, 2)
        if self.isCheckable():
            painter.drawLine(QPointF(0, -8), QPointF(0, -2.5))
            painter.drawLine(QPointF(0, 2.5), QPointF(0, 8))
            painter.drawEllipse(QPointF(0, 0), 2.5, 2.5)
            return
        painter.drawLine(QPointF(0, -8), QPointF(0, 8))
        painter.fillRect(QRectF(-5.5, -3.5, 3, 7), QColor(color))


class GeometryButton(QToolButton):
    def __init__(self, title: str, *, mirror: bool, reversed: bool = False):
        super().__init__()
        self.setObjectName("geometryAction")
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setCheckable(mirror)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(34)
        self.mirror = mirror
        self.reversed = reversed
        self.colors = DARK

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        color = self.colors["accent_text" if self.isChecked() else "text"]
        if not self.isEnabled():
            color = self.colors["disabled_text"]
        painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        path = QPainterPath()
        if self.mirror:
            if self.reversed:
                painter.rotate(90)
            painter.drawLine(QPointF(0, -8), QPointF(0, 8))
            for side in (-1, 1):
                path.moveTo(3 * side, -5)
                path.lineTo(8 * side, 5)
                path.lineTo(3 * side, 5)
                path.closeSubpath()
        else:
            if self.reversed:
                painter.scale(-1, 1)
            painter.drawArc(QRectF(-6.5, -6.5, 13, 13), 28 * 16, 302 * 16)
            path.moveTo(6, -7)
            path.lineTo(6, -2)
            path.lineTo(1, -2)
        painter.drawPath(path)


class ImageCanvas(QWidget):
    def __init__(self, placeholder: str = ""):
        super().__init__()
        self.image = QImage()
        self.placeholder = placeholder
        self.colors = DARK

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def image_rect(self) -> QRectF:
        if self.image.isNull():
            return QRectF()
        padding = min(24, self.width() / 4, self.height() / 4)
        area = QRectF(self.rect()).adjusted(padding, padding, -padding, -padding)
        scale = min(area.width() / self.image.width(), area.height() / self.image.height())
        rect = QRectF(0, 0, self.image.width() * scale, self.image.height() * scale)
        rect.moveCenter(area.center())
        return rect

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        if self.image.isNull():
            self.paint_empty(painter)
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.paint_image(painter, self.image, self.image_rect())
            self.paint_overlay(painter)

    def paint_image(self, painter, image, area):
        if image.hasAlphaChannel():
            painter.fillRect(area, checkerboard_brush(self.colors["checker_light"], self.colors["checker_dark"]))
        painter.drawImage(area, image, QRectF(image.rect()))

    def paint_overlay(self, painter: QPainter) -> None:
        pass

    def paint_empty(self, painter: QPainter) -> None:
        unit = self.fontMetrics().height()
        center = QRectF(self.rect()).center()
        icon = QRectF(0, 0, unit * 3.4, unit * 2.5)
        icon.moveCenter(center - QPointF(0, unit * 1.35))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.colors["guide"]), 1.5, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(icon, 8, 8)
        x, y = icon.center().x(), icon.center().y()
        painter.setPen(QPen(QColor(self.colors["accent"]), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x, y - unit / 2), QPointF(x, y + unit / 2))
        painter.drawLine(QPointF(x - unit / 3, y + unit / 6), QPointF(x, y + unit / 2))
        painter.drawLine(QPointF(x + unit / 3, y + unit / 6), QPointF(x, y + unit / 2))
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(QRectF(0, center.y() + unit / 2, self.width(), unit * 2),
                         Qt.AlignmentFlag.AlignCenter, self.placeholder)


class ResetButton(QPushButton):
    def __init__(self, title: str):
        super().__init__("重置")
        self.setObjectName("parameterReset")
        describe(self, "accessibleName", "重置{title}", title=title)
        describe(self, "toolTip", "重置{title}", title=title)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedSize(48, 24)
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.hide()


class ParameterValue(QDoubleSpinBox):
    def __init__(self, title: str, minimum: float, maximum: float, decimals: int, suffix: str):
        super().__init__()
        self.setObjectName("parameterValue")
        self.setDecimals(decimals)
        self.setRange(minimum, maximum)
        self.setSuffix(suffix)
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setFixedSize(78, 24)
        describe(self, "accessibleName", "{title}数值", title=title)
        describe(self, "toolTip", "输入{title}", title=title)
        self.lineEdit().installEventFilter(self)

    def textFromValue(self, value: float) -> str:
        magnitude = super().textFromValue(abs(value))
        if value < 0:
            return f"−{magnitude}"
        if value > 0 and self.minimum() < 0 < self.maximum():
            return f"+{magnitude}"
        return magnitude

    def eventFilter(self, watched, event) -> bool:
        if (watched is self.lineEdit() and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.selectAll()
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:
        if shortcut_matches(self, "cancel_value", event):
            self.lineEdit().setText(self.textFromValue(self.value()) + self.suffix())
            self.selectAll()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event) -> None:
        event.ignore()


class DefaultSlider(QSlider):
    ADJUSTMENT_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
                       Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End)

    def __init__(self, default: int, gradient: tuple[str, str] | None = None):
        super().__init__(Qt.Orientation.Horizontal)
        self.default = default
        self.gradient = gradient
        self.colors = DARK
        self.keyboard_adjusting = False
        self.setMinimumHeight(22)

    def keyPressEvent(self, event) -> None:
        self.keyboard_adjusting = event.key() in self.ADJUSTMENT_KEYS
        try:
            super().keyPressEvent(event)
        finally:
            self.keyboard_adjusting = False

    def paintEvent(self, event) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_Slider
        handle = QStyle.SubControl.SC_SliderHandle
        style = self.style()

        def center_at(value: int):
            option.sliderPosition = value
            thumb = QRectF(style.subControlRect(control, option, handle, self))
            return QPointF(thumb.center().x(), self.height() / 2)

        current = center_at(self.sliderPosition())
        start, end = center_at(self.minimum()), center_at(self.maximum())
        neutral = center_at(self.default)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        focused = self.hasFocus()
        active = QColor(self.colors["accent"] if self.isEnabled() else self.colors["disabled_text"])
        track = QBrush(QColor(self.colors["track"]))
        if self.gradient and self.isEnabled():
            gradient = QLinearGradient(start, end)
            gradient.setColorAt(0, QColor(self.gradient[0]))
            gradient.setColorAt(0.5, QColor(self.colors["track"]))
            gradient.setColorAt(1, QColor(self.gradient[1]))
            track = QBrush(gradient)
        painter.setPen(QPen(track, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(start, end)
        if current != neutral and not self.gradient:
            painter.setPen(QPen(active, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(neutral, current)
        if self.minimum() < 0 < self.maximum():
            zero = center_at(0)
            painter.setPen(QPen(QColor(self.colors["muted"]), 1))
            painter.drawLine(zero - QPointF(0, 9), zero + QPointF(0, 9))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.colors["accent_hover"]) if focused else active)
        radius = 8 if focused else 6
        painter.drawEllipse(current, radius, radius)


class SliderRow(QWidget):
    def __init__(self, title: str, minimum: int, maximum: int, default: int = 0, *,
                 decimals: int = 0, suffix: str = "", gradient: tuple[str, str] | None = None,
                 action: QWidget | None = None):
        super().__init__()
        self.scale = 10 ** decimals
        self.default = default * self.scale
        self.slider = DefaultSlider(self.default, gradient)
        self.slider.setRange(minimum * self.scale, maximum * self.scale)
        if decimals:
            self.slider.setSingleStep(self.scale // 10)
            self.slider.setPageStep(self.scale)
        self.slider.setAccessibleName(title)
        self.slider.setValue(self.default)
        self.value = ParameterValue(title, minimum, maximum, decimals, suffix)
        self.value.setSingleStep(self.slider.singleStep() / self.scale)
        self.value.valueChanged.connect(lambda value: self.slider.setValue(round(value * self.scale)))
        self.reset_button = ResetButton(title)
        self.reset_button.clicked.connect(self.reset)
        self.slider.valueChanged.connect(self.update_value_display)
        caption = QHBoxLayout()
        caption.setSpacing(3)
        self.title = QLabel(title)
        caption.addWidget(self.title)
        caption.addStretch()
        caption.addWidget(self.reset_button)
        if action is not None:
            self.value.setFixedWidth(self.value.width() - action.minimumWidth() - caption.spacing())
            caption.addWidget(action)
        caption.addWidget(self.value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addLayout(caption)
        layout.addWidget(self.slider)
        self.update_value_display(self.default)

    def update_value_display(self, number: int) -> None:
        with QSignalBlocker(self.value):
            self.value.setValue(number / self.scale)
        changed = number != self.default
        if self.value.property("adjusted") != changed:
            self.value.setProperty("adjusted", changed)
            for widget in (self.value, self.value.lineEdit()):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
        self.reset_button.setVisible(changed)

    def reset(self) -> None:
        if self.reset_button.hasFocus() or self.value.hasFocus():
            self.slider.setFocus(Qt.FocusReason.OtherFocusReason)
        self.slider.setValue(self.default)


class FloatingScrollBar(QScrollBar):
    def __init__(self, parent: QWidget):
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setObjectName("floatingScrollBar")
        self.setAccessibleName("面板滚动条")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opacity_effect = QGraphicsOpacityEffect(self, opacity=0)
        self.setGraphicsEffect(self.opacity_effect)
        self.fade = QPropertyAnimation(self.opacity_effect, b"opacity", self, duration=160, endValue=0.0)
        ease = QEasingCurve(QEasingCurve.Type.BezierSpline)
        ease.addCubicBezierSegment(QPointF(0.23, 1), QPointF(0.32, 1), QPointF(1, 1))
        self.fade.setEasingCurve(ease)
        self.idle = QTimer(self, interval=700, singleShot=True)
        self.idle.timeout.connect(self.fade_out)
        self.sliderPressed.connect(self.reveal)
        self.sliderReleased.connect(self.reveal)
        self.hide()

    def reveal(self) -> None:
        if self.isVisible() and self.isEnabled():
            self.fade.stop()
            self.opacity_effect.setOpacity(0.9 if self.underMouse() or self.isSliderDown() else 0.68)
            self.idle.start()

    def fade_out(self) -> None:
        if self.underMouse() or self.isSliderDown():
            return
        if (QApplication.isEffectEnabled(Qt.UIEffect.UI_General)
                and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration)):
            self.fade.setStartValue(self.opacity_effect.opacity())
            self.fade.start()
        else:
            self.opacity_effect.setOpacity(0)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.reveal()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.idle.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.idle.stop()
        self.fade.stop()
        self.opacity_effect.setOpacity(0)


class DragScrollArea(QScrollArea):
    WHEEL_CONTROLS = (QSlider, QAbstractSpinBox, QComboBox)

    def __init__(self, content: QWidget):
        super().__init__()
        self.drag_targets = set()
        self.drag_start = None
        self.dragging = False
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.floating_bar = FloatingScrollBar(self)
        scrollbar = self.verticalScrollBar()
        self.floating_bar.valueChanged.connect(scrollbar.setValue)
        scrollbar.rangeChanged.connect(self.sync_scrollbar)
        scrollbar.valueChanged.connect(self.scrollbar_moved)
        self.setWidgetResizable(True)
        self.setWidget(content)
        # Keep combo popups and nested text/list viewports in charge of their own input.
        panel_widgets = (widget for widget in content.findChildren(QWidget) if content.isAncestorOf(widget))
        for widget in (self.viewport(), content, *panel_widgets):
            parent = widget.parentWidget()
            if parent is not self and isinstance(parent, QAbstractScrollArea) and widget is parent.viewport():
                continue
            if type(widget) is QWidget or isinstance(widget, (QLabel, SliderRow)):
                self.drag_targets.add(widget)
                widget.installEventFilter(self)
            elif isinstance(widget, self.WHEEL_CONTROLS):
                widget.installEventFilter(self)

    def sync_scrollbar(self) -> None:
        scrollbar = self.verticalScrollBar()
        with QSignalBlocker(self.floating_bar):
            self.floating_bar.setRange(scrollbar.minimum(), scrollbar.maximum())
            self.floating_bar.setPageStep(scrollbar.pageStep())
            self.floating_bar.setSingleStep(scrollbar.singleStep())
            self.floating_bar.setValue(scrollbar.value())
        self.floating_bar.setVisible(scrollbar.maximum() > scrollbar.minimum())
        self.floating_bar.raise_()

    def scrollbar_moved(self, value: int) -> None:
        with QSignalBlocker(self.floating_bar):
            self.floating_bar.setValue(value)
        self.floating_bar.reveal()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        viewport = self.viewport().geometry()
        self.floating_bar.setGeometry(viewport.right() - 13, viewport.top() + 5, 10, max(0, viewport.height() - 10))
        self.sync_scrollbar()

    def wheelEvent(self, event) -> None:
        super().wheelEvent(event)
        self.floating_bar.reveal()

    def scroll_parameter_wheel(self, event) -> bool:
        scrollbar = self.verticalScrollBar()
        if scrollbar.minimum() == scrollbar.maximum():
            return False
        self.wheelEvent(event)
        # Keep the wheel on the panel even when it reaches the top or bottom.
        event.accept()
        return True

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.Wheel and isinstance(watched, self.WHEEL_CONTROLS):
            return self.scroll_parameter_wheel(event)
        if watched not in self.drag_targets:
            return super().eventFilter(watched, event)
        scrollbar = self.verticalScrollBar()
        if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if scrollbar.maximum() > scrollbar.minimum():
                self.drag_start = (event.globalPosition().y(), scrollbar.value())
                self.dragging = False
                return True
        elif event_type == QEvent.Type.MouseMove and self.drag_start is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                y, value = self.drag_start
                distance = round(y - event.globalPosition().y())
                if self.dragging or abs(distance) >= QApplication.startDragDistance():
                    self.dragging = True
                    scrollbar.setValue(value + distance)
                return True
            self.drag_start = None
        elif event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self.drag_start is not None:
                self.drag_start = None
                return True
        return super().eventFilter(watched, event)
