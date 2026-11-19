import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from editor.window import EditorWindow


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("ShowPicture")
    window = EditorWindow()
    window.show()
    if len(sys.argv) > 1:
        window.load_path(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
