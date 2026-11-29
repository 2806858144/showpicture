import json
import math
from dataclasses import asdict, dataclass, replace
from functools import lru_cache

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImageReader, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QToolButton, QVBoxLayout,
)

from .i18n import tr


PRESETS = {
    "dew": ("露米", "#b6ffdd", "#45b5a4"),
    "bean": ("布丁", "#ffe4aa", "#e89853"),
    "bloom": ("啵啵", "#ffd4ea", "#d97ba9"),
    "nova": ("星芒", "#e0d3ff", "#9983df"),
    "cloud": ("云朵", "#e4f6ff", "#85bcea"),
}
KEY = "assistant/identity"


@dataclass(frozen=True)
class Identity:
    name: str = ""
    avatar: str = "dew"
    photo: str = ""

    @property
    def title(self):
        return self.name or tr("助手")

    @classmethod
    def load(cls, preferences):
        try:
            data = json.loads(preferences.value(KEY, "{}", type=str))
            name, avatar, photo = (data.get(k, "") for k in ("name", "avatar", "photo"))
            if not all(isinstance(v, str) for v in (name, avatar, photo)):
                return cls()
            if avatar == "photo" and photo and not decoded_photo(photo).isNull():
                return cls(name.strip()[:24], avatar, photo)
            return cls(name.strip()[:24], avatar if avatar in PRESETS else "dew")
        except (AttributeError, ValueError):
            return cls()

    def save(self, preferences):
        preferences.setValue(KEY, json.dumps(asdict(self), ensure_ascii=False))


@lru_cache(maxsize=2)
def decoded_photo(photo):
    pic = QPixmap()
    pic.loadFromData(QByteArray.fromBase64(photo.encode("ascii", errors="ignore")), "PNG")
    return pic


def paint_avatar_face(p, avatar):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#333142"), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    y = 23 if avatar in ("bean", "dew") else 20
    p.drawLine(14, y-1, 14, y+1)
    if avatar == "bean":
        p.drawArc(QRectF(22, y-1, 5, 4), 10*16, 160*16)
    else:
        p.drawLine(25, y-1, 25, y+1)
    p.setPen(QPen(QColor("#333142"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(17, y, 5, 4), 195*16, 150*16)


@lru_cache(maxsize=18)
def avatar_icon(avatar, photo="", *, with_face=True):
    pix = QPixmap(160, 160)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.scale(4, 4)
    if avatar == "photo":
        clip = QPainterPath()
        clip.addEllipse(QRectF(1, 1, 38, 38))
        p.setClipPath(clip)
        src = decoded_photo(photo)
        dim = min(src.width(), src.height())
        p.drawPixmap(QRectF(1, 1, 38, 38), src,
                     QRectF((src.width()-dim)/2, (src.height()-dim)/2, dim, dim))
    else:
        _, light, dark = PRESETS[avatar]
        gradient = QRadialGradient(15, 11, 33)
        gradient.setColorAt(0, QColor(light))
        gradient.setColorAt(1, QColor(dark))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient)
        shape = QPainterPath()
        if avatar == "dew":
            shape.moveTo(19, 2)
            shape.cubicTo(21, 8, 36, 14, 36, 24)
            shape.cubicTo(36, 42, 3, 43, 4, 24)
            shape.cubicTo(4, 15, 14, 10, 19, 2)
        elif avatar == "bean":
            shape.moveTo(4, 25)
            shape.cubicTo(4, 16, 7, 6, 17, 6)
            shape.cubicTo(28, 4, 33, 14, 36, 23)
            shape.cubicTo(43, 39, -2, 40, 4, 25)
        elif avatar == "cloud":
            shape.moveTo(10, 31)
            shape.cubicTo(0, 31, 0, 17, 9, 16)
            shape.cubicTo(10, 4, 26, 2, 30, 14)
            shape.cubicTo(40, 13, 43, 30, 30, 31)
            shape.lineTo(10, 31)
        else:
            petals = 6 if avatar == "bloom" else 4
            for step in range(160):
                angle = step * math.tau / 160
                radius = 16 + (2.5 if avatar == "bloom" else 3.5) * math.cos(petals * angle)
                point = QPointF(20 + radius * math.cos(angle), 20 + radius * math.sin(angle))
                if step == 0:
                    shape.moveTo(point)
                else:
                    shape.lineTo(point)
        shape.closeSubpath()
        p.drawPath(shape)
        if with_face:
            paint_avatar_face(p, avatar)
    p.end()
    icon = QIcon(pix)
    icon.addPixmap(pix, QIcon.Mode.Selected)
    return icon


class IdentityDialog(QDialog):
    def __init__(self, identity, parent):
        super().__init__(parent)
        self.identity = identity
        self.setMinimumWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview)
        self.caption = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.caption.setObjectName("assistantTitle")
        layout.addWidget(self.caption)
        layout.addWidget(QLabel(tr("头像")))
        row = QHBoxLayout()
        self.choices = {}
        for key, (name, _, _) in PRESETS.items():
            b = QToolButton()
            b.setObjectName("avatarChoice")
            b.setIcon(avatar_icon(key))
            b.setIconSize(QSize(40, 40))
            b.setFixedSize(54, 52)
            b.setToolTip(tr(name))
            b.setAccessibleName(tr(name))
            b.setCheckable(True)
            b.clicked.connect(lambda _, k=key: self.select(k))
            self.choices[key] = b
            row.addWidget(b)
        row.addStretch()
        layout.addLayout(row)
        upload = QPushButton(tr("从图片选择…"))
        upload.clicked.connect(self.choose_photo)
        layout.addWidget(upload, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(QLabel(tr("名字")))
        self.name = QLineEdit(identity.name)
        self.name.setMaxLength(24)
        self.name.setPlaceholderText(tr("助手"))
        self.name.textChanged.connect(self.refresh)
        layout.addWidget(self.name)
        names = QHBoxLayout()
        for name, _, _ in PRESETS.values():
            b = QPushButton(tr(name))
            b.clicked.connect(lambda _, button=b: self.name.setText(button.text()))
            names.addWidget(b)
        layout.addLayout(names)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def select(self, key):
        self.identity = replace(self.identity, avatar=key, photo="")
        self.refresh()

    def refresh(self):
        self.identity = replace(self.identity, name=self.name.text().strip())
        self.caption.setText(self.identity.title)
        icon = avatar_icon(self.identity.avatar, self.identity.photo)
        self.setWindowTitle(self.identity.title)
        self.setWindowIcon(icon)
        self.preview.setPixmap(icon.pixmap(QSize(64, 64), self.devicePixelRatioF()))
        for key, button in self.choices.items():
            button.setChecked(key == self.identity.avatar)

    def choose_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("选择头像"), "", tr("图片 (*.png *.jpg *.jpeg *.webp *.bmp)"))
        if path:
            self.import_photo(path)

    def import_photo(self, path):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > 512:
            reader.setScaledSize(size.scaled(512, 512, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            QMessageBox.warning(self, tr("选择头像"), tr("无法读取这张图片。"))
            return
        dim = min(image.width(), image.height())
        image = image.copy((image.width()-dim)//2, (image.height()-dim)//2, dim, dim)
        image = image.scaled(160, 160, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, "PNG"):
            self.identity = replace(self.identity, avatar="photo", photo=bytes(buffer.data().toBase64()).decode("ascii"))
            self.refresh()
