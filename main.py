"""CAN Battery Monitor: точка входу."""
import sys

from PySide6.QtWidgets import QApplication

import styles
from main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("CAN Battery Monitor")
    app.setStyleSheet(styles.build_stylesheet())
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
