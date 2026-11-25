import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from editor.window import EditorWindow


def main() -> int:
    if sys.platform == "win32":
        from ctypes import c_wchar_p, windll

        # Give the Windows taskbar an identity independent of the Python launcher.
        windll.shell32.SetCurrentProcessExplicitAppUserModelID(c_wchar_p("ShowPicture.Desktop"))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("ShowPicture")
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "assets" / "showpicture.ico")))
    window = EditorWindow()
    window.show()
    if len(sys.argv) > 1:
        window.load_path(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
