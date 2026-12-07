"""Arasaka-style theme: near-black panels, cold greys, hard red accents, square corners."""

BG0 = "#08080a"      # deepest background (canvas)
BG1 = "#0f0f12"      # window
BG2 = "#16161b"      # panels / inputs
BG3 = "#202027"      # raised / hover
LINE = "#2c2c34"     # borders
TEXT = "#c4c4cc"
TEXT_DIM = "#6e6e78"
RED = "#e3122b"
RED_HOT = "#ff2a40"
RED_DARK = "#6d0a14"
WHITE = "#f2f2f5"
WARN = "#ffb020"
OUT = "#18d4ff"       # objects that leave the laser bed

RADIUS = 4        # corner rounding everywhere (px)

FONT_UI = '"Bahnschrift", "Segoe UI", "DejaVu Sans", sans-serif'
FONT_MONO = '"Consolas", "Cascadia Mono", "DejaVu Sans Mono", monospace'

QSS = f"""
* {{
    font-family: {FONT_UI};
    font-size: 10pt;
    color: {TEXT};
}}
QMainWindow, QDialog, QWidget#root {{ background: {BG1}; }}
QWidget {{ background: {BG1}; }}

QMenuBar {{ background: {BG0}; border-bottom: 1px solid {RED_DARK}; }}
QMenuBar::item {{ padding: 5px 12px; background: transparent; text-transform: uppercase; }}
QMenuBar::item:selected {{ background: {RED_DARK}; color: {WHITE}; }}
QMenu {{ background: {BG2}; border: 1px solid {RED_DARK}; }}
QMenu::item {{ padding: 5px 24px 5px 14px; }}
QMenu::item:selected {{ background: {RED}; color: {WHITE}; }}
QMenu::item:disabled {{ color: {TEXT_DIM}; background: transparent; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}

QLabel {{ background: transparent; }}
QLabel[role="caption"] {{ color: {TEXT_DIM}; font-size: 8pt; letter-spacing: 1px; }}
QLabel[role="title"] {{ color: {RED}; font-size: 13pt; font-weight: bold; letter-spacing: 3px; }}
QLabel[role="sub"] {{ color: {TEXT_DIM}; font-size: 8pt; letter-spacing: 2px; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {BG2};
    border: 1px solid {LINE};
    border-radius: {RADIUS}px;
    padding: 3px 5px;
    selection-background-color: {RED};
    selection-color: {WHITE};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {RED};
}}
QPlainTextEdit#console {{ font-family: {FONT_MONO}; font-size: 9pt; background: {BG0}; }}
QLineEdit#cmd {{ font-family: {FONT_MONO}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox::down-arrow {{ image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
                         border-top: 6px solid {RED}; margin-right: 6px; }}
QComboBox QAbstractItemView {{ background: {BG2}; border: 1px solid {RED_DARK};
                               selection-background-color: {RED}; }}

QPushButton {{
    background: {BG2};
    border: 1px solid {LINE};
    border-radius: {RADIUS}px;
    padding: 5px 10px;
    text-transform: uppercase;
    letter-spacing: 1px;
}}
QPushButton:hover {{ border: 1px solid {RED}; color: {WHITE}; background: {BG3}; }}
QPushButton:pressed {{ background: {RED}; color: {WHITE}; }}
QPushButton:checked {{ background: {RED_DARK}; border: 1px solid {RED}; color: {WHITE}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; border: 1px solid {BG3}; }}
QPushButton[accent="true"] {{ background: {RED_DARK}; border: 1px solid {RED}; color: {WHITE}; }}
QPushButton[accent="true"]:hover {{ background: {RED}; }}
QPushButton[tool="true"] {{ min-width: 56px; min-height: 44px; font-size: 8pt; padding: 2px 4px; }}
QPushButton[mini="true"] {{ padding: 4px 5px; letter-spacing: 0px; font-size: 8.5pt; }}
QPushButton[jog="true"] {{ min-width: 40px; min-height: 36px; max-width: 40px; font-size: 13pt; padding: 0px; }}

QToolButton {{ background: {BG2}; border: 1px solid {LINE}; padding: 3px; }}
QToolButton:hover {{ border: 1px solid {RED}; }}

QProgressBar {{ background: {BG2}; border: 1px solid {LINE}; border-radius: {RADIUS}px; text-align: center; height: 16px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {RED_DARK}, stop:1 {RED}); }}

QSlider::groove:vertical {{ background: {BG2}; width: 4px; border: 1px solid {LINE}; }}
QSlider::handle:vertical {{ background: {RED}; height: 12px; margin: 0 -8px; border: 1px solid {RED_HOT}; }}
QSlider::groove:horizontal {{ background: {BG2}; height: 4px; border: 1px solid {LINE}; }}
QSlider::handle:horizontal {{ background: {RED}; width: 12px; margin: -8px 0; border: 1px solid {RED_HOT}; }}
QSlider::sub-page:horizontal {{ background: {RED_DARK}; }}
QSlider::add-page:vertical {{ background: {RED_DARK}; }}

QTabWidget::pane {{ border: 1px solid {LINE}; top: -1px; }}
QTabBar::tab {{ background: {BG2}; border: 1px solid {LINE}; padding: 5px 14px; text-transform: uppercase;
                letter-spacing: 1px; margin-right: 1px; }}
QTabBar::tab:selected {{ background: {BG1}; border-top: 2px solid {RED}; color: {WHITE}; }}

QTreeWidget, QTableWidget, QListWidget {{
    background: {BG0}; alternate-background-color: {BG2};
    border: 1px solid {LINE}; gridline-color: {LINE};
    selection-background-color: {RED_DARK}; selection-color: {WHITE};
}}
QHeaderView::section {{ background: {BG2}; border: none; border-right: 1px solid {LINE};
                        border-bottom: 1px solid {RED_DARK}; padding: 4px; text-transform: uppercase;
                        font-size: 8pt; letter-spacing: 1px; color: {TEXT_DIM}; }}

QScrollBar:vertical {{ background: {BG0}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BG3}; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {RED_DARK}; }}
QScrollBar:horizontal {{ background: {BG0}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BG3}; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}

QStatusBar {{ background: {BG0}; border-top: 1px solid {RED_DARK}; }}
QStatusBar QLabel {{ padding: 0 8px; font-family: {FONT_MONO}; font-size: 9pt; }}
QSplitter::handle {{ background: {RED_DARK}; width: 2px; }}
QGroupBox {{ border: 1px solid {LINE}; margin-top: 10px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {RED}; text-transform: uppercase;
                    letter-spacing: 2px; font-size: 8pt; }}
QCheckBox::indicator {{ width: 12px; height: 12px; border: 1px solid {LINE}; background: {BG2}; }}
QCheckBox::indicator:checked {{ background: {RED}; border: 1px solid {RED_HOT}; }}
QToolTip {{ background: {BG2}; color: {TEXT}; border: 1px solid {RED}; }}
QMenu {{ border-radius: {RADIUS}px; padding: 3px; }}
QMenu::item {{ border-radius: 3px; }}
QMenuBar::item {{ border-radius: 3px; }}
QTabBar::tab {{ border-top-left-radius: {RADIUS}px; border-top-right-radius: {RADIUS}px; }}
QTabWidget::pane {{ border-radius: {RADIUS}px; border-top-left-radius: 0px; }}
QTreeWidget, QTableWidget, QListWidget, QPlainTextEdit#console {{ border-radius: {RADIUS}px; }}
QTreeWidget::item, QListWidget::item {{ border-radius: 3px; }}
QGroupBox {{ border-radius: {RADIUS}px; }}
QToolTip {{ border-radius: {RADIUS}px; }}
QToolButton {{ border-radius: {RADIUS}px; }}
QCheckBox::indicator {{ border-radius: 3px; }}
QProgressBar::chunk {{ border-radius: 3px; }}
QSlider::handle:vertical, QSlider::handle:horizontal {{ border-radius: 3px; }}
QSlider::groove:vertical, QSlider::groove:horizontal {{ border-radius: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ border-radius: 3px; }}
QComboBox QAbstractItemView {{ border-radius: {RADIUS}px; }}
QFrame#jogframe {{ border-radius: {RADIUS}px; }}
"""
