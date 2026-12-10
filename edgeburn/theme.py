"""Two themes, switchable live (the slider under RESET 100%):

  night   the Arasaka look: near-black, cold greys, red accents. Almost no blue light, easy on the eyes
          in a dark workshop and next to a laser.
  studio  a multicolour code-editor style (Monokai-like, as in VS Code): charcoal background with Night's
          laser red as the accent, plus green, orange, cyan, purple and yellow, each meaning one thing everywhere.

Everything reads its colours from this module at draw time (theme.RED, theme.GRID_MAJOR …), so apply()
switches the whole app. Widgets with their own inline stylesheet register it with styled() so they
follow too.
"""
import weakref

PALETTES = {
    "night": dict(
        BG0="#08080a", BG1="#0f0f12", BG2="#16161b", BG3="#202027", LINE="#2c2c34",
        TEXT="#c4c4cc", TEXT_DIM="#6e6e78", WHITE="#f2f2f5",
        RED="#e3122b", RED_HOT="#ff2a40", RED_DARK="#6d0a14",          # accent
        WARN="#ffb020", OUT="#18d4ff",
        OK="#e3122b", OK_DARK="#6d0a14", INFO="#e3122b", HOLD="#e3122b", NUM="#c4c4cc", STR="#c4c4cc",
        TAB="#e3122b", CHECK="#e3122b",
        BED_FILL="#0d0d11", GRID_MINOR="#121217", GRID_MAJOR="#1d1d24", BED_EDGE="#6d0a14", AXIS="#3a0a12",
        JOBBOX="#7a7a52", TRAVEL="#5a5a6e", RULER_TEXT="#6e6e78", RULER_LINE="#6d0a14", DRO_BG="#0f0f12",
        SEL="#e3122b", SEL_HOT="#ff2a40", SEL_DARK="#6d0a14", LASER="#ff2a40",   # content accents
        LABEL="Night", BLURB="red on black · low blue light",
        # layer / group colours: warm only, so Night stays low on blue light
        STYLE_RED="",
        GROUPS=["#e3122b", "#ff8a1a", "#ffd23f", "#f3e2c0", "#ff5470", "#c98a2e", "#ffb38a", "#b0101f"]),
    "studio": dict(
        BG0="#1e1f1c", BG1="#272822", BG2="#2f302a", BG3="#3e3d32", LINE="#46473d",
        TEXT="#f8f8f2", TEXT_DIM="#8f8b74", WHITE="#ffffff",
        RED="#e3122b", RED_HOT="#ff2a40", RED_DARK="#7a1420",          # accent: Night's laser red
        WARN="#fd971f", OUT="#fd971f",
        OK="#a6e22e", OK_DARK="#3d5212", INFO="#66d9ef", HOLD="#fd971f", NUM="#ae81ff", STR="#e6db74",
        TAB="#66d9ef", CHECK="#a6e22e",
        BED_FILL="#23241f", GRID_MINOR="#2a2b25", GRID_MAJOR="#37382f", BED_EDGE="#4a8a99", AXIS="#a6e22e",
        JOBBOX="#e6db74", TRAVEL="#75715e", RULER_TEXT="#ae81ff", RULER_LINE="#46473d", DRO_BG="#272822",
        # no red in the content (canvas, layers, file cards): cyan selection, red stays on menus / STOP / warnings
        SEL="#66d9ef", SEL_HOT="#a1ecfa", SEL_DARK="#2f5059", LASER="#f8f8f2",
        LABEL="Studio", BLURB="multicolour · red only on menus, STOP and warnings",
        GROUPS=["#a6e22e", "#ae81ff", "#e6db74", "#78a9ff", "#3ee0b5", "#f8f8f2", "#d7ba7d", "#b5cea8"],
        STYLE_RED="#78a9ff"),        # a red style colour (e.g. Cut) is shown in blue in Studio
}

NAME = "night"
RADIUS = 4        # corner rounding everywhere (px)
FONT_UI = '"Bahnschrift", "Segoe UI", "DejaVu Sans", sans-serif'
FONT_MONO = '"Consolas", "Cascadia Mono", "DejaVu Sans Mono", monospace'
_styled = []      # (weakref to widget, fn -> stylesheet)


def build_qss(p: dict) -> str:
    BG0, BG1, BG2, BG3, LINE = p["BG0"], p["BG1"], p["BG2"], p["BG3"], p["LINE"]
    TEXT, TEXT_DIM, WHITE = p["TEXT"], p["TEXT_DIM"], p["WHITE"]
    RED, RED_HOT, RED_DARK = p["RED"], p["RED_HOT"], p["RED_DARK"]
    OK, OK_DARK, INFO, HOLD, NUM, TAB, CHECK = p["OK"], p["OK_DARK"], p["INFO"], p["HOLD"], p["NUM"], p["TAB"], p["CHECK"]
    return f"""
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
    selection-background-color: {SEL};
    selection-color: {WHITE};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {SEL};
}}
QPlainTextEdit#console {{ font-family: {FONT_MONO}; font-size: 9pt; background: {BG0}; }}
QLineEdit#cmd {{ font-family: {FONT_MONO}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox::down-arrow {{ image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
                         border-top: 6px solid {SEL}; margin-right: 6px; }}
QComboBox QAbstractItemView {{ background: {BG2}; border: 1px solid {SEL_DARK};
                               selection-background-color: {SEL}; }}

QPushButton {{
    background: {BG2};
    border: 1px solid {LINE};
    border-radius: {RADIUS}px;
    padding: 5px 10px;
    text-transform: uppercase;
    letter-spacing: 1px;
}}
QPushButton:hover {{ border: 1px solid {SEL}; color: {WHITE}; background: {BG3}; }}
QPushButton:pressed {{ background: {SEL}; color: {WHITE}; }}
QPushButton:checked {{ background: {SEL_DARK}; border: 1px solid {SEL}; color: {WHITE}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; border: 1px solid {BG3}; }}
QPushButton[accent="true"] {{ background: {SEL_DARK}; border: 1px solid {SEL}; color: {WHITE}; }}
QPushButton[accent="true"]:hover {{ background: {SEL}; }}
QPushButton[tool="true"] {{ min-width: 56px; min-height: 44px; font-size: 8pt; padding: 2px 4px; }}
QPushButton[mini="true"] {{ padding: 4px 5px; letter-spacing: 0px; font-size: 8.5pt; }}
QPushButton[jog="true"] {{ min-width: 40px; min-height: 36px; max-width: 40px; font-size: 13pt; padding: 0px; }}

QToolButton {{ background: {BG2}; border: 1px solid {LINE}; padding: 3px; }}
QToolButton:hover {{ border: 1px solid {SEL}; }}

QProgressBar {{ background: {BG2}; border: 1px solid {LINE}; border-radius: {RADIUS}px; text-align: center; height: 16px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {SEL_DARK}, stop:1 {SEL}); }}

QSlider::groove:vertical {{ background: {BG2}; width: 4px; border: 1px solid {LINE}; }}
QSlider::handle:vertical {{ background: {SEL}; height: 12px; margin: 0 -8px; border: 1px solid {SEL_HOT}; }}
QSlider::groove:horizontal {{ background: {BG2}; height: 4px; border: 1px solid {LINE}; }}
QSlider::handle:horizontal {{ background: {SEL}; width: 12px; margin: -8px 0; border: 1px solid {SEL_HOT}; }}
QSlider::sub-page:horizontal {{ background: {SEL_DARK}; }}
QSlider::add-page:vertical {{ background: {SEL_DARK}; }}

QTabWidget::pane {{ border: 1px solid {LINE}; top: -1px; }}
QTabBar::tab {{ background: {BG2}; border: 1px solid {LINE}; padding: 5px 14px; text-transform: uppercase;
                letter-spacing: 1px; margin-right: 1px; }}
QTabBar::tab:selected {{ background: {BG1}; border-top: 2px solid {SEL}; color: {WHITE}; }}

QTreeWidget, QTableWidget, QListWidget {{
    background: {BG0}; alternate-background-color: {BG2};
    border: 1px solid {LINE}; gridline-color: {LINE};
    selection-background-color: {SEL_DARK}; selection-color: {WHITE};
}}
QHeaderView::section {{ background: {BG2}; border: none; border-right: 1px solid {LINE};
                        border-bottom: 1px solid {SEL_DARK}; padding: 4px; text-transform: uppercase;
                        font-size: 8pt; letter-spacing: 1px; color: {TEXT_DIM}; }}

QScrollBar:vertical {{ background: {BG0}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BG3}; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {SEL_DARK}; }}
QScrollBar:horizontal {{ background: {BG0}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BG3}; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}

QStatusBar {{ background: {BG0}; border-top: 1px solid {SEL_DARK}; }}
QStatusBar QLabel {{ padding: 0 8px; font-family: {FONT_MONO}; font-size: 9pt; }}
QSplitter::handle {{ background: {SEL_DARK}; width: 2px; }}
QGroupBox {{ border: 1px solid {LINE}; margin-top: 10px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {SEL}; text-transform: uppercase;
                    letter-spacing: 2px; font-size: 8pt; }}
QCheckBox::indicator {{ width: 12px; height: 12px; border: 1px solid {LINE}; background: {BG2}; }}
QCheckBox::indicator:checked {{ background: {SEL}; border: 1px solid {SEL_HOT}; }}
QToolTip {{ background: {BG2}; color: {TEXT}; border: 1px solid {SEL}; }}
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

QTabBar::tab:selected {{ border-top: 2px solid {TAB}; }}
QCheckBox::indicator:checked {{ background: {CHECK}; border: 1px solid {CHECK}; }}
QSpinBox, QDoubleSpinBox {{ color: {NUM}; }}
QPushButton[kind="run"] {{ background: {OK_DARK}; border: 1px solid {OK}; color: {WHITE}; }}
QPushButton[kind="run"]:hover {{ background: {OK}; color: {BG0}; }}
QPushButton[kind="stop"] {{ border: 1px solid {RED}; color: {RED_HOT}; }}
QPushButton[kind="stop"]:hover {{ background: {RED}; color: {WHITE}; }}
QPushButton[kind="hold"] {{ border: 1px solid {HOLD}; }}
QPushButton[kind="hold"]:checked {{ background: {HOLD}; color: {BG0}; }}
QPushButton[kind="connect"] {{ border: 1px solid {INFO}; color: {INFO}; }}
QPushButton[kind="connect"]:hover {{ background: {INFO}; color: {BG0}; }}
QPushButton[kind="info"]:hover {{ border: 1px solid {INFO}; color: {INFO}; }}
"""


def style_color(c: str) -> str:
    """How a style's own colour is shown in the current theme. Studio keeps red out of the content, so a
    red style colour (hue near 0°) is drawn in the theme's STYLE_RED instead; Night shows it as is."""
    alt = globals().get("STYLE_RED")
    if not alt or not c:
        return c
    from PySide6.QtGui import QColor
    q = QColor(c)
    h, sat, val = q.hsvHueF(), q.hsvSaturationF(), q.valueF()
    if h >= 0 and (h < 0.045 or h > 0.93) and sat > 0.45 and val > 0.3:
        return alt
    return c


def apply(name: str) -> str:
    """Switch the module's colours to a palette and return the new application stylesheet."""
    global NAME, QSS
    if name not in PALETTES:
        name = "night"
    NAME = name
    globals().update({k: v for k, v in PALETTES[name].items() if k.isupper()})
    QSS = build_qss(PALETTES[name])
    for ref, fn in list(_styled):
        w = ref()
        if w is None:
            _styled.remove((ref, fn))
            continue
        try:
            w.setStyleSheet(fn())
        except RuntimeError:            # Qt object already deleted
            _styled.remove((ref, fn))
    return QSS


def styled(widget, fn):
    """Give a widget an inline stylesheet that follows theme switches. fn() builds it from theme.*"""
    _styled.append((weakref.ref(widget), fn))
    widget.setStyleSheet(fn())
    return widget


QSS = ""
apply("night")
