from array import array
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat, QVector2D, QVector3D, QVector4D
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture,
)


VERTEX_SHADER = """
attribute vec2 vertex;
varying vec2 uv;
void main() {
    gl_Position = vec4(vertex, 0.0, 1.0);
    uv = vec2(vertex.x + 1.0, 1.0 - vertex.y) * 0.5;
}
"""


class GlassShader:
    """Render a small texture for the existing raster QWidget paint path."""

    def __init__(self):
        self.context = QOpenGLContext()
        surface_format = QSurfaceFormat()
        surface_format.setVersion(2, 0)
        surface_format.setProfile(QSurfaceFormat.OpenGLContextProfile.NoProfile)
        self.context.setFormat(surface_format)
        self.surface = None
        self.program = None
        self.vertices = None
        self.available = False
        if not self.context.create():
            return
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.context.makeCurrent(self.surface):
            return
        try:
            self.functions = self.context.functions()
            self.program = QOpenGLShaderProgram()
            fragment = Path(__file__).with_name("liquid_glass.frag").read_text(encoding="utf-8")
            if self.context.isOpenGLES():
                fragment = (
                    "#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n"
                    "#else\nprecision mediump float;\n#endif\n" + fragment
                )
            stage = QOpenGLShader.ShaderTypeBit
            if not (self.program.addShaderFromSourceCode(stage.Vertex, VERTEX_SHADER)
                    and self.program.addShaderFromSourceCode(stage.Fragment, fragment)
                    and self.program.link()):
                return
            self.vertices = QOpenGLBuffer()
            data = array("f", (-1, -1, 1, -1, -1, 1, 1, 1)).tobytes()
            if self.vertices.create() and self.vertices.bind():
                self.vertices.allocate(data, len(data))
                self.vertices.release()
                self.available = True
        finally:
            self.context.doneCurrent()

    def render(self, size, ratio, sample_box, optics, tint, layers, frosted, sharp, foreground):
        if not self.available or not self.context.makeCurrent(self.surface):
            return QImage()
        textures = []
        framebuffer = None
        try:
            target = QSize(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio)))
            framebuffer = QOpenGLFramebufferObject(target)
            if not (framebuffer.isValid() and framebuffer.bind() and self.program.bind() and self.vertices.bind()):
                return QImage()
            for unit, source in enumerate((frosted, sharp, foreground)):
                if source is None:
                    continue
                texture = QOpenGLTexture(source, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
                textures.append((unit, texture))
                if not texture.isCreated():
                    return QImage()
                texture.setMinMagFilters(QOpenGLTexture.Filter.Linear, QOpenGLTexture.Filter.Linear)
                texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            program = self.program
            for unit, texture in textures:
                self.functions.glActiveTexture(0x84C0 + unit)  # GL_TEXTURE0
                texture.bind()
            self.functions.glUniform1i(program.uniformLocation("frosted"), 0)
            self.functions.glUniform1i(program.uniformLocation("sharp"), 1 if sharp is not None else 0)
            self.functions.glUniform1i(program.uniformLocation("foreground"), 2 if foreground is not None else 0)
            program.setUniformValue("paneSize", QVector2D(size.width(), size.height()))
            program.setUniformValue("sampleBox", QVector4D(*sample_box))
            program.setUniformValue("optics", QVector4D(*optics))
            program.setUniformValue("tint", QVector4D(*tint))
            program.setUniformValue("layers", QVector3D(*layers))
            program.enableAttributeArray("vertex")
            program.setAttributeBuffer("vertex", 0x1406, 0, 2)  # GL_FLOAT
            self.functions.glViewport(0, 0, target.width(), target.height())
            self.functions.glDrawArrays(0x0005, 0, 4)  # GL_TRIANGLE_STRIP
            program.disableAttributeArray("vertex")
            if self.functions.glGetError():
                return QImage()
            return framebuffer.toImage()
        finally:
            self.functions.glActiveTexture(0x84C0)
            for _, texture in textures:
                texture.destroy()
            if framebuffer is not None:
                framebuffer.release()
                del framebuffer
            self.vertices.release()
            self.program.release()
            self.context.doneCurrent()

    def close(self):
        self.available = False
        if self.surface is not None and self.context.makeCurrent(self.surface):
            self.vertices = None
            self.program = None
            self.context.doneCurrent()
            self.surface.destroy()
            self.surface = None
