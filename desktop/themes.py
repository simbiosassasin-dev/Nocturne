"""Палитры Nocturne и генератор QSS для нативного десктопного окна."""
from core.themes import THEMES, RUNES, theme


def qss(theme_id):
    t = theme(theme_id)
    return f"""
QWidget {{
    background: {t['ink']};
    color: {t['bone']};
    font-family: 'JetBrains Mono', 'Fira Code', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: {t['blood']};
    selection-color: {t['bone']};
}}
QFrame#sidebar, QFrame#header, QFrame#playerbar {{
    background: {t['panel']};
    border: none;
}}
QFrame#sidebar {{ border-right: 1px solid {t['glow']}; }}
QFrame#header {{ border-bottom: 1px solid {t['glow']}; }}
QFrame#playerbar {{ border-top: 1px solid {t['glow']}; }}
QFrame#card {{
    background: {t['panel']};
    border: 1px solid {t['glow']};
    border-radius: 10px;
}}
QFrame#cardHi {{
    background: {t['panel2']};
    border: 1px solid {t['gold']};
    border-radius: 10px;
}}
QLabel#brand {{ color: {t['gold']}; font-size: 20px; font-weight: 700; letter-spacing: 3px; }}
QLabel#brandSub {{ color: {t['ash']}; font-size: 10px; letter-spacing: 1px; }}
QLabel#section {{ color: {t['gold']}; font-size: 18px; font-weight: 700; letter-spacing: 1px; }}
QLabel#muted {{ color: {t['ash']}; font-size: 12px; }}
QLabel#gold {{ color: {t['gold']}; }}
QLabel#title {{ color: {t['bone']}; font-size: 14px; font-weight: 600; }}
QLabel#big {{ color: {t['gold']}; font-size: 26px; font-weight: 700; }}
QPushButton {{
    background: {t['panel2']};
    color: {t['bone']};
    border: 1px solid {t['glow']};
    border-radius: 8px;
    padding: 8px 14px;
    min-height: 20px;
}}
QPushButton:hover {{ border-color: {t['gold']}; background: {t['glow']}; }}
QPushButton:pressed {{ background: {t['blood']}; }}
QPushButton:disabled {{ color: {t['ash']}; border-color: {t['panel2']}; }}
QPushButton#nav {{
    background: transparent; border: 1px solid transparent;
    text-align: left; padding: 10px 14px; font-size: 13px;
}}
QPushButton#nav:hover {{ background: {t['panel2']}; border-color: {t['glow']}; }}
QPushButton#navActive {{
    background: {t['glow']}; border: 1px solid {t['gold']};
    color: {t['gold']}; text-align: left; padding: 10px 14px; font-size: 13px; font-weight: 600;
}}
QPushButton#primary {{
    background: {t['blood']}; border: 1px solid {t['gold']}; color: {t['bone']}; font-weight: 600;
}}
QPushButton#primary:hover {{ background: {t['gold']}; color: {t['ink']}; }}
QPushButton#play {{ background: {t['blood']}; border: 1px solid {t['gold']}; color: {t['bone']}; font-size: 16px; }}
QPushButton#icon {{
    background: transparent; border: 1px solid {t['glow']}; border-radius: 8px;
    padding: 6px 10px; min-width: 32px;
}}
QLineEdit {{
    background: {t['panel2']}; color: {t['bone']};
    border: 1px solid {t['glow']}; border-radius: 8px;
    padding: 8px 12px; selection-background-color: {t['blood']};
}}
QLineEdit:focus {{ border-color: {t['gold']}; }}
QTableWidget, QListWidget, QTreeWidget {{
    background: {t['panel']}; color: {t['bone']};
    border: 1px solid {t['glow']}; border-radius: 10px;
    gridline-color: {t['glow']}; outline: 0;
}}
QTableWidget::item, QListWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {t['glow']}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {t['glow']}; color: {t['bone']}; }}
QHeaderView::section {{
    background: {t['panel2']}; color: {t['gold']};
    border: none; border-bottom: 1px solid {t['glow']};
    padding: 8px; font-weight: 600;
}}
QScrollBar:vertical {{ background: {t['ink']}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['glow']}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {t['gold']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {t['ink']}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {t['glow']}; border-radius: 5px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QSlider::groove:horizontal {{
    background: {t['panel2']}; height: 5px; border-radius: 3px;
}}
QSlider::sub-page:horizontal {{ background: {t['gold']}; border-radius: 3px; }}
QSlider::add-page:horizontal {{ background: {t['panel2']}; border-radius: 3px; }}
QSlider::handle:horizontal {{
    background: {t['gold']}; border: 1px solid {t['ink']};
    width: 13px; height: 13px; margin: -4px 0; border-radius: 7px;
}}
QProgressBar {{
    background: {t['panel2']}; border: 1px solid {t['glow']};
    border-radius: 5px; height: 8px; text-align: center;
}}
QProgressBar::chunk {{ background: {t['blood']}; border-radius: 5px; }}
QToolTip {{ background: {t['panel2']}; color: {t['bone']}; border: 1px solid {t['gold']}; padding: 4px; }}
"""
