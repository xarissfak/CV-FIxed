"""
main.py — Entry point for CFU Counter Pro
"""

import sys
import logging
from PyQt5.QtWidgets import QApplication

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)

from app import CFUApp


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("CFU Counter Pro")
    window = CFUApp()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
