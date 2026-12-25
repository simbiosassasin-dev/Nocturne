"""Общие палитры Nocturne (для ПК и мобильного приложения)."""

THEMES = {
    "gothic": {
        "name": "Готика", "desc": "Тёмный бордовый с золотом",
        "ink": "#120D10", "panel": "#1D1418", "panel2": "#27181D",
        "gold": "#D4B06A", "blood": "#A63A4A", "bone": "#EADFD8",
        "ash": "#A79A9D", "glow": "#5A2430",
    },
    "cathedral": {
        "name": "Собор", "desc": "Холодный стальной собор",
        "ink": "#0D1118", "panel": "#151B24", "panel2": "#1C2532",
        "gold": "#C9D6E5", "blood": "#3E5C7A", "bone": "#E8EEF5",
        "ash": "#9AA8B8", "glow": "#24344A",
    },
    "velvet": {
        "name": "Бархат", "desc": "Фиолетовый бархат",
        "ink": "#140D18", "panel": "#1E1526", "panel2": "#2A1C35",
        "gold": "#D7B8FF", "blood": "#7A3E8E", "bone": "#F1EAF8",
        "ash": "#B4A3C2", "glow": "#432456",
    },
    "emerald": {
        "name": "Изумруд", "desc": "Глубокий изумруд",
        "ink": "#0D1411", "panel": "#15201A", "panel2": "#1D2B23",
        "gold": "#BFD8A0", "blood": "#3F7A5A", "bone": "#EAF2E6",
        "ash": "#9FB3A5", "glow": "#234235",
    },
}

RUNES = ["✦", "✧", "☽", "☾", "♜", "⚜", "✠", "❖", "⛧", "ᛟ"]


def hex_to_int(color, alpha=255):
    c = (color or "#000000").lstrip("#")
    if len(c) != 6:
        c = "000000"
    return int(c[0:2], 16) << 24 | int(c[2:4], 16) << 16 | int(c[4:6], 16) << 8 | (alpha & 0xFF)


def theme(theme_id):
    return THEMES.get(theme_id) or THEMES["gothic"]
