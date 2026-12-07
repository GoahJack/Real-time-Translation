"""Warm paper palette shared by the subtitle rail and companion windows."""

PAPER = "#faf8f4"
SURFACE = "#fffefa"
INK = "#292620"
MUTED = "#645d53"
LINE = "#ded8ce"
TINT = "#eeeae3"
ACCENT = "#a8492d"
ACCENT_HOVER = "#903b24"
ACCENT_SOFT = "#f5e4da"
GOOD = "#376447"
WARN = "#875221"
BAD = "#a83b31"
UI_FONT = "'Segoe UI','Microsoft YaHei UI','Noto Sans CJK SC'"
TITLE_FONT = "'Georgia','Songti SC','SimSun','Noto Serif CJK SC','Microsoft YaHei UI','Noto Sans CJK SC'"

CONTROLS = f"""
QWidget {{ color:{INK}; font-family:{UI_FONT}; font-size:13px; }}
QDialog {{ background:{PAPER}; }}
QLabel#dialogTitle {{ font-family:{TITLE_FONT}; font-size:24px; font-weight:600; }}
QLabel#muted {{ color:{MUTED}; font-size:11px; }}
QPushButton {{ background:{TINT}; border:1px solid {LINE}; border-radius:7px; padding:5px 9px; }}
QPushButton:hover {{ background:#e7e0d7; }}
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{ border:1px solid {ACCENT}; }}
QPushButton:disabled {{ color:#766e64; background:#f0ede8; border-color:#e7e1d8; }}
QPushButton#primary {{ background:{ACCENT}; color:#fffdf9; font-weight:650; border-color:{ACCENT}; }}
QPushButton#primary:hover {{ background:{ACCENT_HOVER}; border-color:{ACCENT_HOVER}; }}
QPushButton#primary:focus {{ border-color:#61301f; }}
QPushButton#primary:disabled {{ background:#f0ede8; color:#766e64; border-color:#e7e1d8; }}
QPushButton#quiet {{ background:transparent; color:{MUTED}; border:1px solid transparent; padding:4px 6px; }}
QPushButton#quiet:hover {{ background:{TINT}; }}
QPushButton#quiet:focus {{ border-color:{ACCENT}; }}
QPushButton#quiet:disabled {{ color:#8f877b; background:transparent; }}
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background:{SURFACE};
 border:1px solid {LINE}; padding:5px 8px; border-radius:7px;
 selection-background-color:#e8c9b8; selection-color:{INK}; }}
QScrollBar:vertical {{ background:transparent; width:7px; }}
QScrollBar::handle:vertical {{ background:#b9afa1; border-radius:3px; min-height:22px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
QMenu {{ background:{SURFACE}; border:1px solid {LINE}; padding:5px; }}
QMenu::item {{ padding:6px 15px; }}
QMenu::item:selected {{ background:{ACCENT_SOFT}; color:#74351f; }}
QMenu::separator {{ height:1px; background:{LINE}; margin:3px 6px; }}
"""

DIALOG = CONTROLS + f"""
QTabWidget::pane {{ border:1px solid {LINE}; border-radius:9px; background:{SURFACE}; }}
QTabBar::tab {{ background:{TINT}; padding:8px 16px; color:{MUTED}; border:1px solid {TINT}; }}
QTabBar::tab:selected {{ background:{SURFACE}; color:{ACCENT}; border-color:{LINE}; font-weight:650; }}
QComboBox QAbstractItemView {{ background:{SURFACE}; color:{INK}; selection-background-color:{ACCENT_SOFT}; selection-color:{INK}; }}
"""
