"""Dynamic Theme Engine for Chameleon Installer.

Supports:
  - imagineos_purple : ImagineOS signature dark-purple theme (default on ImagineOS)
  - system           : Dynamically matches the running desktop's Qt/KDE/GTK palette (dark or light!)
  - midnight_slate   : Neutral dark macOS App Store slate theme
  - clean_light      : Crisp light macOS App Store theme
"""
from __future__ import annotations

import re

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

THEME_LABELS = {
    "imagineos_purple": "ImagineOS Purple (Default)",
    "system": "Match Running System Theme",
    "midnight_slate": "Midnight Slate (Neutral Dark)",
    "clean_light": "Clean Light",
}

UI_SCALE_LABELS = {
    "auto": "Auto (Fit Screen Resolution)",
    "0.75": "Ultra Compact (75% — 11\" Laptops / 720p)",
    "0.80": "Compact (80% — 11\"–13\" MacBook Air / Netbooks)",
    "0.90": "Small (90% — 13\"–14\" Laptops / 900p)",
    "1.00": "Standard (100%)",
    "1.15": "Large (115%)",
}


def compute_ui_scale(
    screen_w: int,
    screen_h: int,
    window_w: int | None = None,
    window_h: int | None = None,
    pref: str = "auto",
) -> float:
    """Compute effective UI scale factor (0.75..1.25) from user preference or display size.

    Tuned so 11" MacBook Air (1366x768), 13" MacBook Air (1440x900), Steam Deck (1280x800),
    and ARM Chromebooks breathe comfortably without cramped text, oversized icons, or clipping.
    """
    p = str(pref or "auto").strip().lower()
    if p != "auto":
        try:
            val = float(p)
            return max(0.75, min(1.25, val))
        except ValueError:
            pass
    eff_w = window_w if (window_w and window_w > 0) else screen_w
    eff_h = window_h if (window_h and window_h > 0) else screen_h
    small_screen = (screen_w > 0 and screen_w <= 1480) or (screen_h > 0 and screen_h <= 900)
    if small_screen:
        if eff_w <= 960 or eff_h <= 620:
            return 0.76
        if eff_w <= 1280 or eff_h <= 768:
            return 0.82
        return 0.88
    # Larger desktop monitors (1080p+): stay 100% by default, scale smoothly only if user shrinks the window
    if eff_w <= 960 or eff_h <= 620:
        return 0.78
    if eff_w <= 1160 or eff_h <= 700:
        return 0.88
    return 1.00


def scale_qss_fonts(qss: str, scale: float) -> str:
    """Proportionally scale font-size, padding, and pill/chip control heights in a QSS stylesheet."""
    if abs(scale - 1.0) < 0.01:
        return qss

    def _sub_pt(m: re.Match) -> str:
        val = float(m.group(1))
        scaled = max(6.8, round(val * scale, 1))
        return f"font-size: {scaled:g}pt"

    out = re.sub(r"font-size:\s*([0-9]+(?:\.[0-9]+)?)pt", _sub_pt, qss)
    if scale < 0.95:
        def _sub_pad2(m: re.Match) -> str:
            v1 = max(2, int(round(int(m.group(1)) * scale)))
            v2 = max(4, int(round(int(m.group(2)) * scale)))
            return f"padding: {v1}px {v2}px"

        def _sub_pad1(m: re.Match) -> str:
            v = max(3, int(round(int(m.group(1)) * scale)))
            return f"padding: {v}px;"

        def _sub_dim(m: re.Match) -> str:
            prop = m.group(1)
            val = int(m.group(2))
            if val < 16:
                return m.group(0)
            scaled = max(16, int(round(val * scale)))
            return f"{prop}: {scaled}px"

        out = re.sub(r"padding:\s*(\d+)px\s+(\d+)px", _sub_pad2, out)
        out = re.sub(r"padding:\s*(\d+)px;", _sub_pad1, out)
        out = re.sub(r"\b(min-width|min-height|max-height):\s*(\d+)px", _sub_dim, out)
    return out


def _hex(c: QColor) -> str:
    return c.name(QColor.NameFormat.HexRgb)


def _blend(c1: QColor, c2: QColor, ratio: float) -> QColor:
    r = int(c1.red() * (1 - ratio) + c2.red() * ratio)
    g = int(c1.green() * (1 - ratio) + c2.green() * ratio)
    b = int(c1.blue() * (1 - ratio) + c2.blue() * ratio)
    return QColor(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def _tokens_for_preset(mode: str, app: QApplication | None = None) -> dict[str, str]:
    if mode == "midnight_slate":
        return {
            "is_light": "0",
            "bg": "#0f1117",
            "sidebar": "#151822",
            "sidebar_border": "#272d3d",
            "card": "#181c27",
            "card_hover": "#202636",
            "card_border": "#2a3145",
            "input": "#1d2230",
            "input_border": "#333c54",
            "text": "#e6edf3",
            "text_bright": "#ffffff",
            "text_muted": "#9aa4b8",
            "accent": "#3b82f6",
            "accent_hover": "#2563eb",
            "accent_soft": "#172554",
            "accent_fg": "#bfdbfe",
            "hero_start": "#0f172a",
            "hero_mid": "#1d4ed8",
            "hero_end": "#0f766e",
            "console_bg": "#0a0c10",
            "console_fg": "#93c5fd",
            "scroll_handle": "#343d54",
        }

    if mode == "clean_light":
        return {
            "is_light": "1",
            "bg": "#f5f5f7",
            "sidebar": "#ececf0",
            "sidebar_border": "#d6d6de",
            "card": "#ffffff",
            "card_hover": "#f8f7fc",
            "card_border": "#dcdce5",
            "input": "#ffffff",
            "input_border": "#c9c9d6",
            "text": "#1d1d1f",
            "text_bright": "#0f0f12",
            "text_muted": "#5c5c6e",
            "accent": "#7c3aed",
            "accent_hover": "#6d28d9",
            "accent_soft": "#ede9fe",
            "accent_fg": "#5b21b6",
            "hero_start": "#4c1d95",
            "hero_mid": "#6d28d9",
            "hero_end": "#0e7490",
            "console_bg": "#18181f",
            "console_fg": "#d8b4fe",
            "scroll_handle": "#b8b8c8",
        }

    if mode == "system" and app is not None:
        pal = app.palette()
        win_c = pal.color(QPalette.ColorRole.Window)
        base_c = pal.color(QPalette.ColorRole.Base)
        btn_c = pal.color(QPalette.ColorRole.Button)
        txt_c = pal.color(QPalette.ColorRole.WindowText)
        hi_c = pal.color(QPalette.ColorRole.Highlight)
        if not hi_c.isValid() or hi_c.saturation() < 20:
            hi_c = QColor("#3b82f6")
        is_light = win_c.lightness() > 128

        if is_light:
            bg = win_c
            sidebar = _blend(win_c, QColor("#000000"), 0.05)
            card = base_c if base_c.lightness() >= win_c.lightness() else QColor("#ffffff")
            card_hover = _blend(card, hi_c, 0.06)
            border = _blend(win_c, QColor("#000000"), 0.16)
            muted = _blend(txt_c, bg, 0.40)
            accent_soft = _blend(hi_c, QColor("#ffffff"), 0.84)
            accent_fg = hi_c.darker(135)
            hero_start = hi_c.darker(150)
            hero_mid = hi_c
            hero_end = _blend(hi_c, QColor("#0e7490"), 0.45)
        else:
            bg = win_c
            sidebar = _blend(win_c, QColor("#ffffff"), 0.04)
            card = _blend(base_c, win_c, 0.35) if base_c.lightness() > win_c.lightness() else _blend(win_c, QColor("#ffffff"), 0.06)
            card_hover = _blend(card, hi_c, 0.14)
            border = _blend(card, QColor("#ffffff"), 0.14)
            muted = _blend(txt_c, bg, 0.35)
            accent_soft = _blend(hi_c, bg, 0.72)
            accent_fg = _blend(hi_c, QColor("#ffffff"), 0.65)
            hero_start = _blend(hi_c.darker(220), bg, 0.3)
            hero_mid = hi_c.darker(130)
            hero_end = _blend(hi_c, QColor("#0f766e"), 0.55)

        return {
            "is_light": "1" if is_light else "0",
            "bg": _hex(bg),
            "sidebar": _hex(sidebar),
            "sidebar_border": _hex(border),
            "card": _hex(card),
            "card_hover": _hex(card_hover),
            "card_border": _hex(border),
            "input": _hex(btn_c if not is_light else base_c),
            "input_border": _hex(_blend(border, hi_c, 0.25)),
            "text": _hex(txt_c),
            "text_bright": "#0f0f12" if is_light else "#ffffff",
            "text_muted": _hex(muted),
            "accent": _hex(hi_c),
            "accent_hover": _hex(hi_c.lighter(115) if not is_light else hi_c.darker(115)),
            "accent_soft": _hex(accent_soft),
            "accent_fg": _hex(accent_fg),
            "hero_start": _hex(hero_start),
            "hero_mid": _hex(hero_mid),
            "hero_end": _hex(hero_end),
            "console_bg": "#14141a",
            "console_fg": _hex(_blend(hi_c, QColor("#ffffff"), 0.55)),
            "scroll_handle": _hex(_blend(border, txt_c, 0.22)),
        }

    # Default: ImagineOS Signature Purple
    return {
        "is_light": "0",
        "bg": "#11101d",
        "sidebar": "#171526",
        "sidebar_border": "#2b2744",
        "card": "#19172a",
        "card_hover": "#201d36",
        "card_border": "#2b2744",
        "input": "#1e1b30",
        "input_border": "#3c3561",
        "text": "#e4e2f5",
        "text_bright": "#f8f5ff",
        "text_muted": "#a6adc8",
        "accent": "#7c3aed",
        "accent_hover": "#9333ea",
        "accent_soft": "#2d1e57",
        "accent_fg": "#e9d5ff",
        "hero_start": "#261447",
        "hero_mid": "#4c1d95",
        "hero_end": "#164e63",
        "console_bg": "#0d0c17",
        "console_fg": "#d8b4fe",
        "scroll_handle": "#3b3561",
    }


def build_theme_stylesheet(
    mode: str = "imagineos_purple",
    app: QApplication | None = None,
    scale: float = 1.0,
) -> tuple[str, dict[str, str]]:
    t = _tokens_for_preset(mode, app=app)
    is_light = t["is_light"] == "1"
    inst_bg = "#dcfce7" if is_light else "#103b31"
    inst_fg = "#166534" if is_light else "#a7f3d0"
    inst_bd = "#16a34a" if is_light else "#34d399"
    dng_bg = "#fee2e2" if is_light else "#451a24"
    dng_fg = "#991b1b" if is_light else "#fecdd3"
    comm_bg = "#fef3c7" if is_light else "#1d1a2e"
    comm_fg = "#92400e" if is_light else "#fde68a"
    comm_chk_bg = "#d97706" if is_light else "#78350f"
    comm_chk_fg = "#ffffff" if is_light else "#fef3c7"

    qss = f"""
QMainWindow, QDialog {{
    background-color: {t['bg']};
    color: {t['text']};
    font-family: "Inter", "Noto Sans", "SF Pro Display", "Cantarell", sans-serif;
    font-size: 10pt;
}}
QLabel, QCheckBox {{
    color: {t['text']};
    background: transparent;
}}
QWidget#Sidebar {{
    background-color: {t['sidebar']};
    border-right: 1px solid {t['sidebar_border']};
}}
QLineEdit#SidebarSearch {{
    background-color: {t['input']};
    border: 1px solid {t['input_border']};
    border-radius: 10px;
    padding: 7px 12px;
    color: {t['text_bright']};
    font-size: 9.5pt;
    selection-background-color: {t['accent']};
}}
QLineEdit#SidebarSearch:focus {{
    border: 1px solid {t['accent']};
}}
QLineEdit {{
    background-color: {t['input']};
    border: 1px solid {t['input_border']};
    border-radius: 8px;
    padding: 7px 11px;
    color: {t['text_bright']};
    selection-background-color: {t['accent']};
}}
QLineEdit:focus {{
    border: 1px solid {t['accent']};
}}
QPushButton {{
    background-color: {t['input']};
    border: 1px solid {t['input_border']};
    border-radius: 8px;
    padding: 6px 14px;
    color: {t['text']};
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {t['card_hover']};
    border-color: {t['accent']};
    color: {t['text_bright']};
}}
QPushButton:disabled {{
    background-color: {t['sidebar']};
    border-color: {t['card_border']};
    color: {t['text_muted']};
}}
QPushButton[primary="true"] {{
    background-color: {t['accent']};
    border-color: {t['accent']};
    color: #ffffff;
}}
QPushButton[primary="true"]:hover {{
    background-color: {t['accent_hover']};
}}
QPushButton[danger="true"] {{
    background-color: {dng_bg};
    border-color: #be123c;
    color: {dng_fg};
}}
QPushButton[danger="true"]:hover {{
    background-color: #be123c;
    color: #ffffff;
}}
QPushButton[pill="get"] {{
    background-color: {t['accent_soft']};
    border: 1px solid {t['accent']};
    border-radius: 13px;
    padding: 3px 15px;
    color: {t['accent_fg']};
    font-size: 8.8pt;
    font-weight: 700;
    min-width: 68px;
    min-height: 26px;
    max-height: 26px;
}}
QPushButton[pill="get"]:hover {{
    background-color: {t['accent']};
    border-color: {t['accent_hover']};
    color: #ffffff;
}}
QPushButton[pill="installed"] {{
    background-color: {inst_bg};
    border: 1px solid {inst_bd};
    border-radius: 13px;
    padding: 3px 13px;
    color: {inst_fg};
    font-size: 8.4pt;
    font-weight: 700;
    min-width: 72px;
    min-height: 26px;
    max-height: 26px;
}}
QPushButton[pill="installed"]:hover {{
    background-color: #059669;
    color: #ffffff;
}}
QPushButton[chip="true"] {{
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    font-size: 8.8pt;
    background-color: {t['card']};
    border: 1px solid {t['card_border']};
    color: {t['text_muted']};
}}
QPushButton[chip="true"][checked="true"] {{
    background-color: {t['accent']};
    border-color: {t['accent_hover']};
    color: #ffffff;
}}
QPushButton[chip="community"] {{
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    font-size: 8.8pt;
    background-color: {comm_bg};
    border: 1px solid #d97706;
    color: {comm_fg};
}}
QPushButton[chip="community"][checked="true"] {{
    background-color: {comm_chk_bg};
    border-color: #f59e0b;
    color: {comm_chk_fg};
}}
QPushButton[hero="true"] {{
    background-color: rgba(17, 16, 29, 0.52);
    border: 1px solid rgba(255, 255, 255, 0.42);
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    color: #ffffff;
    font-size: 8.6pt;
    font-weight: 600;
}}
QPushButton[hero="true"]:hover {{
    background-color: {t['accent']};
    border-color: #ffffff;
}}
QPushButton[nav="true"] {{
    text-align: left;
    padding: 8px 12px;
    border: none;
    border-radius: 9px;
    color: {t['text']};
    background: transparent;
    font-size: 9.8pt;
    font-weight: 600;
}}
QPushButton[nav="true"]:hover {{
    background-color: {t['card_hover']};
    color: {t['text_bright']};
}}
QPushButton[nav="true"][active="true"] {{
    background-color: {t['accent']};
    color: #ffffff;
}}
QFrame#StoreTile {{
    background-color: {t['card']};
    border: 1px solid {t['card_border']};
    border-radius: 14px;
}}
QFrame#StoreTile:hover {{
    background-color: {t['card_hover']};
    border-color: {t['accent']};
}}
QFrame#HeroBanner {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {t['hero_start']}, stop:0.55 {t['hero_mid']}, stop:1 {t['hero_end']});
    border: 1px solid {t['accent']};
    border-radius: 16px;
}}
QFrame#DetailCard, QFrame#AppCard {{
    background-color: {t['card']};
    border: 1px solid {t['card_border']};
    border-radius: 14px;
}}
QFrame#SysCard {{
    background-color: {t['bg']};
    border: 1px solid {t['card_border']};
    border-radius: 10px;
    padding: 8px;
}}
QWidget#ScrollCanvas {{
    background-color: {t['bg']};
}}
QScrollArea {{
    border: none;
    background-color: {t['bg']};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px 2px 4px 0px;
}}
QScrollBar::handle:vertical {{
    background: {t['scroll_handle']};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t['accent']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 0px 4px 2px 4px;
}}
QScrollBar::handle:horizontal {{
    background: {t['scroll_handle']};
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0px;
}}
QTableWidget {{
    background-color: {t['card']};
    alternate-background-color: {t['card_hover']};
    border: 1px solid {t['card_border']};
    border-radius: 10px;
    gridline-color: {t['card_border']};
    color: {t['text']};
    selection-background-color: {t['accent']};
}}
QHeaderView::section {{
    background-color: {t['sidebar']};
    color: {t['text_bright']};
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {t['card_border']};
    font-weight: 700;
}}
QPlainTextEdit {{
    background-color: {t['console_bg']};
    border: 1px solid {t['card_border']};
    border-radius: 8px;
    color: {t['console_fg']};
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 9pt;
}}
QProgressBar {{
    background-color: {t['input']};
    border: 1px solid {t['input_border']};
    border-radius: 6px;
    text-align: center;
    color: {t['text_bright']};
    height: 15px;
}}
QProgressBar::chunk {{
    background-color: {t['accent']};
    border-radius: 5px;
}}
QComboBox {{
    background-color: {t['input']};
    border: 1px solid {t['input_border']};
    border-radius: 7px;
    padding: 5px 10px;
    color: {t['text_bright']};
}}
"""
    return scale_qss_fonts(qss, scale), t
