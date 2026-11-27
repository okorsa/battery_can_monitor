"""CAN Battery Monitor: entry point."""
import sys

from PySide6.QtWidgets import QApplication

import styles
from app_icon import make_icon
from main_window import MainWindow


def main() -> int:
    if sys.platform == "win32":
        # own taskbar identity, so Windows shows the battery icon instead of the Python one
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "DeyeCan.CANBatteryMonitor")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("CAN Battery Monitor")
    app.setWindowIcon(make_icon())
    app.setStyleSheet(styles.build_stylesheet())
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
