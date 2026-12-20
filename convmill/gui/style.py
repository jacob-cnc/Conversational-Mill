"""Colours and the application style sheet (one place for the look)."""

BG = "#1d2024"
PANEL = "#252a30"
PANEL_ALT = "#2c3239"
LINE = "#3a424c"
TEXT = "#e6e9ec"
MUTED = "#9aa4ae"
ACCENT = "#3fb6a8"
ACCENT_DIM = "#2a7f76"
WARN = "#e0b84a"
ERROR = "#e5625c"
APPROVE = "#8fa8ff"
INFO = "#7f8b96"

SEVERITY = {"error": ERROR, "approval": APPROVE, "warning": WARN, "info": INFO}

# toolpath colours by move purpose
PATH = {
    "rapid": "#d8574f",
    "cut": "#4cc3ff",
    "plunge": "#ffd24a",
    "ramp": "#ffb347",
    "lead": "#9be38f",
    "link": "#4cc3ff",
    "wall_finish": "#c58bff",
    "floor_finish": "#ff8fd0",
}
GEOMETRY = "#cfd6dd"
GEOMETRY_SEL = "#ffffff"
GRID = "#2a3036"
AXIS_X = "#d8574f"
AXIS_Y = "#5fcf6f"

SHEET = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 10pt; }}
QMainWindow::separator {{ background: {LINE}; width: 1px; height: 1px; }}
QToolBar {{ background: {PANEL}; border: none; border-bottom: 1px solid {LINE}; spacing: 4px;
           padding: 4px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px;
              padding: 5px 9px; }}
QToolButton:hover {{ background: {PANEL_ALT}; border-color: {LINE}; }}
QToolButton:pressed, QToolButton:checked {{ background: {ACCENT_DIM}; }}
QToolButton:disabled {{ color: #5b636c; }}
QToolButton#primary {{ background: {ACCENT}; color: #0e1513; font-weight: 600; }}
QToolButton#primary:hover {{ background: #52c8ba; }}
QTabWidget::pane {{ border: none; background: {PANEL}; }}
QTabBar::tab {{ background: {BG}; color: {MUTED}; padding: 7px 14px; border: none; }}
QTabBar::tab:selected {{ background: {PANEL}; color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTreeWidget, QListWidget, QTableWidget, QPlainTextEdit, QTextEdit {{
    background: {PANEL}; border: 1px solid {LINE}; border-radius: 4px;
    alternate-background-color: {PANEL_ALT}; selection-background-color: {ACCENT_DIM}; }}
QHeaderView::section {{ background: {PANEL_ALT}; color: {MUTED}; border: none;
    border-bottom: 1px solid {LINE}; padding: 4px 6px; }}
QLineEdit, QComboBox, QSpinBox {{ background: {BG}; border: 1px solid {LINE}; border-radius: 4px;
    padding: 3px 6px; min-height: 22px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit[unset="true"] {{ border-color: {WARN}; }}
QLineEdit:read-only {{ color: {MUTED}; }}
QComboBox QAbstractItemView {{ background: {PANEL}; selection-background-color: {ACCENT_DIM}; }}
QGroupBox {{ border: 1px solid {LINE}; border-radius: 6px; margin-top: 14px; padding: 8px 6px 6px 6px;
    background: {PANEL}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; }}
QScrollArea {{ border: none; }}
QPushButton {{ background: {PANEL_ALT}; border: 1px solid {LINE}; border-radius: 4px; padding: 5px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #5b636c; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-size: 12pt; font-weight: 600; }}
QLabel#badge {{ background: {PANEL_ALT}; border-radius: 9px; padding: 2px 8px; color: {MUTED}; }}
QStatusBar {{ background: {PANEL}; color: {MUTED}; border-top: 1px solid {LINE}; }}
QSplitter::handle {{ background: {LINE}; }}
QMenu {{ background: {PANEL}; border: 1px solid {LINE}; }}
QMenu::item:selected {{ background: {ACCENT_DIM}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
"""
