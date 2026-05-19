import os
import sys
from pathlib import Path

os.environ.setdefault("YOLO_OFFLINE", "1")
os.environ.setdefault("ULTRALYTICS_SYNC", "0")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.desktop.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Darbo saugos pažeidimų aptikimo sistema")

    icon_path = Path(__file__).parent / "ikonos" / "app.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
