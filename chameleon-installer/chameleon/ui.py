"""Chameleon Installer — macOS App Store-inspired Unified PyQt6 Software & Update Center.

Retains ImagineOS / Chameleon's dark-purple theme while presenting a clean, source-agnostic
storefront with real icons, popularity/star ratings, download counts, screenshots, and clear
format pills across openSUSE (RPM + OPI), Arch/CachyOS (Pacman + AUR/yay), Flatpak, and AppImages.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .appimage_engine import (
    adopt_local_appimage,
    cleanup_duplicate_appimages,
    discover_system_appimages,
    find_duplicate_appimages,
    format_bytes,
    load_am_catalog,
    load_appimagehub_catalog,
    resolve_untracked_appimages,
    scan_appimage_directory,
    set_appimage_source,
)
from .auth_session import AUTH_SESSION
from .backup_migration import (
    MIGRATION_CAVEATS,
    BackupOptions,
    ImportOptions,
    collect_migration_inventory,
    export_migration_bundle,
    import_migration_bundle,
    inspect_migration_bundle,
)
from .default_manager import (
    get_default_manager_status,
    launch_imagineos_cockpit,
    launch_tray_daemon,
    set_chameleon_as_default_package_manager,
    set_replace_native_updater,
    set_tray_autostart,
    swap_myrlyn_bazaar_shortcuts_to_chameleon,
)
from .nix_backend import detect_nix_status, get_nix_install_options
from .pwa_backend import detect_pwa_backends, suppress_sponsorblock_in_existing_pwas
from .snap_backend import detect_snap_status, get_snap_install_options, should_show_snaps
from .repo_catalog import (
    CatalogRepoEntry,
    get_curated_repo_catalog,
    load_enabled_nix_sources,
    sync_nix_sources_to_registry,
)
from .self_update import (
    SelfUpdateInfo,
    check_chameleon_self_update,
    consume_immutable_update_notice,
    consume_silent_update_notice,
    perform_chameleon_self_update,
    prune_superseded_user_overlay,
)
from .single_instance import SingleInstanceGuard
from .shortcut_labels import (
    BrokenShortcutInfo,
    DuplicateShortcutGroup,
    ShortcutCandidate,
    apply_shortcut_labels,
    cleanup_duplicate_shortcuts,
    prune_orphaned_flatpak_overrides,
    restore_shortcut_labels,
    scan_broken_shortcuts,
    scan_duplicate_shortcuts,
    scan_shortcuts_for_labeling,
)
from .backends import (
    CORE_PROTECTED_REPOS,
    add_repository,
    apply_selected_updates,
    check_all_updates,
    enrich_item_detail,
    execute_app_action,
    execute_dependency_resolution,
    launch_installed_app,
    list_flatpak_remotes,
    list_installed_appimages,
    list_installed_flatpaks,
    list_installed_native,
    list_native_repos,
    load_storefront_section,
    preflight_check_install,
    remove_repository,
    terminate_process_tree,
    unified_search,
)
from .dep_resolver import DependencyCheckResult, DependencyResolutionOption, build_conflict_resolution_result
from .help_content import HELP_SECTIONS, get_active_distro_help_tip
from .metadata import fetch_cached_image, star_string
from .security_cve import (
    SystemSecurityAudit,
    fetch_current_distro_news,
    scan_installed_security_advisories,
)
from .models import (
    AppItem,
    UpdateItem,
    append_log_file,
    get_distro_info,
    get_edition_summary,
    get_source_badge,
    is_immutable_system,
    load_config,
    save_config,
)
from .themes import THEME_LABELS, UI_SCALE_LABELS, build_theme_stylesheet, compute_ui_scale


def _sp(pt: float, scale: float) -> str:
    """Return a cleanly scaled Qt font-size string like '8.8pt'."""
    return f"{max(6.8, round(pt * scale, 1)):g}pt"


def _px(val: int, scale: float, lo: int = 1) -> int:
    """Return a cleanly scaled pixel dimension."""
    return max(lo, int(round(val * scale)))


def _clamp_dialog_size(dlg: QDialog, pref_w: int, pref_h: int, min_w: int = 420, min_h: int = 300) -> None:
    """Clamp a modal dialog cleanly within the active display's available geometry."""
    app = QApplication.instance()
    scr = app.primaryScreen() if app is not None else None
    if scr is not None:
        ag = scr.availableGeometry()
        w = min(pref_w, max(min_w, int(ag.width() * 0.90)))
        h = min(pref_h, max(min_h, int(ag.height() * 0.88)))
        dlg.setMinimumSize(min(min_w, w), min(min_h, h))
        dlg.resize(w, h)
    else:
        dlg.setMinimumSize(min_w, min_h)
        dlg.resize(pref_w, pref_h)

STYLESHEET = """
QMainWindow, QDialog {
    background-color: #11101d;
    color: #e4e2f5;
    font-family: "Inter", "Noto Sans", "SF Pro Display", "Cantarell", sans-serif;
    font-size: 10pt;
}
QWidget#Sidebar {
    background-color: #171526;
    border-right: 1px solid #2b2744;
}
QLineEdit#SidebarSearch {
    background-color: #211e36;
    border: 1px solid #39335c;
    border-radius: 10px;
    padding: 7px 12px;
    color: #f5f3ff;
    font-size: 9.5pt;
    selection-background-color: #7c3aed;
}
QLineEdit#SidebarSearch:focus {
    border: 1px solid #c084fc;
    background-color: #262240;
}
QLineEdit {
    background-color: #1e1b30;
    border: 1px solid #3c3561;
    border-radius: 8px;
    padding: 7px 11px;
    color: #f5f3ff;
    selection-background-color: #7c3aed;
}
QLineEdit:focus {
    border: 1px solid #c084fc;
}
QPushButton {
    background-color: #262240;
    border: 1px solid #443b70;
    border-radius: 8px;
    padding: 6px 14px;
    color: #e9d5ff;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #352d5c;
    border-color: #9333ea;
    color: #ffffff;
}
QPushButton:disabled {
    background-color: #1b192b;
    border-color: #2a2740;
    color: #6c7086;
}
QPushButton[primary="true"] {
    background-color: #7c3aed;
    border-color: #9333ea;
    color: #ffffff;
}
QPushButton[primary="true"]:hover {
    background-color: #9333ea;
}
QPushButton[danger="true"] {
    background-color: #451a24;
    border-color: #be123c;
    color: #fecdd3;
}
QPushButton[danger="true"]:hover {
    background-color: #881337;
    color: #ffffff;
}
QPushButton[pill="get"] {
    background-color: #2d1e57;
    border: 1px solid #8b5cf6;
    border-radius: 13px;
    padding: 3px 15px;
    color: #e9d5ff;
    font-size: 8.8pt;
    font-weight: 700;
    min-width: 68px;
    min-height: 26px;
    max-height: 26px;
}
QPushButton[pill="get"]:hover {
    background-color: #7c3aed;
    border-color: #c084fc;
    color: #ffffff;
}
QPushButton[pill="installed"] {
    background-color: #103b31;
    border: 1px solid #34d399;
    border-radius: 13px;
    padding: 3px 13px;
    color: #a7f3d0;
    font-size: 8.4pt;
    font-weight: 700;
    min-width: 72px;
    min-height: 26px;
    max-height: 26px;
}
QPushButton[pill="installed"]:hover {
    background-color: #059669;
    color: #ffffff;
}
QPushButton[chip="true"] {
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    font-size: 8.8pt;
    background-color: #1d1a2e;
    border: 1px solid #383259;
    color: #b4b2cc;
}
QPushButton[chip="true"][checked="true"] {
    background-color: #6d28d9;
    border-color: #c084fc;
    color: #ffffff;
}
QPushButton[chip="community"] {
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    font-size: 8.8pt;
    background-color: #1d1a2e;
    border: 1px solid #593b1a;
    color: #fde68a;
}
QPushButton[chip="community"][checked="true"] {
    background-color: #78350f;
    border-color: #f59e0b;
    color: #fef3c7;
}
QPushButton[hero="true"] {
    background-color: rgba(17, 16, 29, 0.52);
    border: 1px solid rgba(221, 214, 254, 0.42);
    border-radius: 12px;
    padding: 3px 13px;
    min-height: 24px;
    max-height: 24px;
    color: #ffffff;
    font-size: 8.6pt;
    font-weight: 600;
}
QPushButton[hero="true"]:hover {
    background-color: rgba(124, 58, 237, 0.72);
    border-color: #e9d5ff;
}
QFrame#StoreTile {
    background-color: #19172a;
    border: 1px solid #2b2744;
    border-radius: 14px;
}
QFrame#StoreTile:hover {
    background-color: #201d36;
    border-color: #7c3aed;
}
QFrame#HeroBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #261447, stop:0.55 #4c1d95, stop:1 #164e63);
    border: 1px solid #8b5cf6;
    border-radius: 16px;
}
QFrame#DetailCard, QFrame#AppCard {
    background-color: #19172a;
    border: 1px solid #2e2a48;
    border-radius: 14px;
}
QWidget#ScrollCanvas {
    background-color: #11101d;
}
QScrollArea {
    border: none;
    background-color: #11101d;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 2px 4px 0px;
}
QScrollBar::handle:vertical {
    background: #3b3561;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #7c3aed;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 0px 4px 2px 4px;
}
QScrollBar::handle:horizontal {
    background: #3b3561;
    border-radius: 4px;
    min-width: 30px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
    width: 0px;
}
QTableWidget {
    background-color: #181628;
    alternate-background-color: #1e1b31;
    border: 1px solid #302c4d;
    border-radius: 10px;
    gridline-color: #292542;
    color: #e4e2f5;
    selection-background-color: #4c1d95;
}
QHeaderView::section {
    background-color: #211d38;
    color: #e9d5ff;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #43376e;
    font-weight: 700;
}
QPlainTextEdit {
    background-color: #0d0c17;
    border: 1px solid #302c4d;
    border-radius: 8px;
    color: #d8b4fe;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 9pt;
}
QProgressBar {
    background-color: #1e1b30;
    border: 1px solid #43376e;
    border-radius: 6px;
    text-align: center;
    color: #ffffff;
    height: 15px;
}
QProgressBar::chunk {
    background-color: #7c3aed;
    border-radius: 5px;
}
QComboBox {
    background-color: #1e1b30;
    border: 1px solid #43376e;
    border-radius: 7px;
    padding: 5px 10px;
    color: #f3e8ff;
}
"""


def find_app_icon() -> QIcon:
    candidates = [
        Path("/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"),
        Path("/usr/share/pixmaps/chameleon-installer.svg"),
        Path(__file__).resolve().parent.parent / "assets" / "chameleon-installer.svg",
    ]
    for p in candidates:
        if p.is_file():
            return QIcon(str(p))
    return QIcon.fromTheme("system-software-install")


def make_squircle_pixmap(src: QPixmap, size: int, radius: int) -> QPixmap:
    return make_rounded_rect_pixmap(src, size, size, radius)


def make_rounded_rect_pixmap(src: QPixmap, width: int, height: int, radius: int) -> QPixmap:
    out = QPixmap(width, height)
    out.fill(Qt.GlobalColor.transparent)
    scaled = src.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    painter.setClipPath(path)
    x = (width - scaled.width()) // 2
    y = (height - scaled.height()) // 2
    painter.drawPixmap(x, y, scaled)
    painter.end()
    return out


def make_monogram_pixmap(name: str, source_type: str, size: int = 52, radius: int = 12) -> QPixmap:
    palettes = {
        "flatpak": ("#0f766e", "#2dd4bf"),
        "appimage": ("#6d28d9", "#c084fc"),
        "rpm": ("#1d4ed8", "#38bdf8"),
        "pacman": ("#1d4ed8", "#38bdf8"),
        "aur": ("#b45309", "#f59e0b"),
        "opi": ("#b45309", "#f59e0b"),
    }
    c1, c2 = palettes.get(source_type, ("#5b21b6", "#a855f7"))
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    painter.fillPath(path, QBrush(grad))
    painter.setPen(QColor("#ffffff"))
    f = QFont("Inter", max(12, int(size * 0.36)), QFont.Weight.Bold)
    painter.setFont(f)
    letter = (name.strip()[:1] or "A").upper()
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, letter)
    painter.end()
    return out


def resolve_initial_pixmap(item: AppItem, size: int = 52, radius: int = 12) -> QPixmap:
    # 0. Direct local icon file path (e.g., extracted AppImage .DirIcon or GearLever .icons!)
    if item.icon_name and "/" in item.icon_name:
        p = Path(item.icon_name)
        if p.is_file():
            pm = QPixmap(str(p))
            if not pm.isNull():
                return make_squircle_pixmap(pm, size, radius)
    # 1. Check local icon theme (instant for installed/native KDE/GTK apps!)
    for cand in (item.icon_name, item.name.lower(), item.install_ref.lower()):
        if not cand or "/" in cand:
            continue
        ic = QIcon.fromTheme(cand)
        if not ic.isNull():
            pm = ic.pixmap(QSize(size, size))
            if not pm.isNull():
                return make_squircle_pixmap(pm, size, radius)
    return make_monogram_pixmap(item.name, item.source_type, size=size, radius=radius)


def make_source_pill(source_type: str, custom_text: str = "", scale: float = 1.0) -> QLabel:
    bm = get_source_badge(source_type)
    lbl = QLabel(custom_text or bm["label"])
    pad_h = _px(7, scale, lo=4)
    rad = _px(8, scale, lo=6)
    lbl.setStyleSheet(
        f"background-color: {bm['bg']}; border: 1px solid {bm['border']}; color: {bm['fg']}; "
        f"border-radius: {rad}px; padding: 1px {pad_h}px; font-size: {_sp(7.8, scale)}; font-weight: 700;"
    )
    return lbl


# ==============================================================================
# Async Workers
# ==============================================================================
class ImageFetchWorker(QThread):
    loaded = pyqtSignal(str, str)  # (url, local_path)
    failed = pyqtSignal(str)       # (url)

    def __init__(self, urls: list[str], screenshot_urls: set[str] | None = None):
        super().__init__()
        self.urls = [u for u in dict.fromkeys(urls) if u]
        self.screenshot_urls = set(screenshot_urls or ())

    def run(self):
        if not self.urls:
            return
        max_workers = min(4, len(self.urls))

        def _fetch_one(u: str):
            mb = 2048 if u in self.screenshot_urls else 64
            return u, fetch_cached_image(u, timeout=10, min_bytes=mb)

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_fetch_one, u) for u in self.urls]
            for fut in as_completed(futs):
                try:
                    u, p = fut.result()
                    if p and p.is_file():
                        self.loaded.emit(u, str(p))
                    else:
                        self.failed.emit(u)
                except Exception:
                    pass


class ClickableScreenshotLabel(QLabel):
    """Rounded interactive App Store preview screenshot card with click-to-zoom."""
    clicked_url = pyqtSignal(str)

    def __init__(self, url: str, width: int = 310, height: int = 188, parent=None):
        super().__init__("Loading preview…", parent)
        self.url = url
        self._loaded_path = ""
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to view full-size screenshot")
        self.setStyleSheet(
            "QLabel { background: #19172a; border: 1px solid #2e2a48; border-radius: 10px; color: #7f849c; }"
            "QLabel:hover { border: 1px solid #a855f7; }"
        )

    def set_loaded_pixmap(self, path: str, pm: QPixmap):
        self._loaded_path = path
        self.setPixmap(make_rounded_rect_pixmap(pm, self.width(), self.height(), 10))
        self.setText("")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._loaded_path:
            self.clicked_url.emit(self.url)
        super().mousePressEvent(event)


class ScreenshotLightboxDialog(QDialog):
    """Full-size screenshot viewer modal with Previous/Next and keyboard navigation."""

    def __init__(
        self,
        app_name: str,
        image_paths: list[str],
        start_index: int = 0,
        source_label: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"{app_name} — Screenshots")
        _clamp_dialog_size(self, 1040, 720, min_w=520, min_h=360)
        self._paths = list(image_paths)
        self._idx = max(0, min(start_index, len(self._paths) - 1))
        self._source_label = source_label

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.title_lbl = QLabel(app_name)
        self.title_lbl.setStyleSheet("font-size: 12pt; font-weight: 700; color: #f3e8ff;")
        top.addWidget(self.title_lbl)
        if source_label:
            src_pill = QLabel(f"Source: {source_label}")
            src_pill.setStyleSheet(
                "background: #271f42; border: 1px solid #4c3a7a; color: #d8b4fe; "
                "border-radius: 8px; padding: 2px 9px; font-size: 8.2pt; font-weight: 600;"
            )
            top.addWidget(src_pill)
        top.addStretch()
        self.counter_lbl = QLabel("")
        self.counter_lbl.setStyleSheet("color: #a6adc8; font-weight: 600;")
        top.addWidget(self.counter_lbl)
        lay.addLayout(top)

        self.img_lbl = QLabel()
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.img_lbl.setStyleSheet("background: #11101d; border: 1px solid #2e2a48; border-radius: 10px;")
        lay.addWidget(self.img_lbl, 1)

        nav = QHBoxLayout()
        self.btn_prev = QPushButton("← Previous")
        self.btn_prev.clicked.connect(lambda: self._step(-1))
        self.btn_next = QPushButton("Next →")
        self.btn_next.clicked.connect(lambda: self._step(1))
        btn_close = QPushButton("Close")
        btn_close.setProperty("primary", "true")
        btn_close.clicked.connect(self.accept)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)
        nav.addStretch()
        nav.addWidget(btn_close)
        lay.addLayout(nav)

        self._render_current()

    def _step(self, delta: int):
        if not self._paths:
            return
        self._idx = (self._idx + delta) % len(self._paths)
        self._render_current()

    def _render_current(self):
        if not self._paths:
            return
        self.counter_lbl.setText(f"Screenshot {self._idx + 1} of {len(self._paths)}")
        multi = len(self._paths) > 1
        self.btn_prev.setEnabled(multi)
        self.btn_next.setEnabled(multi)
        pm = QPixmap(self._paths[self._idx])
        if not pm.isNull():
            avail = self.img_lbl.size()
            tw = max(480, avail.width() - 16)
            th = max(320, avail.height() - 16)
            self.img_lbl.setPixmap(
                pm.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_current()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Left:
            self._step(-1)
        elif event.key() == Qt.Key.Key_Right:
            self._step(1)
        elif event.key() == Qt.Key.Key_Escape:
            self.accept()
        else:
            super().keyPressEvent(event)


class StorefrontWorker(QThread):
    finished_section = pyqtSignal(str, dict)

    def __init__(self, section: str):
        super().__init__()
        self.section = section

    def run(self):
        try:
            shelves = load_storefront_section(self.section)
            self.finished_section.emit(self.section, shelves)
        except Exception:
            self.finished_section.emit(self.section, {})


class DetailEnrichWorker(QThread):
    finished_detail = pyqtSignal(object)

    def __init__(self, item: AppItem):
        super().__init__()
        self.item = item

    def run(self):
        try:
            enriched = enrich_item_detail(self.item)
            self.finished_detail.emit(enriched)
        except Exception:
            self.finished_detail.emit(self.item)


class SearchWorker(QThread):
    finished_search = pyqtSignal(list, str)

    def __init__(self, query: str, sources: set[str], cfg: dict):
        super().__init__()
        self.query = query
        self.sources = set(sources)
        self.cfg = dict(cfg)

    def run(self):
        try:
            items = unified_search(self.query, self.sources, self.cfg)
            self.finished_search.emit(items, "")
        except Exception as exc:
            self.finished_search.emit([], str(exc))


class ActionWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    finished_action = pyqtSignal(bool, str, bool)

    def __init__(self, action: str, item: AppItem, cfg: dict):
        super().__init__()
        self.action = action
        self.item = item
        self.cfg = dict(cfg)
        self._proc = None

    def cancel(self):
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def run(self):
        try:
            ok, msg, reboot = execute_app_action(
                self.action,
                self.item,
                self.cfg,
                log_cb=self.log_line.emit,
                pct_cb=self.progress.emit,
                proc_cb=lambda p: setattr(self, "_proc", p),
            )
            self.finished_action.emit(ok, msg, reboot)
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            self.finished_action.emit(False, f"Error: {exc}", False)


class UpdateCheckWorker(QThread):
    log_line = pyqtSignal(str)
    finished_check = pyqtSignal(list, list)

    def run(self):
        news: list[dict] = []
        try:
            news = fetch_current_distro_news(limit=4)
        except Exception:
            news = []
        try:
            items = check_all_updates(log_cb=self.log_line.emit)
            self.finished_check.emit(items, news)
        except Exception as exc:
            self.log_line.emit(f"[!] Update check error: {exc}")
            self.finished_check.emit([], news)


class SecurityScanWorker(QThread):
    log_line = pyqtSignal(str)
    finished_scan = pyqtSignal(object)

    def __init__(self, pending_updates: list | None = None):
        super().__init__()
        self.pending_updates = list(pending_updates or [])

    def run(self):
        try:
            audit = scan_installed_security_advisories(
                pending_updates=self.pending_updates,
                log_cb=self.log_line.emit,
            )
            self.finished_scan.emit(audit)
        except Exception as exc:
            self.log_line.emit(f"[!] Security advisory scan error: {exc}")
            self.finished_scan.emit(None)


class SelfUpdateCheckWorker(QThread):
    finished_check = pyqtSignal(object)

    def __init__(self, force: bool = False):
        super().__init__()
        self.force = force

    def run(self):
        try:
            info = check_chameleon_self_update(force=self.force)
            self.finished_check.emit(info)
        except Exception:
            self.finished_check.emit(None)


class ApplyUpdatesWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    finished_apply = pyqtSignal(bool, str, bool)

    def __init__(
        self,
        mode: str,
        target_ref: str = "",
        include_appimages: bool = True,
        cleanup_old_appimages: bool = False,
        include_aur: bool = True,
    ):
        super().__init__()
        self.mode = mode
        self.target_ref = target_ref
        self.include_appimages = include_appimages
        self.cleanup_old_appimages = cleanup_old_appimages
        self.include_aur = include_aur
        self._proc = None

    def cancel(self):
        terminate_process_tree(self._proc)

    def run(self):
        try:
            ok, msg, reboot = apply_selected_updates(
                self.mode,
                target_ref=self.target_ref,
                log_cb=self.log_line.emit,
                pct_cb=self.progress.emit,
                proc_cb=lambda p: setattr(self, "_proc", p),
                include_appimages=self.include_appimages,
                cleanup_old_appimages=self.cleanup_old_appimages,
                include_aur=self.include_aur,
            )
            self.finished_apply.emit(ok, msg, reboot)
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            self.finished_apply.emit(False, f"Update error: {exc}", False)


class NixSetupDialog(QDialog):
    """Multi-method Nix Package Manager installer chooser (Native Pkg Manager, Determinate, Official Daemon/Single)."""

    def __init__(self, distro: dict, pending_pkg_name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.selected_method = "determinate"
        self.setWindowTitle("Set Up Nix Package Manager")
        _clamp_dialog_size(self, 640, 470, min_w=460, min_h=340)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        hdr = QLabel("❄ Set Up Nix Package Manager")
        hdr.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        intro_txt = (
            f"Nix is not installed on {distro['pretty_name']} yet"
            + (f" (needed to install '{pending_pkg_name}' from Nix)." if pending_pkg_name else ".")
            + " Choose how you would like to install Nix — once installed, apps from Nixpkgs and 3rd-party "
            "Nix flakes appear right inside Chameleon and are automatically labeled 'ProgramName NIX' on non-NixOS systems:"
        )
        intro = QLabel(intro_txt)
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #cbd5e1; font-size: 8.8pt;")
        lay.addWidget(intro)

        opts_scroll = QScrollArea()
        opts_scroll.setWidgetResizable(True)
        opts_scroll.setFrameShape(QFrame.Shape.NoFrame)
        opts_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        opts_inner = QWidget()
        opts_lay = QVBoxLayout(opts_inner)
        opts_lay.setContentsMargins(0, 2, 4, 2)
        opts_lay.setSpacing(8)

        self._btn_group = QButtonGroup(self)
        self._radios: list[tuple[QRadioButton, str]] = []
        opts = get_nix_install_options(distro.get("family"))

        for idx, opt in enumerate(opts):
            card = QFrame()
            card.setObjectName("AppCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(3)
            rb = QRadioButton(opt["title"])
            rb.setStyleSheet("font-weight: 700; color: #f5f3ff; font-size: 9.2pt;")
            if idx == 0:
                rb.setChecked(True)
            self._btn_group.addButton(rb)
            self._radios.append((rb, opt["id"]))
            cl.addWidget(rb)

            sub = QLabel(opt["subtitle"])
            sub.setWordWrap(True)
            sub.setStyleSheet("color: #9399b2; font-size: 8.3pt; margin-left: 22px; border: none; background: transparent;")
            cl.addWidget(sub)
            opts_lay.addWidget(card)

        opts_lay.addStretch()
        opts_scroll.setWidget(opts_inner)
        lay.addWidget(opts_scroll, 1)
        brow = QHBoxLayout()
        brow.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_go = QPushButton("Install Nix Now")
        btn_go.setProperty("primary", "true")
        btn_go.clicked.connect(self._on_accept)
        brow.addWidget(btn_cancel)
        brow.addWidget(btn_go)
        lay.addLayout(brow)

    def _on_accept(self):
        for rb, mid in self._radios:
            if rb.isChecked():
                self.selected_method = mid
                break
        self.accept()


class SnapSetupDialog(QDialog):
    """Multi-method Snap / snapd & 3rd-Party Snap Backend installer chooser."""

    def __init__(self, distro: dict, pending_pkg_name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.selected_method = "snapd_native"
        self.custom_store_url = ""
        self.setWindowTitle("Set Up Snap / snapd & 3rd-Party Snap Backends")
        _clamp_dialog_size(self, 660, 500, min_w=460, min_h=340)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        hdr = QLabel("📦 Set Up Snap / snapd & 3rd-Party Snap Backends")
        hdr.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        intro_txt = (
            f"Snap (snapd) is not installed on {distro['pretty_name']} yet"
            + (f" (needed to install '{pending_pkg_name}' as a Snap)." if pending_pkg_name else ".")
            + " Choose between official snapd, desktop-integrated snapd-glib plugins, a custom/3rd-party "
            "Snap Store URL (self-hosted snapstore-server / OpenStore / Brand Store), or storeless .snap sideloading. "
            "Installed Snap shortcuts are automatically labeled 'ProgramName SNAP' — and you can hide Snap completely anytime in Sources & Settings:"
        )
        intro = QLabel(intro_txt)
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #cbd5e1; font-size: 8.8pt;")
        lay.addWidget(intro)

        opts_scroll = QScrollArea()
        opts_scroll.setWidgetResizable(True)
        opts_scroll.setFrameShape(QFrame.Shape.NoFrame)
        opts_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        opts_inner = QWidget()
        opts_lay = QVBoxLayout(opts_inner)
        opts_lay.setContentsMargins(0, 2, 4, 2)
        opts_lay.setSpacing(8)

        self._btn_group = QButtonGroup(self)
        self._radios: list[tuple[QRadioButton, str]] = []
        self.custom_url_input = QLineEdit()
        self.custom_url_input.setPlaceholderText("https://your-custom-snap-store.example/ (for 3rd-Party / Custom Store)")
        self.custom_url_input.setText(str(load_config().get("snap_custom_store_url") or ""))

        opts = get_snap_install_options(distro.get("family"))
        for idx, opt in enumerate(opts):
            card = QFrame()
            card.setObjectName("AppCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(3)
            rb = QRadioButton(opt["title"])
            rb.setStyleSheet("font-weight: 700; color: #f5f3ff; font-size: 9.2pt;")
            if idx == 0:
                rb.setChecked(True)
            self._btn_group.addButton(rb)
            self._radios.append((rb, opt["id"]))
            cl.addWidget(rb)

            sub = QLabel(opt["subtitle"])
            sub.setWordWrap(True)
            sub.setStyleSheet("color: #9399b2; font-size: 8.3pt; margin-left: 22px; border: none; background: transparent;")
            cl.addWidget(sub)
            if opt.get("needs_url"):
                cl.addWidget(self.custom_url_input)
            opts_lay.addWidget(card)

        opts_lay.addStretch()
        opts_scroll.setWidget(opts_inner)
        lay.addWidget(opts_scroll, 1)

        brow = QHBoxLayout()
        brow.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_go = QPushButton("Install Selected Snap Backend")
        btn_go.setProperty("primary", "true")
        btn_go.clicked.connect(self._on_accept)
        brow.addWidget(btn_cancel)
        brow.addWidget(btn_go)
        lay.addLayout(brow)

    def _on_accept(self):
        for rb, mid in self._radios:
            if rb.isChecked():
                self.selected_method = mid
                break
        self.custom_store_url = self.custom_url_input.text().strip()
        self.accept()


class PwaInstallDialog(QDialog):
    """Install a curated or custom URL Progressive Web App using Helium or LibreWolf (auto-installs backend if missing)."""

    def __init__(
        self,
        default_name: str = "",
        default_url: str = "",
        default_category: str = "work",
        default_backend: str = "helium",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.selected_backend = default_backend if default_backend in ("helium", "librewolf") else "helium"
        self.pwa_name = default_name
        self.pwa_url = default_url
        self.pwa_category = default_category or "work"
        self.setWindowTitle(f"Install Web App (PWA) — {default_name}" if default_name else "Create Custom Web App (PWA)")
        _clamp_dialog_size(self, 620, 450, min_w=460, min_h=340)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)

        hdr = QLabel(f"🌐 Install '{default_name}' as Independent Web App (PWA)" if default_name else "🌐 Create Independent Web App (PWA)")
        hdr.setWordWrap(True)
        hdr.setStyleSheet("font-size: 13pt; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        form_row = QHBoxLayout()
        self.name_edit = QLineEdit(default_name)
        self.name_edit.setPlaceholderText("App Name (e.g. Photopea, Notion)")
        self.url_edit = QLineEdit(default_url)
        self.url_edit.setPlaceholderText("https://app.example.com/")
        self.cat_combo = QComboBox()
        self._cats = ["work", "create", "play", "develop"]
        self.cat_combo.addItems(["Work & Web", "Create", "Play", "Develop"])
        if default_category.lower() in self._cats:
            self.cat_combo.setCurrentIndex(self._cats.index(default_category.lower()))
        form_row.addWidget(self.name_edit, 2)
        form_row.addWidget(self.url_edit, 3)
        form_row.addWidget(self.cat_combo, 1)
        lay.addLayout(form_row)

        sub = QLabel(
            "Choose which browser engine powers this standalone PWA (each app gets its own isolated profile, icon & "
            "'ProgramName PWA' launcher). If the chosen browser backend is missing, Chameleon installs it automatically first:"
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #cbd5e1; font-size: 8.6pt;")
        lay.addWidget(sub)

        backends = detect_pwa_backends()
        self._btn_group = QButtonGroup(self)
        self._radios: list[tuple[QRadioButton, str]] = []
        for bid in ("helium", "librewolf"):
            binfo = backends[bid]
            card = QFrame()
            card.setObjectName("AppCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(3)
            rb = QRadioButton(binfo["label"])
            rb.setStyleSheet("font-weight: 700; color: #f5f3ff; font-size: 9.2pt;")
            if bid == self.selected_backend:
                rb.setChecked(True)
            self._btn_group.addButton(rb)
            self._radios.append((rb, bid))
            cl.addWidget(rb)

            st_col = "#86efac" if binfo["installed"] else "#fde68a"
            st_pfx = "✓ Ready:" if binfo["installed"] else "⬇ Auto-installs dependency first:"
            st_lbl = QLabel(f"{st_pfx} {binfo['detected_at']}")
            st_lbl.setWordWrap(True)
            st_lbl.setStyleSheet(f"color: {st_col}; font-size: 8.2pt; margin-left: 22px; border: none; background: transparent;")
            cl.addWidget(st_lbl)
            lay.addWidget(card)

        lay.addStretch()
        brow = QHBoxLayout()
        brow.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_go = QPushButton("Install Web App (PWA)")
        btn_go.setProperty("primary", "true")
        btn_go.clicked.connect(self._on_accept)
        brow.addWidget(btn_cancel)
        brow.addWidget(btn_go)
        lay.addLayout(brow)

    def _on_accept(self):
        self.pwa_name = self.name_edit.text().strip()
        self.pwa_url = self.url_edit.text().strip()
        self.pwa_category = self._cats[self.cat_combo.currentIndex()]
        if not self.pwa_url:
            QMessageBox.warning(self, __app_name__, "Please enter a valid web app URL (e.g. https://photopea.com).")
            return
        for rb, bid in self._radios:
            if rb.isChecked():
                self.selected_backend = bid
                break
        self.accept()


class CuratedRepoCatalogDialog(QDialog):
    """Checkbox catalog to discover & add 3rd-party Nix sources, popular distro repos & Flatpak remotes."""

    def __init__(
        self,
        distro: dict,
        existing_native_aliases: set[str],
        existing_flatpak_remotes: set[str],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.distro = distro
        self.existing_native = {x.lower() for x in existing_native_aliases}
        self.existing_flatpak = {x.lower() for x in existing_flatpak_remotes}
        self.enabled_nix = load_enabled_nix_sources()
        self.selected_nix_sources: dict[str, str] = {}
        self.repos_to_add: list[CatalogRepoEntry] = []

        self.setWindowTitle("Browse & Add Popular Repos & 3rd-Party Nix Sources")
        _clamp_dialog_size(self, 820, 560, min_w=540, min_h=380)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        hdr = QLabel("✨ Popular Repositories & 3rd-Party Nix Sources")
        hdr.setStyleSheet("font-size: 13.8pt; font-weight: 800; color: #f5f3ff;")
        top.addWidget(hdr)
        top.addStretch()
        btn_ref = QPushButton("↻ Check Online for New Repos")
        btn_ref.clicked.connect(lambda: self._populate_tables(force_remote=True))
        top.addWidget(btn_ref)
        lay.addLayout(top)

        sub = QLabel(
            "Check any 3rd-party Nix flakes (NUR, nix-gaming, chaotic-nyx, nixpkgs-wayland, hyprland, etc.), "
            f"popular {distro['pretty_name']} repositories, or Flatpak remotes you want to enable."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #cbd5e1; font-size: 9pt;")
        lay.addWidget(sub)

        from PyQt6.QtWidgets import QTabWidget
        self.tabs = QTabWidget()

        self.tbl_nix = self._make_table(["Enable", "Nix Source / Flake", "Category", "Description & Flake URL"])
        self.tbl_native = self._make_table(["Add", f"{distro['native_label']} Repository", "Category", "Description"])
        self.tbl_fp = self._make_table(["Add", "Flatpak Remote", "Category", "Description"])

        self.tabs.addTab(self.tbl_nix, "❄ Nix 3rd-Party Sources && Flakes")
        self.tabs.addTab(self.tbl_native, f"📦 Popular {distro['family'].title()} Repos")
        self.tabs.addTab(self.tbl_fp, "◈ Flatpak Remotes")
        lay.addWidget(self.tabs, 1)

        # Custom Nix Flake quick-add row
        crow = QHBoxLayout()
        crow.addWidget(QLabel("Custom Nix Flake (optional):"))
        self.custom_nix_alias = QLineEdit()
        self.custom_nix_alias.setPlaceholderText("alias (e.g. myflake)")
        self.custom_nix_alias.setFixedWidth(150)
        self.custom_nix_url = QLineEdit()
        self.custom_nix_url.setPlaceholderText("github:owner/repo")
        crow.addWidget(self.custom_nix_alias)
        crow.addWidget(self.custom_nix_url, 1)
        lay.addLayout(crow)

        brow = QHBoxLayout()
        brow.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply = QPushButton("Apply Checked Sources & Repos")
        btn_apply.setProperty("primary", "true")
        btn_apply.clicked.connect(self._on_apply)
        brow.addWidget(btn_cancel)
        brow.addWidget(btn_apply)
        lay.addLayout(brow)

        self._nix_rows: list[tuple[QCheckBox, CatalogRepoEntry]] = []
        self._native_rows: list[tuple[QCheckBox, CatalogRepoEntry]] = []
        self._fp_rows: list[tuple[QCheckBox, CatalogRepoEntry]] = []
        self._populate_tables(force_remote=False)

    def _make_table(self, headers: list[str]) -> QTableWidget:
        tbl = QTableWidget(0, len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        tbl.verticalHeader().setVisible(False)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        return tbl

    def _populate_tables(self, force_remote: bool = False):
        cat = get_curated_repo_catalog(
            distro_family=self.distro.get("family"),
            allow_remote=force_remote,
            force_refresh=force_remote,
        )

        # 1. Nix Sources
        self.tbl_nix.setRowCount(0)
        self._nix_rows.clear()
        for e in cat["nix_sources"]:
            r = self.tbl_nix.rowCount()
            self.tbl_nix.insertRow(r)
            chk = QCheckBox()
            chk.setChecked(e.id in self.enabled_nix)
            self._nix_rows.append((chk, e))
            self.tbl_nix.setCellWidget(r, 0, chk)
            self.tbl_nix.setItem(r, 1, QTableWidgetItem(e.name))
            self.tbl_nix.setItem(r, 2, QTableWidgetItem(e.category))
            self.tbl_nix.setItem(r, 3, QTableWidgetItem(f"{e.summary} ({e.url})"))

        # 2. Native Distro Repos
        self.tbl_native.setRowCount(0)
        self._native_rows.clear()
        for e in cat["native_repos"]:
            r = self.tbl_native.rowCount()
            self.tbl_native.insertRow(r)
            already = e.id.lower() in self.existing_native
            chk = QCheckBox()
            chk.setChecked(already)
            chk.setEnabled(not already)
            self._native_rows.append((chk, e))
            self.tbl_native.setCellWidget(r, 0, chk)
            nm = f"{e.name} ✓" if already else e.name
            self.tbl_native.setItem(r, 1, QTableWidgetItem(nm))
            self.tbl_native.setItem(r, 2, QTableWidgetItem(e.category))
            self.tbl_native.setItem(r, 3, QTableWidgetItem(e.summary))

        # 3. Flatpak Remotes
        self.tbl_fp.setRowCount(0)
        self._fp_rows.clear()
        for e in cat["flatpak_remotes"]:
            r = self.tbl_fp.rowCount()
            self.tbl_fp.insertRow(r)
            already = e.id.lower() in self.existing_flatpak
            chk = QCheckBox()
            chk.setChecked(already)
            chk.setEnabled(not already)
            self._fp_rows.append((chk, e))
            self.tbl_fp.setCellWidget(r, 0, chk)
            nm = f"{e.name} ✓" if already else e.name
            self.tbl_fp.setItem(r, 1, QTableWidgetItem(nm))
            self.tbl_fp.setItem(r, 2, QTableWidgetItem(e.category))
            self.tbl_fp.setItem(r, 3, QTableWidgetItem(e.summary))

    def _on_apply(self):
        self.selected_nix_sources = {}
        for chk, e in self._nix_rows:
            if chk.isChecked():
                self.selected_nix_sources[e.id] = e.url
        ca = self.custom_nix_alias.text().strip()
        cu = self.custom_nix_url.text().strip()
        if ca and cu:
            self.selected_nix_sources[ca] = cu

        self.repos_to_add = []
        for chk, e in self._native_rows:
            if chk.isEnabled() and chk.isChecked():
                self.repos_to_add.append(e)
        for chk, e in self._fp_rows:
            if chk.isEnabled() and chk.isChecked():
                self.repos_to_add.append(e)
        self.accept()


class ShortcutLabelDialog(QDialog):
    """Permission-gated retroactive Flatpak (FPAK), AppImage (AIMG) & Nix (NIX) shortcut relabeling dialog."""

    def __init__(self, candidates: list[ShortcutCandidate], parent: QWidget | None = None):
        super().__init__(parent)
        self.candidates = list(candidates)
        self.selected_candidates: list[ShortcutCandidate] = []
        self.restore_requested = False
        self.setWindowTitle("Label Flatpak (FPAK), AppImage (AIMG), Nix (NIX) & Snap (SNAP) Shortcuts")
        _clamp_dialog_size(self, 760, 500, min_w=500, min_h=360)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Label Flatpak (FPAK), AppImage (AIMG), Nix (NIX) & Snap (SNAP) Shortcuts")
        hdr.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        desc = QLabel(
            "Clearly distinguish Flatpak (ProgramName FPAK), AppImage (ProgramName AIMG), and cross-distro "
            "Nix (ProgramName NIX on non-NixOS systems) launchers from native packages in your Application Menu "
            "and Desktop. Uses XDG user overrides (~/.local/share/applications/) — needs NO root password, "
            "survives updates, and can be restored anytime."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #cbd5e1; font-size: 9pt;")
        lay.addWidget(desc)

        self.tbl = QTableWidget(len(self.candidates), 5)
        self.tbl.setHorizontalHeaderLabels(["Apply", "Type", "Current Name", "New Labeled Name", "Location"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        self._checks: list[QCheckBox] = []
        for idx, c in enumerate(self.candidates):
            chk = QCheckBox()
            chk.setChecked(True)
            self._checks.append(chk)
            self.tbl.setCellWidget(idx, 0, chk)
            pill_type = c.kind if c.kind in ("flatpak", "appimage", "pwa", "nix", "snap") else "appimage"
            self.tbl.setCellWidget(idx, 1, make_source_pill(pill_type))
            self.tbl.setItem(idx, 2, QTableWidgetItem(c.current_name))
            self.tbl.setItem(idx, 3, QTableWidgetItem(c.new_name))
            self.tbl.setItem(idx, 4, QTableWidgetItem(c.location))
        lay.addWidget(self.tbl, 1)

        sel_row = QHBoxLayout()
        btn_all = QPushButton("Select All")
        btn_all.clicked.connect(lambda: [ch.setChecked(True) for ch in self._checks])
        btn_none = QPushButton("Select None")
        btn_none.clicked.connect(lambda: [ch.setChecked(False) for ch in self._checks])
        btn_restore = QPushButton("Restore All Original Names")
        btn_restore.setToolTip("Reverts all previously tagged FPAK / AIMG shortcuts back to their original names")
        btn_restore.clicked.connect(self._on_restore)
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch()
        sel_row.addWidget(btn_restore)
        lay.addLayout(sel_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton(f"Apply Labels to {len(self.candidates)} Shortcut(s)")
        self.btn_apply.setProperty("primary", "true")
        self.btn_apply.clicked.connect(self._on_apply)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_apply)
        lay.addLayout(btn_row)

    def _on_apply(self):
        self.selected_candidates = [c for c, ch in zip(self.candidates, self._checks) if ch.isChecked()]
        self.accept()

    def _on_restore(self):
        self.restore_requested = True
        self.accept()


class DuplicateShortcutCleanupDialog(QDialog):
    """Detect & remove duplicate and broken App Menu / Desktop shortcuts, keeping the most recent and labeling by type."""

    def __init__(
        self,
        groups: list[DuplicateShortcutGroup],
        broken: list[BrokenShortcutInfo] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.groups = list(groups)
        self.broken = list(broken or [])
        self.selected_duplicate_paths: set[Path] = set()
        self.selected_broken_paths: set[Path] = set()
        self.label_kept: bool = True
        self.also_label_all: bool = True
        self.permanent_delete: bool = False

        total_dupes = sum(len(g.duplicates) for g in self.groups)
        total_broken = len(self.broken)
        total_rm = total_dupes + total_broken
        self.setWindowTitle("Clean Duplicate & Broken Shortcuts & Label by Type")
        _clamp_dialog_size(self, 900, 580, min_w=540, min_h=380)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr_parts = []
        if total_dupes:
            hdr_parts.append(f"{total_dupes} duplicate(s) across {len(self.groups)} app(s)")
        if total_broken:
            hdr_parts.append(f"{total_broken} broken/dangling shortcut(s)")
        hdr = QLabel(f"Clean Shortcuts ({' + '.join(hdr_parts) if hdr_parts else '0 items'})")
        hdr.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        desc = QLabel(
            "Chameleon matches duplicates by BOTH app name (stripping version/arch/-2 suffixes) and target executable "
            "(AppImage, Flatpak, PWA, Nix, Snap, Native), keeping the most recent working launcher and moving older copies "
            "and broken/dangling shortcuts safely to Trash. Parallel installs of different types are never merged and are clearly labeled by type."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #cbd5e1; font-size: 9pt;")
        lay.addWidget(desc)

        rows: list[tuple[str, Any, Any, bool]] = []
        for g in self.groups:
            rows.append(("keep", g, g.keep, True))
            for d in g.duplicates:
                rows.append(("dupe", g, d, False))
        for b in self.broken:
            rows.append(("broken", None, b, False))

        self.tbl = QTableWidget(len(rows), 6)
        self.tbl.setHorizontalHeaderLabels(["Action", "Type", "App / Final Label", "Shortcut File", "Target Status", "Modified"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        self._dup_checks: list[tuple[Path, QCheckBox]] = []
        self._broken_checks: list[tuple[Path, QCheckBox]] = []
        for r_idx, (row_type, grp, entry, is_keep) in enumerate(rows):
            if row_type == "broken":
                b: BrokenShortcutInfo = entry
                pill_kind = "appimage" if b.kind == "appimage" else "rpm"
                self.tbl.setCellWidget(r_idx, 1, make_source_pill(pill_kind))
                chk = QCheckBox("Remove")
                chk.setChecked(True)
                chk.stateChanged.connect(self._update_apply_label)
                self._broken_checks.append((b.path, chk))
                self.tbl.setCellWidget(r_idx, 0, chk)
                it_nm = QTableWidgetItem(f"{b.name} (Broken)")
                it_nm.setForeground(QColor("#fbbf24"))
                self.tbl.setItem(r_idx, 2, it_nm)
                it_fn = QTableWidgetItem(f"{b.path.name} ({b.location})")
                it_fn.setToolTip(str(b.path))
                self.tbl.setItem(r_idx, 3, it_fn)
                it_tgt = QTableWidgetItem(b.reason)
                it_tgt.setForeground(QColor("#f87171"))
                it_tgt.setToolTip(b.target)
                self.tbl.setItem(r_idx, 4, it_tgt)
                self.tbl.setItem(r_idx, 5, QTableWidgetItem("—"))
                continue

            pill_kind = grp.kind if grp.kind in ("flatpak", "appimage", "pwa", "nix", "snap") else "rpm"
            self.tbl.setCellWidget(r_idx, 1, make_source_pill(pill_kind))

            if is_keep:
                keep_lbl = QLabel("✓ KEEP (System)" if entry.is_system_readonly else "✓ KEEP (Newest)")
                keep_lbl.setStyleSheet("color: #4ade80; font-weight: 800; padding: 2px 6px;")
                self.tbl.setCellWidget(r_idx, 0, keep_lbl)
                name_txt = (
                    f"{entry.current_name} → {grp.labeled_keep_name}"
                    if grp.labeled_keep_name and grp.labeled_keep_name != entry.current_name
                    else entry.current_name
                )
                it_nm = QTableWidgetItem(name_txt)
                it_nm.setForeground(QColor("#86efac"))
                self.tbl.setItem(r_idx, 2, it_nm)
            else:
                chk = QCheckBox("Remove")
                chk.setChecked(True)
                chk.stateChanged.connect(self._update_apply_label)
                self._dup_checks.append((entry.path, chk))
                self.tbl.setCellWidget(r_idx, 0, chk)
                it_nm = QTableWidgetItem(entry.current_name)
                it_nm.setForeground(QColor("#fca5a5"))
                self.tbl.setItem(r_idx, 2, it_nm)

            it_fn = QTableWidgetItem(f"{entry.path.name} ({entry.location})")
            it_fn.setToolTip(str(entry.path))
            self.tbl.setItem(r_idx, 3, it_fn)

            tgt_txt = "OK" if entry.target_exists else "Missing target"
            it_tgt = QTableWidgetItem(tgt_txt)
            it_tgt.setForeground(QColor("#86efac" if entry.target_exists else "#f87171"))
            it_tgt.setToolTip(entry.target_path or entry.exec_line)
            self.tbl.setItem(r_idx, 4, it_tgt)

            ts_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.effective_mtime)) if entry.effective_mtime else "—"
            self.tbl.setItem(r_idx, 5, QTableWidgetItem(ts_txt))

        lay.addWidget(self.tbl, 1)

        opt_box = QVBoxLayout()
        opt_box.setSpacing(4)
        self.chk_label_kept = QCheckBox("Label kept shortcuts according to their type (AIMG / FPAK / PWA / NIX / SNAP)")
        self.chk_label_kept.setChecked(True)
        opt_box.addWidget(self.chk_label_kept)

        self.chk_label_all = QCheckBox("Also label any other unlabeled Flatpak, AppImage, PWA, Nix & Snap shortcuts")
        self.chk_label_all.setChecked(True)
        opt_box.addWidget(self.chk_label_all)

        self.chk_trash = QCheckBox("Move removed shortcuts safely to Trash (recoverable — uncheck to permanently delete)")
        self.chk_trash.setChecked(True)
        opt_box.addWidget(self.chk_trash)
        lay.addLayout(opt_box)

        sel_row = QHBoxLayout()
        btn_all = QPushButton("Select All")
        btn_all.clicked.connect(lambda: [ch.setChecked(True) for _, ch in (self._dup_checks + self._broken_checks)])
        btn_none = QPushButton("Select None")
        btn_none.clicked.connect(lambda: [ch.setChecked(False) for _, ch in (self._dup_checks + self._broken_checks)])
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton(f"Clean {total_rm} Shortcut(s)")
        self.btn_apply.setProperty("primary", "true")
        self.btn_apply.clicked.connect(self._on_apply)
        sel_row.addWidget(btn_cancel)
        sel_row.addWidget(self.btn_apply)
        lay.addLayout(sel_row)

    def _update_apply_label(self):
        n = sum(1 for _, ch in (self._dup_checks + self._broken_checks) if ch.isChecked())
        self.btn_apply.setText(f"Clean {n} Shortcut(s)")

    def _on_apply(self):
        self.selected_duplicate_paths = {p for p, ch in self._dup_checks if ch.isChecked()}
        self.selected_broken_paths = {p for p, ch in self._broken_checks if ch.isChecked()}
        self.label_kept = self.chk_label_kept.isChecked()
        self.also_label_all = self.chk_label_all.isChecked()
        self.permanent_delete = not self.chk_trash.isChecked()
        self.accept()


class UpdateAllDialog(QDialog):
    """Confirmation & options dialog when Update All is selected (optional AppImages & AUR)."""

    def __init__(
        self,
        pending_updates: list[UpdateItem],
        distro: dict,
        default_include_appimages: bool = True,
        default_cleanup_old: bool = False,
        default_include_aur: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Update All — Choose What to Update")
        self.setMinimumWidth(440)
        self.is_arch = distro.get("family") == "arch"
        self.include_appimages: bool = bool(default_include_appimages)
        self.cleanup_old_appimages: bool = bool(default_cleanup_old)
        self.include_aur: bool = bool(default_include_aur)

        ai_count = sum(1 for u in pending_updates if u.source_type == "appimage")
        fp_count = sum(1 for u in pending_updates if u.source_type == "flatpak")
        aur_count = sum(1 for u in pending_updates if u.source_type == "aur")
        comm_count = sum(1 for u in pending_updates if u.source_type in ("opi", "pacstall", "copr", "guru", "sbo"))
        native_count = max(0, len(pending_updates) - ai_count - fp_count - aur_count - comm_count)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        banner = QFrame()
        banner.setObjectName("HeroBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 12, 16, 12)
        bl.setSpacing(4)
        bt = QLabel("Update All Installed Software")
        bt.setStyleSheet("color: #ffffff; font-size: 12.5pt; font-weight: 800; border: none; background: transparent;")
        bl.addWidget(bt)
        native_lbl = distro.get("native_label", "System Packages")
        parts = [f"{native_lbl}" + (f" ({native_count})" if native_count else "")]
        parts.append("Flatpaks" + (f" ({fp_count})" if fp_count else ""))
        bsub = QLabel("Always included: " + "  ·  ".join(parts))
        bsub.setWordWrap(True)
        bsub.setStyleSheet("color: #ede9fe; font-size: 9.2pt; border: none; background: transparent;")
        bl.addWidget(bsub)
        lay.addWidget(banner)

        opt_card = QFrame()
        opt_card.setObjectName("DetailCard")
        ol = QVBoxLayout(opt_card)
        ol.setContentsMargins(16, 14, 16, 14)
        ol.setSpacing(10)

        ai_suffix = f"  ({ai_count} update{'s' if ai_count != 1 else ''} ready)" if ai_count else "  (check & update all tracked AppImages)"
        self.chk_appimages = QCheckBox(f"Also update AppImages at the same time{ai_suffix}")
        self.chk_appimages.setChecked(self.include_appimages)
        self.chk_appimages.setStyleSheet("font-size: 10pt; font-weight: 700;")
        ol.addWidget(self.chk_appimages)

        ai_hint = QLabel(
            "Updates all tracked AppImages via zero-rate-limit GitHub/upstream release feeds "
            "before upgrading Flatpaks and system packages."
        )
        ai_hint.setWordWrap(True)
        ai_hint.setStyleSheet("color: #a6adc8; font-size: 8.6pt; margin-left: 24px; border: none; background: transparent;")
        ol.addWidget(ai_hint)

        self.chk_cleanup = QCheckBox("Also move superseded older AppImage versions to Trash after updating")
        self.chk_cleanup.setChecked(self.cleanup_old_appimages)
        self.chk_cleanup.setEnabled(self.include_appimages)
        self.chk_cleanup.setStyleSheet("margin-left: 22px; font-size: 9pt;")
        ol.addWidget(self.chk_cleanup)

        self.chk_aur: QCheckBox | None = None
        if self.is_arch:
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setStyleSheet("background-color: #2e2a48; max-height: 1px; margin: 4px 0px;")
            ol.addWidget(sep)
            aur_suffix = f"  ({aur_count} update{'s' if aur_count != 1 else ''} ready)" if aur_count else ""
            self.chk_aur = QCheckBox(f"Also update AUR packages ({distro.get('aur_helper', 'yay')}){aur_suffix}")
            self.chk_aur.setChecked(self.include_aur)
            self.chk_aur.setStyleSheet("font-size: 10pt; font-weight: 700;")
            ol.addWidget(self.chk_aur)
            aur_hint = QLabel(
                "Builds & installs each AUR package individually with upfront authentication & stall protection — "
                "one blocked or running app will no longer block other AUR updates."
            )
            aur_hint.setWordWrap(True)
            aur_hint.setStyleSheet("color: #a6adc8; font-size: 8.6pt; margin-left: 24px; border: none; background: transparent;")
            ol.addWidget(aur_hint)
            self.chk_aur.toggled.connect(self._sync_ui)

        lay.addWidget(opt_card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        self.btn_go = QPushButton("")
        self.btn_go.setProperty("primary", "true")
        self.btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_go.setStyleSheet("border-radius: 14px; padding: 7px 20px; font-weight: 700;")
        self.btn_go.clicked.connect(self._confirm)
        btn_row.addWidget(self.btn_go)
        lay.addLayout(btn_row)

        self.chk_appimages.toggled.connect(self._sync_ui)
        self._sync_ui()

    def _sync_ui(self):
        inc_ai = self.chk_appimages.isChecked()
        inc_aur = self.chk_aur.isChecked() if self.chk_aur is not None else False
        self.chk_cleanup.setEnabled(inc_ai)
        extras = []
        if inc_ai:
            extras.append("AppImages")
        if inc_aur:
            extras.append("AUR")
        if extras:
            self.btn_go.setText(f"Update All (+ {' && '.join(extras)})")
        else:
            self.btn_go.setText("Update System && Flatpaks Only")

    def _confirm(self):
        self.include_appimages = self.chk_appimages.isChecked()
        self.cleanup_old_appimages = self.chk_cleanup.isChecked() if self.include_appimages else False
        self.include_aur = self.chk_aur.isChecked() if self.chk_aur is not None else False
        self.accept()


class RepoActionWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    finished_repo = pyqtSignal(bool, str, bool)

    def __init__(
        self,
        op: str,  # "add" | "remove"
        repo_type: str,
        name: str,
        url_or_spec: str = "",
        scope: str = "system",
        gpg_key: str = "",
    ):
        super().__init__()
        self.op = op
        self.repo_type = repo_type
        self.name = name
        self.url_or_spec = url_or_spec
        self.scope = scope
        self.gpg_key = gpg_key
        self._proc = None

    def cancel(self):
        terminate_process_tree(self._proc)

    def run(self):
        try:
            if self.op == "add":
                ok, msg, reb = add_repository(
                    self.repo_type,
                    self.name,
                    self.url_or_spec,
                    scope=self.scope,
                    gpg_key=self.gpg_key,
                    log_cb=self.log_line.emit,
                    pct_cb=self.progress.emit,
                    proc_cb=lambda p: setattr(self, "_proc", p),
                )
            else:
                ok, msg, reb = remove_repository(
                    self.repo_type,
                    self.name,
                    scope=self.scope,
                    log_cb=self.log_line.emit,
                    pct_cb=self.progress.emit,
                    proc_cb=lambda p: setattr(self, "_proc", p),
                )
            self.finished_repo.emit(ok, msg, reb)
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            self.finished_repo.emit(False, f"Repository operation failed: {exc}", False)


class AddRepoDialog(QDialog):
    """Cross-distro Add Repository / Flatpak Remote dialog with quick presets."""

    def __init__(self, distro: dict, parent=None):
        super().__init__(parent)
        self.distro = distro
        self.family = distro.get("family", "opensuse")
        self.setWindowTitle("Add Repository or Flatpak Remote")
        self.setMinimumWidth(460)

        self.repo_type = "native"
        self.repo_name = ""
        self.repo_url = ""
        self.repo_scope = "system"
        self.repo_gpg = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        banner = QFrame()
        banner.setObjectName("HeroBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 12, 16, 12)
        bl.setSpacing(3)
        bt = QLabel("Add Software Repository / Remote")
        bt.setStyleSheet("color: #ffffff; font-size: 12.5pt; font-weight: 800; border: none; background: transparent;")
        bl.addWidget(bt)
        bs = QLabel(
            f"Add a new {distro.get('native_label', 'Native')} repository or Flatpak remote. "
            "Uses your single Chameleon authentication session."
        )
        bs.setWordWrap(True)
        bs.setStyleSheet("color: #ede9fe; font-size: 9pt; border: none; background: transparent;")
        bl.addWidget(bs)
        lay.addWidget(banner)

        form_card = QFrame()
        form_card.setObjectName("DetailCard")
        fl = QVBoxLayout(form_card)
        fl.setContentsMargins(16, 14, 16, 14)
        fl.setSpacing(10)

        row_type = QHBoxLayout()
        row_type.addWidget(QLabel("Repository Format:"))
        self.type_combo = QComboBox()
        self.type_combo.addItem(f"Native Distro Repo ({distro.get('native_label', 'System')})", "native")
        self.type_combo.addItem("Flatpak Remote (.flatpakrepo)", "flatpak")
        row_type.addWidget(self.type_combo, 1)
        fl.addLayout(row_type)

        self.scope_row_w = QWidget()
        sr = QHBoxLayout(self.scope_row_w)
        sr.setContentsMargins(0, 0, 0, 0)
        sr.addWidget(QLabel("Flatpak Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["system", "user"])
        sr.addWidget(self.scope_combo, 1)
        fl.addWidget(self.scope_row_w)

        row_pre = QHBoxLayout()
        row_pre.addWidget(QLabel("Quick Preset:"))
        self.preset_combo = QComboBox()
        row_pre.addWidget(self.preset_combo, 1)
        fl.addLayout(row_pre)

        fl.addWidget(QLabel("Repository Name / Alias:"))
        self.name_edit = QLineEdit()
        fl.addWidget(self.name_edit)

        self.url_lbl = QLabel("Repository URL / Spec:")
        fl.addWidget(self.url_lbl)
        self.url_edit = QLineEdit()
        fl.addWidget(self.url_edit)

        self.gpg_box = QWidget()
        gl = QVBoxLayout(self.gpg_box)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(4)
        gl.addWidget(QLabel("Optional GPG Key URL or Key ID (leave blank if signed/automatic):"))
        self.gpg_edit = QLineEdit()
        self.gpg_edit.setPlaceholderText("e.g. https://example.org/repo.asc or 3056513887B78AEB")
        gl.addWidget(self.gpg_edit)
        fl.addWidget(self.gpg_box)

        self.hint_lbl = QLabel("")
        self.hint_lbl.setWordWrap(True)
        self.hint_lbl.setStyleSheet("color: #a6adc8; font-size: 8.4pt; border: none; background: transparent;")
        fl.addWidget(self.hint_lbl)
        lay.addWidget(form_card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)
        self.btn_add = QPushButton("Add Repository")
        self.btn_add.setProperty("primary", "true")
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.setStyleSheet("border-radius: 14px; padding: 7px 20px; font-weight: 700;")
        self.btn_add.clicked.connect(self._confirm)
        btn_row.addWidget(self.btn_add)
        lay.addLayout(btn_row)

        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self._on_type_changed()

    def _presets_for_mode(self, mode: str) -> list[tuple[str, str, str, str]]:
        # (label, name, url, gpg)
        if mode == "flatpak":
            return [
                ("Custom Flatpak Remote…", "", "", ""),
                ("Flathub (Official Stable)", "flathub", "https://dl.flathub.org/repo/flathub.flatpakrepo", ""),
                ("Flathub Beta", "flathub-beta", "https://flathub.org/beta-repo/flathub-beta.flatpakrepo", ""),
                ("GNOME Nightly", "gnome-nightly", "https://nightly.gnome.org/gnome-nightly.flatpakrepo", ""),
                ("KDE Apps Nightly", "kdeapps", "https://distribute.kde.org/kdeapps.flatpakrepo", ""),
            ]
        if self.family == "arch":
            return [
                ("Custom Pacman Repository…", "", "", ""),
                ("Arch [multilib] (32-bit Gaming / Wine)", "multilib", "/etc/pacman.d/mirrorlist", ""),
                ("Chaotic-AUR (Prebuilt AUR Packages)", "chaotic-aur", "https://cdn-mirror.chaotic.cx/$repo/$arch", "3056513887B78AEB"),
            ]
        if self.family == "opensuse":
            return [
                ("Custom openSUSE Zypper Repo…", "", "", ""),
                ("Packman Essentials (Slowroll)", "packman-essentials", "https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/Essentials/", ""),
                ("openSUSE Games:Tools (Slowroll)", "games-tools", "https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/", ""),
                ("ImagineOS Official RPM Repo", "imagineos", "https://rinkydinkyproject.github.io/imagineos-repo/", ""),
            ]
        if self.family == "debian":
            return [
                ("Custom APT Repository / PPA…", "", "", ""),
                ("Mozilla Team PPA (Ubuntu Firefox/Thunderbird)", "mozillateam", "ppa:mozillateam/ppa", ""),
                ("Kisak Mesa Fresh PPA (Gaming GPUs)", "kisak-mesa", "ppa:kisak/kisak-mesa", ""),
            ]
        if self.family == "fedora":
            return [
                ("Custom Fedora DNF / COPR Repo…", "", "", ""),
                ("Brave Browser Official Repo", "brave-browser", "https://brave-browser-rpm-release.s3.brave.com/brave-browser.repo", ""),
            ]
        if self.family == "gentoo":
            return [
                ("Custom Gentoo Overlay…", "", "", ""),
                ("GURU Official Community Overlay", "guru", "", ""),
                ("Steam Overlay", "steam-overlay", "", ""),
            ]
        return [("Custom Repository…", "", "", "")]

    def _on_type_changed(self):
        mode = str(self.type_combo.currentData() or "native")
        is_fp = mode == "flatpak"
        self.scope_row_w.setVisible(is_fp)
        self.gpg_box.setVisible(not is_fp)
        self.btn_add.setText("Add Flatpak Remote" if is_fp else "Add Repository")

        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for lbl, n, u, g in self._presets_for_mode(mode):
            self.preset_combo.addItem(lbl, (n, u, g))
        self.preset_combo.blockSignals(False)

        if is_fp:
            self.name_edit.setPlaceholderText("e.g. flathub-beta")
            self.url_edit.setPlaceholderText("https://flathub.org/beta-repo/flathub-beta.flatpakrepo")
            self.hint_lbl.setText("Paste any .flatpakrepo URL to add a Flatpak remote.")
        elif self.family == "arch":
            self.name_edit.setPlaceholderText("e.g. chaotic-aur or custom-repo")
            self.url_edit.setPlaceholderText("https://mirror.example.org/$repo/os/$arch  (or /etc/pacman.d/mirrorlist)")
            self.hint_lbl.setText("Stored cleanly in /etc/pacman.d/chameleon-repos.conf with automatic backup of pacman.conf.")
        elif self.family == "debian":
            self.name_edit.setPlaceholderText("e.g. my-ppa or vendor-repo")
            self.url_edit.setPlaceholderText("ppa:owner/repo  or  deb https://repo.example.org stable main")
            self.hint_lbl.setText("Supports Ubuntu PPAs (ppa:...), full 'deb ...' lines, or direct HTTPS repo URLs.")
        elif self.family == "fedora":
            self.name_edit.setPlaceholderText("e.g. my-copr or vendor-repo")
            self.url_edit.setPlaceholderText("copr:owner/project  or  https://example.org/app.repo  or  baseurl")
            self.hint_lbl.setText("Supports COPR (copr:owner/project), .repo files, or direct baseurl entries.")
        else:
            self.name_edit.setPlaceholderText("e.g. packman-essentials")
            self.url_edit.setPlaceholderText("https://download.opensuse.org/repositories/...")
            self.hint_lbl.setText("Adds the repository via your native package manager and refreshes metadata.")

    def _on_preset_changed(self):
        data = self.preset_combo.currentData()
        if not data:
            return
        n, u, g = data
        if n or u:
            self.name_edit.setText(n)
            self.url_edit.setText(u)
            self.gpg_edit.setText(g)

    def _confirm(self):
        mode = str(self.type_combo.currentData() or "native")
        name = self.name_edit.text().strip()
        url = self.url_edit.text().strip()
        if not name:
            QMessageBox.warning(self, __app_name__, "Please enter a repository name / alias.")
            return
        if not url and not (mode == "native" and self.family == "gentoo"):
            QMessageBox.warning(self, __app_name__, "Please enter a repository URL or spec.")
            return
        self.repo_type = mode
        self.repo_name = name
        self.repo_url = url
        self.repo_scope = self.scope_combo.currentText()
        self.repo_gpg = self.gpg_edit.text().strip()
        self.accept()


class InstalledLoadWorker(QThread):
    finished_load = pyqtSignal(list, list, list)

    def __init__(self, native_filter: str = ""):
        super().__init__()
        self.native_filter = native_filter

    def run(self):
        ai = list_installed_appimages()
        fp = list_installed_flatpaks()
        native = list_installed_native(self.native_filter, limit=250)
        self.finished_load.emit(ai, fp, native)


class CatalogRefreshWorker(QThread):
    finished_refresh = pyqtSignal(int, int)

    def run(self):
        hub = load_appimagehub_catalog(force_refresh=True)
        am = load_am_catalog(force_refresh=True)
        self.finished_refresh.emit(len(hub), len(am))


class AppImageDiscoverWorker(QThread):
    log_line = pyqtSignal(str)
    finished_discover = pyqtSignal(dict)

    def __init__(self, force_retry_local: bool = True, silent: bool = False):
        super().__init__()
        self.force_retry_local = force_retry_local
        self.silent = silent

    def run(self):
        try:
            res = discover_system_appimages(
                force_retry_local=self.force_retry_local,
                log_cb=self.log_line.emit,
            )
            res["silent"] = self.silent
            self.finished_discover.emit(res)
        except Exception as exc:
            self.finished_discover.emit(
                {"adopted": 0, "upgraded": 0, "already_tracked": 0, "unresolved": 0, "lines": [f"[!] Discovery error: {exc}"], "silent": self.silent}
            )


class AppImageAdoptWorker(QThread):
    log_line = pyqtSignal(str)
    finished_adopt = pyqtSignal(bool, str, str)

    def __init__(self, path: str, source_spec: str = ""):
        super().__init__()
        self.path = path
        self.source_spec = source_spec

    def run(self):
        try:
            ok, msg = adopt_local_appimage(self.path, self.source_spec, log_cb=self.log_line.emit, auto_discover=True)
            self.finished_adopt.emit(ok, msg, self.path)
        except Exception as exc:
            self.finished_adopt.emit(False, f"Adopt error: {exc}", self.path)


class PreflightWorker(QThread):
    finished_preflight = pyqtSignal(object, object, bool)  # (item, DependencyCheckResult, interactive_only)

    def __init__(self, item: AppItem, interactive_only: bool = False):
        super().__init__()
        self.item = item
        self.interactive_only = interactive_only

    def run(self):
        try:
            res = preflight_check_install(self.item)
        except Exception as exc:
            res = DependencyCheckResult(ok=True, summary=f"Preflight skipped: {exc}")
        self.finished_preflight.emit(self.item, res, self.interactive_only)


class ResolveActionWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    finished_action = pyqtSignal(bool, str, bool)

    def __init__(self, option: DependencyResolutionOption, item: AppItem, cfg: dict):
        super().__init__()
        self.option = option
        self.item = item
        self.cfg = cfg
        self._proc = None

    def cancel(self):
        terminate_process_tree(self._proc)

    def run(self):
        try:
            ok, msg, reb = execute_dependency_resolution(
                self.option,
                self.item,
                self.cfg,
                log_cb=self.log_line.emit,
                pct_cb=self.progress.emit,
                proc_cb=lambda p: setattr(self, "_proc", p),
            )
            self.finished_action.emit(ok, msg, reb)
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            self.finished_action.emit(False, f"Resolution error: {exc}", False)


# ==============================================================================
# YaST-Inspired Interactive Dependency & Conflict Resolution Dialog
# ==============================================================================
class DependencyResolverDialog(QDialog):
    def __init__(self, item: AppItem, result: DependencyCheckResult, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Dependency & Conflict Resolver — {item.name}")
        _clamp_dialog_size(self, 760, 580, min_w=540, min_h=440)
        self.chosen_option: DependencyResolutionOption | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("DepWarnBanner")
        hdr.setStyleSheet(
            "QFrame#DepWarnBanner { background-color: #3b1a06; border: 1px solid #f59e0b; border-radius: 10px; }"
        )
        hl = QVBoxLayout(hdr)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(5)
        t = QLabel(f"Dependency Check Found Issue(s) for {item.name}")
        t.setStyleSheet("font-size: 11.5pt; font-weight: 800; color: #fde68a; border: none; background: transparent;")
        hl.addWidget(t)
        s = QLabel(result.summary)
        s.setWordWrap(True)
        s.setStyleSheet("color: #fef3c7; font-size: 9.2pt; border: none; background: transparent;")
        hl.addWidget(s)
        if result.missing_deps:
            ml = QLabel("Missing Dependencies:  " + ", ".join(result.missing_deps[:8]))
            ml.setWordWrap(True)
            ml.setStyleSheet("color: #fca5a5; font-size: 8.8pt; font-weight: 600; border: none; background: transparent;")
            hl.addWidget(ml)
        if result.conflicts:
            cl = QLabel("Conflicts:  " + "  |  ".join(result.conflicts[:4]))
            cl.setWordWrap(True)
            cl.setStyleSheet("color: #fdba74; font-size: 8.8pt; border: none; background: transparent;")
            hl.addWidget(cl)
        lay.addWidget(hdr)

        lbl_choose = QLabel("Choose how Chameleon should resolve this safely (YaST-style solver):")
        lbl_choose.setStyleSheet("font-weight: 700; font-size: 9.8pt;")
        lay.addWidget(lbl_choose)

        self._btn_group = QButtonGroup(self)
        self._options = result.options
        risk_colors = {"safe": "#34d399", "moderate": "#fbbf24", "caution": "#f87171"}

        for idx, opt in enumerate(result.options):
            box = QFrame()
            box.setObjectName("AppCard")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(12, 9, 12, 9)
            bl.setSpacing(3)
            tag = "RECOMMENDED" if opt.recommended else opt.risk.upper()
            rrow = QHBoxLayout()
            safe_title = opt.title.replace("&", "&&")
            rb = QRadioButton(f"Solution {idx + 1}: {safe_title}")
            rb.setStyleSheet(f"font-weight: 700; color: {risk_colors.get(opt.risk, '#e4e2f5')};")
            if opt.recommended or (idx == 0 and not any(o.recommended for o in result.options)):
                rb.setChecked(True)
            self._btn_group.addButton(rb, idx)
            rrow.addWidget(rb, 1)
            tbadge = QLabel(tag)
            tbadge.setStyleSheet(
                f"color: {risk_colors.get(opt.risk, '#e4e2f5')}; border: 1px solid {risk_colors.get(opt.risk, '#64748b')}; "
                "border-radius: 7px; padding: 1px 7px; font-size: 7.4pt; font-weight: 800; background: transparent;"
            )
            rrow.addWidget(tbadge)
            bl.addLayout(rrow)
            dl = QLabel(opt.description)
            dl.setWordWrap(True)
            dl.setStyleSheet("font-size: 8.7pt; margin-left: 22px; opacity: 0.85;")
            bl.addWidget(dl)
            lay.addWidget(box)

        if result.raw_output:
            diag = QPlainTextEdit()
            diag.setReadOnly(True)
            diag.setFixedHeight(90)
            diag.setPlainText(result.raw_output[:2000])
            lay.addWidget(diag)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply = QPushButton("Apply Selected Resolution")
        btn_apply.setProperty("primary", "true")
        btn_apply.clicked.connect(self._apply)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_apply)
        lay.addLayout(btn_row)

    def _apply(self):
        idx = self._btn_group.checkedId()
        if 0 <= idx < len(self._options):
            self.chosen_option = self._options[idx]
            if self.chosen_option.action_kind == "cancel":
                self.reject()
                return
            self.accept()
        else:
            self.reject()


# ==============================================================================
# Optional AppImage Duplicate & Old-Version Cleanup / Consolidation Dialog
# ==============================================================================
class AppImageCleanupDialog(QDialog):
    def __init__(self, groups: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("AppImage Duplicate & Old-Version Cleanup (Optional)")
        _clamp_dialog_size(self, 820, 580, min_w=520, min_h=380)
        self.groups = groups
        self.selected_paths: list[str] = []
        self.consolidate_kept: bool = False
        self.permanent_delete: bool = False
        self._checks: list[tuple[QCheckBox, str, int]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        total_dups = sum(len(g["duplicates"]) for g in groups)
        total_bytes = sum(g["reclaimable_bytes"] for g in groups)

        banner = QFrame()
        banner.setObjectName("HeroBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 12, 16, 12)
        bl.setSpacing(4)
        bt = QLabel(f"Found {total_dups} Duplicate / Older AppImage(s) Across {len(groups)} App(s)")
        bt.setStyleSheet("color: #ffffff; font-size: 12.5pt; font-weight: 800; border: none; background: transparent;")
        bl.addWidget(bt)
        self.summary_lbl = QLabel(
            f"Up to <b>{format_bytes(total_bytes)}</b> can be reclaimed safely. "
            "The newest copy of each app is automatically protected and will NEVER be deleted."
        )
        self.summary_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setStyleSheet("color: #ede9fe; font-size: 9.2pt; border: none; background: transparent;")
        bl.addWidget(self.summary_lbl)
        lay.addWidget(banner)

        sel_row = QHBoxLayout()
        btn_all = QPushButton("Select All Duplicates")
        btn_all.clicked.connect(lambda: self._toggle_all(True))
        btn_none = QPushButton("Deselect All")
        btn_none.clicked.connect(lambda: self._toggle_all(False))
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch()
        self.selected_lbl = QLabel("")
        self.selected_lbl.setStyleSheet("font-weight: 700; color: #34d399;")
        sel_row.addWidget(self.selected_lbl)
        lay.addLayout(sel_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("ScrollCanvas")
        ilay = QVBoxLayout(inner)
        ilay.setContentsMargins(2, 4, 8, 8)
        ilay.setSpacing(10)

        for g in groups:
            card = QFrame()
            card.setObjectName("AppCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(5)
            keep = g["keep"]
            kl = QLabel(
                f"✓ <b>{g['app_name']}</b>  —  KEEPING newest: "
                f"<span style='color:#34d399'>{keep['name']}</span> ({format_bytes(keep['size'])})"
            )
            kl.setTextFormat(Qt.TextFormat.RichText)
            kl.setWordWrap(True)
            kl.setStyleSheet("border: none; background: transparent;")
            cl.addWidget(kl)

            for d in g["duplicates"]:
                chk = QCheckBox(
                    f"Remove: {d['name']}  ({format_bytes(d['size'])})  —  {d['reason']}  [{Path(d['path']).parent.name}/]"
                )
                chk.setChecked(True)
                chk.setToolTip(d["path"])
                chk.toggled.connect(self._update_counter)
                cl.addWidget(chk)
                self._checks.append((chk, d["path"], int(d["size"])))
            ilay.addWidget(card)

        ilay.addStretch()
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        self.chk_consolidate = QCheckBox("Also consolidate kept newest AppImages into ~/Applications (updates menu shortcuts automatically)")
        self.chk_consolidate.setChecked(False)
        lay.addWidget(self.chk_consolidate)

        self.chk_perm = QCheckBox("Permanently delete instead of moving to Desktop Trash (unchecked = safe & recoverable)")
        self.chk_perm.setChecked(False)
        lay.addWidget(self.chk_perm)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_run = QPushButton("Clean Up Selected Duplicates")
        self.btn_run.setProperty("primary", "true")
        self.btn_run.clicked.connect(self._confirm)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_run)
        lay.addLayout(btn_row)
        self._update_counter()

    def _toggle_all(self, checked: bool):
        for chk, _, _ in self._checks:
            chk.setChecked(checked)
        self._update_counter()

    def _update_counter(self):
        cnt = 0
        tot = 0
        for chk, _, sz in self._checks:
            if chk.isChecked():
                cnt += 1
                tot += sz
        self.selected_lbl.setText(f"Selected: {cnt} file(s) · {format_bytes(tot)}")
        self.btn_run.setEnabled(cnt > 0 or self.chk_consolidate.isChecked())

    def _confirm(self):
        self.selected_paths = [p for chk, p, _ in self._checks if chk.isChecked()]
        self.consolidate_kept = self.chk_consolidate.isChecked()
        self.permanent_delete = self.chk_perm.isChecked()
        if not self.selected_paths and not self.consolidate_kept:
            self.reject()
            return
        self.accept()


# ==============================================================================
# First-Run Theme Picker Dialog (System Theme vs ImagineOS Purple)
# ==============================================================================
class ThemeWelcomeDialog(QDialog):
    def __init__(self, distro_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Welcome to {__app_name__} — Choose Your Theme")
        self.setMinimumWidth(500)
        self.selected_theme = "system"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)

        hdr = QLabel(f"Welcome to {__app_name__}")
        hdr.setStyleSheet("font-size: 14.5pt; font-weight: 800;")
        lay.addWidget(hdr)

        sub = QLabel(
            f"Running on <b>{distro_name}</b>. Would you like Chameleon to match your running desktop's "
            "system theme, or use ImagineOS's signature dark-purple theme?<br/>"
            "<i>You can switch themes anytime in Sources &amp; Settings.</i>"
        )
        sub.setTextFormat(Qt.TextFormat.RichText)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.combo = QComboBox()
        self._keys = ["system", "imagineos_purple", "midnight_slate", "clean_light"]
        for k in self._keys:
            self.combo.addItem(THEME_LABELS[k], k)
        lay.addWidget(self.combo)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("Continue")
        btn_ok.setProperty("primary", "true")
        btn_ok.clicked.connect(self._confirm)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)

    def _confirm(self):
        self.selected_theme = str(self.combo.currentData() or "system")
        self.accept()


# ==============================================================================
# Community Repository Disclaimer Dialog (All 6 Linux Distro Families)
# ==============================================================================
class CommunityDisclaimerDialog(QDialog):
    def __init__(self, parent=None, family: str | None = None):
        super().__init__(parent)
        d = get_distro_info()
        self.family = family or d["family"]
        self.is_arch = self.family == "arch"
        aur_h = d.get("aur_helper") or "yay"

        copy_map = {
            "arch": (
                f"AUR ({aur_h}) Community Packages — Important Disclaimer",
                f"Unsupported Community Source — AUR (Arch User Repository via {aur_h})",
                f"AUR packages are community-submitted PKGBUILDs built locally using <b>{aur_h}</b>.<br/><br/>"
                "&bull; AUR packages are <b>NOT officially vetted or supported</b> by Arch, CachyOS, or ImagineOS.<br/>"
                "&bull; Outdated or broken PKGBUILDs can cause build failures or dependency conflicts.<br/>"
                "&bull; Prefer official repository packages (pacman), Flatpaks, or tracked AppImages whenever available.",
                "Don't show this AUR disclaimer again (can be re-enabled in Sources && Settings)",
            ),
            "debian": (
                "Pacstall Community Packages — Important Disclaimer",
                "Unsupported Community Source — Pacstall (Debian / Ubuntu)",
                "Pacstall installs community-maintained pacscripts (similar to the Arch AUR for Debian &amp; Ubuntu).<br/><br/>"
                "&bull; Pacstall packages are <b>community-maintained and NOT officially supported</b> by Debian or Ubuntu.<br/>"
                "&bull; Prefer official APT repositories, Flatpaks, or tracked AppImages whenever available.",
                "Don't show this Pacstall disclaimer again (can be re-enabled in Sources && Settings)",
            ),
            "fedora": (
                "Fedora COPR Community Repos — Important Disclaimer",
                "Unsupported Community Source — Fedora COPR",
                "COPR hosts third-party community RPM repositories built by individual contributors.<br/><br/>"
                "&bull; COPR repos are <b>NOT officially reviewed or supported</b> by Fedora.<br/>"
                "&bull; Prefer official Fedora repositories, Flatpaks, or tracked AppImages whenever available.",
                "Don't show this COPR disclaimer again (can be re-enabled in Sources && Settings)",
            ),
            "gentoo": (
                "Gentoo GURU Community Overlay — Important Disclaimer",
                "Unsupported Community Source — Gentoo GURU Overlay",
                "GURU is Gentoo's user-maintained community ebuild overlay.<br/><br/>"
                "&bull; GURU ebuilds are <b>community-maintained and not covered</b> by Gentoo's official security team.<br/>"
                "&bull; Prefer the official Gentoo Portage tree, Flatpaks, or tracked AppImages whenever available.",
                "Don't show this GURU disclaimer again (can be re-enabled in Sources && Settings)",
            ),
            "slackware": (
                "SlackBuilds.org (SBo) Community Scripts — Important Disclaimer",
                "Unsupported Community Source — SlackBuilds.org (SBo)",
                "SlackBuilds.org provides community build scripts compiled locally via sboinstall/sbopkg.<br/><br/>"
                "&bull; SBo scripts are <b>third-party community builds</b> and not part of official Slackware.<br/>"
                "&bull; Prefer official Slackware packages, Flatpaks, or tracked AppImages whenever available.",
                "Don't show this SlackBuilds disclaimer again (can be re-enabled in Sources && Settings)",
            ),
            "opensuse": (
                "OPI Community Repositories — Important Disclaimer",
                "Unsupported Community Source — OPI (OBS Package Installer)",
                "OPI searches and installs packages from third-party openSUSE Build Service (OBS) and "
                "community <b>home:</b> repositories (similar to the Arch AUR).<br/><br/>"
                "&bull; These packages are <b>NOT curated, tested, or officially supported</b> by ImagineOS.<br/>"
                "&bull; Community repos can occasionally introduce dependency conflicts, broken upgrades, or system instability.<br/>"
                "&bull; Prefer official openSUSE RPMs, Flatpaks, or tracked AppImages whenever available.",
                "Don't show this OPI disclaimer again (can be re-enabled in Sources && Settings)",
            ),
        }
        win_title, hdr_txt, body_txt, chk_txt = copy_map.get(self.family, copy_map["opensuse"])

        self.setWindowTitle(win_title)
        self.setMinimumWidth(540)
        self.dont_show_again = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(12)

        banner = QFrame()
        banner.setStyleSheet(
            "background-color: #451a03; border: 1px solid #f59e0b; border-radius: 10px; padding: 12px;"
        )
        bl = QVBoxLayout(banner)

        title = QLabel(hdr_txt)
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 11.2pt; font-weight: 700; color: #fde68a; border: none;")
        bl.addWidget(title)

        body = QLabel(body_txt)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setWordWrap(True)
        body.setStyleSheet("color: #fef3c7; border: none; margin-top: 4px;")
        bl.addWidget(body)
        layout.addWidget(banner)

        if self.family == "opensuse" and is_immutable_system():
            imm_note = QLabel(
                "Immutable Safety Note: On ImagineOS Immutable, OPI installs into a separate atomic "
                "Btrfs snapshot so you can roll back cleanly with 'imos rollback' if anything breaks."
            )
            imm_note.setWordWrap(True)
            imm_note.setStyleSheet(
                "background: #064e3b; border: 1px solid #34d399; border-radius: 6px; "
                "padding: 8px 10px; color: #a7f3d0; font-size: 9pt;"
            )
            layout.addWidget(imm_note)

        self.chk_dismiss = QCheckBox(chk_txt)
        layout.addWidget(self.chk_dismiss)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("I Understand — Continue")
        btn_ok.setProperty("primary", "true")
        btn_ok.clicked.connect(self._accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _accept(self):
        self.dont_show_again = self.chk_dismiss.isChecked()
        self.accept()


OpiDisclaimerDialog = CommunityDisclaimerDialog


class ElidedLabel(QLabel):
    """Single-line QLabel that dynamically elides with '…' so text never slices mid-character."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full_text = text
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        self._full_text = text
        super().setText(text)
        self._apply_elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        w = max(40, self.width() - 2)
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, w)
        super().setText(elided)


# ==============================================================================
# macOS App Store Unified App Tile (Source-Agnostic Card with Ratings & Pill)
# ==============================================================================
class StoreAppTile(QFrame):
    clicked_detail = pyqtSignal(object)
    action_requested = pyqtSignal(str, object)

    def __init__(self, item: AppItem, parent=None, scale: float = 1.0):
        super().__init__(parent)
        self.item = item
        self._scale = scale
        self._icon_size = _px(48, scale, lo=32)
        self._icon_radius = _px(11, scale, lo=8)
        self.setObjectName("StoreTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        pad_x = _px(11, scale, lo=7)
        pad_y = _px(10, scale, lo=6)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
        lay.setSpacing(_px(10, scale, lo=7))

        # Scaled Squircle App Icon
        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(self._icon_size, self._icon_size)
        self.icon_lbl.setPixmap(resolve_initial_pixmap(item, self._icon_size, self._icon_radius))
        self.icon_lbl.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        # Middle: Title, Tagline, Rating + Downloads + Source Pill
        mid = QVBoxLayout()
        mid.setSpacing(_px(3, scale, lo=2))

        title_row = QHBoxLayout()
        title_row.setSpacing(_px(5, scale, lo=3))
        t_lbl = ElidedLabel(item.name)
        t_lbl.setToolTip(item.name)
        t_lbl.setStyleSheet(f"font-size: {_sp(10.2, scale)}; font-weight: 700; color: #f8f5ff; background: transparent; border: none;")
        title_row.addWidget(t_lbl, 1)
        if item.verified:
            v_lbl = QLabel("✓")
            v_lbl.setToolTip("Verified publisher / official repository")
            v_lbl.setStyleSheet(
                f"background: #1d4ed8; color: #ffffff; border-radius: 7px; font-size: {_sp(7.4, scale)}; "
                "font-weight: 700; padding: 0px 4px; border: none;"
            )
            title_row.addWidget(v_lbl, 0)
        elif item.owner_mismatch:
            om_lbl = QLabel("⚠ 3rd-Party")
            om_tip = "Different owner/maintainer than upstream author"
            if item.repo_maintainer or item.upstream_author:
                om_tip = (
                    f"Repo publisher ({item.repo_maintainer or 'community'}) differs from "
                    f"upstream ({item.upstream_author or 'official author'})"
                )
            om_lbl.setToolTip(om_tip)
            om_lbl.setStyleSheet(
                f"background: #59260a; border: 1px solid #f59e0b; color: #fde68a; border-radius: 7px; "
                f"font-size: {_sp(7.0, scale)}; font-weight: 700; padding: 0px 5px;"
            )
            title_row.addWidget(om_lbl, 0)
        mid.addLayout(title_row)

        raw_sub = item.summary or item.developer or item.source_label
        s_lbl = ElidedLabel(raw_sub)
        s_lbl.setToolTip(raw_sub)
        s_lbl.setStyleSheet(f"font-size: {_sp(8.5, scale)}; color: #a6adc8; background: transparent; border: none;")
        mid.addWidget(s_lbl)

        # Metadata row: Star rating · Downloads/Popularity · Source Pill
        meta_row = QHBoxLayout()
        meta_row.setSpacing(_px(6, scale, lo=4))
        meta_row.setContentsMargins(0, 2, 0, 0)

        if item.rating > 0:
            r_lbl = QLabel(f"★ {item.rating:.1f}")
            r_lbl.setToolTip("Popularity rating derived from online install/star/vote metrics")
            r_lbl.setStyleSheet(f"color: #fbbf24; font-size: {_sp(8.1, scale)}; font-weight: 700; background: transparent; border: none;")
            meta_row.addWidget(r_lbl)

        if item.downloads_label:
            d_lbl = QLabel(item.downloads_label)
            d_lbl.setStyleSheet(f"color: #9399b2; font-size: {_sp(7.9, scale)}; background: transparent; border: none;")
            meta_row.addWidget(d_lbl)

        meta_row.addWidget(make_source_pill(item.source_type, scale=scale))
        if item.last_updated and scale >= 0.90:
            short_dt = item.last_updated.split(" ")[0]
            lu_lbl = QLabel(f"↻ {short_dt}")
            lu_lbl.setToolTip(f"Last updated: {item.last_updated}")
            lu_lbl.setStyleSheet(f"color: #7f849c; font-size: {_sp(7.4, scale)}; background: transparent; border: none;")
            meta_row.addWidget(lu_lbl)
        if item.alternates:
            alt_lbl = QLabel(f"+{len(item.alternates)}")
            alt_lbl.setToolTip("Available in additional package formats — click card to switch source")
            alt_lbl.setStyleSheet(
                f"color: #c084fc; font-size: {_sp(7.8, scale)}; font-weight: 700; background: transparent; border: none;"
            )
            meta_row.addWidget(alt_lbl)
        meta_row.addStretch()
        mid.addLayout(meta_row)

        lay.addLayout(mid, 1)

        # Right: macOS App Store GET / OPEN + secondary Remove buttons
        right_col = QVBoxLayout()
        right_col.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        right_col.setSpacing(3)

        if item.installed:
            btn = QPushButton("OPEN")
            btn.setProperty("pill", "installed")
            btn.setToolTip(f"Launch {item.name}")
            btn.clicked.connect(lambda: self.action_requested.emit("launch", self.item))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            right_col.addWidget(btn)

            btn_rm = QPushButton("Remove")
            btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rm.setToolTip(f"Remove {item.name}")
            btn_rm.setStyleSheet(
                "QPushButton { background: transparent; border: 1px solid #4c2330; color: #fca5a5; "
                f"border-radius: 10px; padding: 1px {_px(9, scale, lo=6)}px; font-size: {_sp(7.4, scale)}; font-weight: 600; min-height: {_px(19, scale, lo=15)}px; }}"
                "QPushButton:hover { background: #7f1d1d; border-color: #ef4444; color: #ffffff; }"
            )
            btn_rm.clicked.connect(lambda: self.action_requested.emit("remove", self.item))
            right_col.addWidget(btn_rm)
        else:
            btn = QPushButton("GET")
            btn.setProperty("pill", "get")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: self.action_requested.emit("install", self.item))
            right_col.addWidget(btn)

        if scale >= 0.80 and item.version and item.version not in ("Latest", "Latest Release", "GitHub Latest"):
            v_short = item.version[:10] + ("…" if len(item.version) > 10 else "")
            vl = QLabel(v_short)
            vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vl.setStyleSheet(f"color: #6c7086; font-size: {_sp(7.3, scale)}; background: transparent; border: none;")
            right_col.addWidget(vl)

        lay.addLayout(right_col)

    def set_icon_from_file(self, path: str) -> None:
        pm = QPixmap(path)
        if not pm.isNull():
            self.icon_lbl.setPixmap(make_squircle_pixmap(pm, self._icon_size, self._icon_radius))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked_detail.emit(self.item)
        super().mousePressEvent(event)


# ==============================================================================
# Cross-Machine Application & Data Backup / Migration / Import Wizard
# ==============================================================================
class _MigrationWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    done_scan = pyqtSignal(dict)
    done_export = pyqtSignal(bool, str, dict)
    done_import = pyqtSignal(object)

    def __init__(self, mode: str, **kwargs):
        super().__init__()
        self.mode = mode
        self.kwargs = kwargs

    def run(self):
        if self.mode == "scan":
            inv = collect_migration_inventory()
            self.done_scan.emit(inv)
        elif self.mode == "export":
            ok, msg, meta = export_migration_bundle(
                output_path=self.kwargs["output_path"],
                inventory=self.kwargs.get("inventory"),
                options=self.kwargs.get("options"),
                log_cb=self.log_line.emit,
                pct_cb=self.progress.emit,
            )
            self.done_export.emit(ok, msg, meta)
        elif self.mode == "import":
            rep = import_migration_bundle(
                bundle_path=self.kwargs["bundle_path"],
                options=self.kwargs.get("options"),
                log_cb=self.log_line.emit,
                pct_cb=self.progress.emit,
            )
            self.done_import.emit(rep)


class BackupMigrationDialog(QDialog):
    """Unified Export (Backup) & Import (Restore) wizard for migrating apps across computers."""

    def __init__(self, initial_tab: int = 0, import_path: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chameleon — Backup, Migrate & Import Apps")
        self.setMinimumSize(640, 480)
        _clamp_dialog_size(self, 780, 620)
        self._inventory: dict | None = None
        self._bundle_info: dict | None = None
        self._worker: _MigrationWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel("💾 Cross-Machine App Backup, Migration & Import")
        hdr.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #f5f3ff;")
        root.addWidget(hdr)

        sub = QLabel(
            "Export Flatpaks, AppImages, PWAs, Nix packages, Snaps, Native apps & user app data into a "
            "portable SHA-256-verified archive — and restore selectively on any other Linux computer."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a6adc8; font-size: 9pt;")
        root.addWidget(sub)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Tab 0: Backup / Export ----
        exp_page = QWidget()
        el = QVBoxLayout(exp_page)
        el.setSpacing(8)
        self.lbl_scan = QLabel("Scanning installed apps, Flatpaks, AppImages, PWAs, Nix & Snaps…")
        self.lbl_scan.setWordWrap(True)
        self.lbl_scan.setStyleSheet("color: #c4b5fd; font-weight: 600; font-size: 9.2pt;")
        el.addWidget(self.lbl_scan)

        self.chk_exp_fp = QCheckBox("Flatpaks & Flatpak remotes")
        self.chk_exp_fp.setChecked(True)
        self.chk_exp_fp_data = QCheckBox("Include Flatpak app data (~/.var/app, caches excluded)")
        self.chk_exp_fp_data.setChecked(True)
        self.chk_exp_ai = QCheckBox("Tracked AppImages & GitHub update URLs")
        self.chk_exp_ai.setChecked(True)
        self.chk_exp_ai_bin = QCheckBox("Bundle .AppImage binary files (uncheck for smaller repo-only backup)")
        self.chk_exp_ai_bin.setChecked(True)
        self.chk_exp_pwa = QCheckBox("Chameleon Web Apps (PWAs — Helium / LibreWolf)")
        self.chk_exp_pwa.setChecked(True)
        self.chk_exp_pwa_prof = QCheckBox("Include isolated PWA profiles (settings/bookmarks; logins require re-sign-in)")
        self.chk_exp_pwa_prof.setChecked(True)
        self.chk_exp_nix = QCheckBox("Nix packages & 3rd-party Nix flake sources")
        self.chk_exp_nix.setChecked(True)
        self.chk_exp_snap = QCheckBox("Snap packages")
        self.chk_exp_snap.setChecked(True)
        self.chk_exp_native = QCheckBox("Explicitly installed Native & Community packages (hardware drivers auto-excluded)")
        self.chk_exp_native.setChecked(True)
        self.chk_exp_cfgs = QCheckBox("Include ~/.config/<app> user configs (sensitive vaults & caches auto-excluded)")
        self.chk_exp_cfgs.setChecked(False)
        self.chk_exp_cham = QCheckBox("Include Chameleon Installer settings & registries")
        self.chk_exp_cham.setChecked(True)

        for cb in (
            self.chk_exp_fp,
            self.chk_exp_fp_data,
            self.chk_exp_ai,
            self.chk_exp_ai_bin,
            self.chk_exp_pwa,
            self.chk_exp_pwa_prof,
            self.chk_exp_nix,
            self.chk_exp_snap,
            self.chk_exp_native,
            self.chk_exp_cfgs,
            self.chk_exp_cham,
        ):
            el.addWidget(cb)

        out_row = QHBoxLayout()
        import platform as _plat
        import time as _tm
        default_name = f"chameleon-backup-{(_plat.node() or 'linux').split('.')[0]}-{_tm.strftime('%Y%m%d')}.tar.gz"
        self.ed_exp_path = QLineEdit(str(Path.home() / default_name))
        out_row.addWidget(QLabel("Save Bundle:"))
        out_row.addWidget(self.ed_exp_path, 1)
        btn_browse_exp = QPushButton("Browse…")
        btn_browse_exp.clicked.connect(self._browse_export_path)
        out_row.addWidget(btn_browse_exp)
        el.addLayout(out_row)

        exp_btns = QHBoxLayout()
        btn_rescan = QPushButton("↻ Rescan This PC")
        btn_rescan.clicked.connect(self._start_scan)
        exp_btns.addWidget(btn_rescan)
        exp_btns.addStretch()
        self.btn_run_export = QPushButton("💾 Create Migration Bundle")
        self.btn_run_export.setProperty("primary", "true")
        self.btn_run_export.clicked.connect(self._start_export)
        exp_btns.addWidget(self.btn_run_export)
        el.addLayout(exp_btns)
        self.tabs.addTab(exp_page, "Backup / Export This PC")

        # ---- Tab 1: Import / Restore ----
        imp_page = QWidget()
        il = QVBoxLayout(imp_page)
        il.setSpacing(8)
        in_row = QHBoxLayout()
        self.ed_imp_path = QLineEdit(import_path)
        self.ed_imp_path.setPlaceholderText("Select a chameleon-backup-*.tar.gz file from another computer…")
        in_row.addWidget(QLabel("Bundle File:"))
        in_row.addWidget(self.ed_imp_path, 1)
        btn_browse_imp = QPushButton("Browse…")
        btn_browse_imp.clicked.connect(self._browse_import_path)
        in_row.addWidget(btn_browse_imp)
        btn_inspect = QPushButton("Inspect")
        btn_inspect.clicked.connect(self._inspect_selected_bundle)
        in_row.addWidget(btn_inspect)
        il.addLayout(in_row)

        self.lbl_bundle_summary = QLabel("Choose a Chameleon backup bundle to inspect its contents and migration caveats.")
        self.lbl_bundle_summary.setWordWrap(True)
        self.lbl_bundle_summary.setStyleSheet("color: #c4b5fd; font-size: 9pt; font-weight: 600;")
        il.addWidget(self.lbl_bundle_summary)

        self.lbl_bundle_warnings = QLabel("")
        self.lbl_bundle_warnings.setWordWrap(True)
        self.lbl_bundle_warnings.setStyleSheet("color: #fbbf24; font-size: 8.6pt;")
        self.lbl_bundle_warnings.hide()
        il.addWidget(self.lbl_bundle_warnings)

        self.chk_imp_fp = QCheckBox("Restore Flatpaks & remotes")
        self.chk_imp_fp.setChecked(True)
        self.chk_imp_fp_data = QCheckBox("Restore Flatpak user data (~/.var/app, backs up existing first)")
        self.chk_imp_fp_data.setChecked(True)
        self.chk_imp_ai = QCheckBox("Restore AppImages (re-downloads matching arch automatically on cross-arch)")
        self.chk_imp_ai.setChecked(True)
        self.chk_imp_pwa = QCheckBox("Restore PWAs (auto-installs Helium / LibreWolf if missing)")
        self.chk_imp_pwa.setChecked(True)
        self.chk_imp_pwa_prof = QCheckBox("Restore isolated PWA profiles")
        self.chk_imp_pwa_prof.setChecked(True)
        self.chk_imp_nix = QCheckBox("Restore Nix packages & 3rd-party Nix sources")
        self.chk_imp_nix.setChecked(True)
        self.chk_imp_snap = QCheckBox("Restore Snap packages")
        self.chk_imp_snap.setChecked(True)
        self.chk_imp_native = QCheckBox("Restore Native packages (auto-mapped across distros, drivers excluded)")
        self.chk_imp_native.setChecked(True)
        self.chk_imp_cfgs = QCheckBox("Restore ~/.config/<app> user configs (existing configs backed up first)")
        self.chk_imp_cfgs.setChecked(False)
        self.chk_imp_cham = QCheckBox("Restore Chameleon Installer settings")
        self.chk_imp_cham.setChecked(True)

        for cb in (
            self.chk_imp_fp,
            self.chk_imp_fp_data,
            self.chk_imp_ai,
            self.chk_imp_pwa,
            self.chk_imp_pwa_prof,
            self.chk_imp_nix,
            self.chk_imp_snap,
            self.chk_imp_native,
            self.chk_imp_cfgs,
            self.chk_imp_cham,
        ):
            il.addWidget(cb)

        imp_btns = QHBoxLayout()
        self.btn_dry_import = QPushButton("Verify & Dry-Run")
        self.btn_dry_import.clicked.connect(lambda: self._start_import(dry_run=True))
        imp_btns.addWidget(self.btn_dry_import)
        imp_btns.addStretch()
        self.btn_run_import = QPushButton("⬇ Import & Restore Selected")
        self.btn_run_import.setProperty("primary", "true")
        self.btn_run_import.clicked.connect(lambda: self._start_import(dry_run=False))
        imp_btns.addWidget(self.btn_run_import)
        il.addLayout(imp_btns)
        self.tabs.addTab(imp_page, "Import / Restore Bundle")

        # ---- Tab 2: Important Caveats & Tips ----
        cav_page = QWidget()
        cl = QVBoxLayout(cav_page)
        cav_scroll = QScrollArea()
        cav_scroll.setWidgetResizable(True)
        cav_inner = QWidget()
        cil = QVBoxLayout(cav_inner)
        cil.setSpacing(8)
        for title, desc in MIGRATION_CAVEATS:
            card = QFrame()
            card.setStyleSheet("QFrame { background: #1e1c30; border: 1px solid #363052; border-radius: 8px; }")
            cdl = QVBoxLayout(card)
            cdl.setContentsMargins(10, 8, 10, 8)
            tl = QLabel(f"⚠ {title}")
            tl.setStyleSheet("color: #f5d0fe; font-weight: 700; font-size: 9.5pt; border: none;")
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet("color: #cbd5e1; font-size: 8.7pt; border: none;")
            cdl.addWidget(tl)
            cdl.addWidget(dl)
            cil.addWidget(card)
        cil.addStretch()
        cav_scroll.setWidget(cav_inner)
        cl.addWidget(cav_scroll)
        self.tabs.addTab(cav_page, "⚠ Caveats & Migration Tips")

        # Shared progress bar + log output
        self.prog = QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        root.addWidget(self.prog)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFixedHeight(105)
        root.addWidget(self.log_box)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        self.tabs.setCurrentIndex(initial_tab)
        if import_path:
            self._inspect_selected_bundle()
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(150, self._start_scan)

    def _append(self, line: str):
        self.log_box.appendPlainText(line)

    def _browse_export_path(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save Chameleon Backup Bundle", self.ed_exp_path.text(), "Backup Bundles (*.tar.gz)")
        if p:
            if not p.endswith(".tar.gz"):
                p += ".tar.gz"
            self.ed_exp_path.setText(p)

    def _browse_import_path(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open Chameleon Backup Bundle", str(Path.home()), "Backup Bundles (*.tar.gz)")
        if p:
            self.ed_imp_path.setText(p)
            self._inspect_selected_bundle()

    def _start_scan(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.lbl_scan.setText("Scanning installed apps, Flatpaks, AppImages, PWAs, Nix & Snaps…")
        w = _MigrationWorker("scan")
        w.done_scan.connect(self._on_scan_done)
        self._worker = w
        w.start()

    def _on_scan_done(self, inv: dict):
        self._inventory = inv
        fp_n = len(inv.get("flatpaks", []))
        fp_mb = sum(x.get("data_bytes", 0) for x in inv.get("flatpaks", [])) / (1024 * 1024)
        ai_n = len(inv.get("appimages", []))
        ai_mb = sum(x.get("size_bytes", 0) for x in inv.get("appimages", [])) / (1024 * 1024)
        pwa_n = len(inv.get("pwas", []))
        pwa_mb = sum(x.get("profile_bytes", 0) for x in inv.get("pwas", [])) / (1024 * 1024)
        nix_n = len(inv.get("nix_packages", []))
        snap_n = len(inv.get("snaps", []))
        nat_n = len(inv.get("native_packages", []))
        com_n = len(inv.get("community_packages", []))
        cfg_n = len(inv.get("app_configs", []))
        cfg_mb = sum(x.get("size_bytes", 0) for x in inv.get("app_configs", [])) / (1024 * 1024)

        self.lbl_scan.setText(
            f"Detected on {inv.get('source_host')} ({inv.get('source_distro')} · {inv.get('source_arch')}): "
            f"{fp_n} Flatpaks, {ai_n} AppImages, {pwa_n} PWAs, {nix_n} Nix, {snap_n} Snaps, {nat_n + com_n} Native/Community."
        )
        self.chk_exp_fp.setText(f"Flatpaks & remotes ({fp_n})")
        self.chk_exp_fp_data.setText(f"Include Flatpak app data (~/.var/app · ~{fp_mb:.1f} MiB, caches excluded)")
        self.chk_exp_ai.setText(f"Tracked AppImages & GitHub update URLs ({ai_n})")
        self.chk_exp_ai_bin.setText(f"Bundle .AppImage binary files (~{ai_mb:.1f} MiB)")
        self.chk_exp_pwa.setText(f"Chameleon Web Apps / PWAs ({pwa_n})")
        self.chk_exp_pwa_prof.setText(f"Include isolated PWA profiles (~{pwa_mb:.1f} MiB)")
        self.chk_exp_nix.setText(f"Nix packages ({nix_n}) & 3rd-party Nix sources ({len(inv.get('nix_sources', []))})")
        self.chk_exp_snap.setText(f"Snap packages ({snap_n})")
        self.chk_exp_native.setText(f"Native ({nat_n}) & Community ({com_n}) packages (hardware drivers auto-excluded)")
        self.chk_exp_cfgs.setText(f"Include ~/.config/<app> user configs ({cfg_n} dirs · ~{cfg_mb:.1f} MiB)")

    def _start_export(self):
        if self._worker is not None and self._worker.isRunning():
            return
        out_p = Path(self.ed_exp_path.text().strip() or str(Path.home() / "chameleon-backup.tar.gz")).expanduser()
        opts = BackupOptions(
            include_flatpaks=self.chk_exp_fp.isChecked(),
            include_flatpak_data=self.chk_exp_fp_data.isChecked(),
            include_appimages=self.chk_exp_ai.isChecked(),
            include_appimage_binaries=self.chk_exp_ai_bin.isChecked(),
            include_pwas=self.chk_exp_pwa.isChecked(),
            include_pwa_profiles=self.chk_exp_pwa_prof.isChecked(),
            include_nix=self.chk_exp_nix.isChecked(),
            include_snaps=self.chk_exp_snap.isChecked(),
            include_native=self.chk_exp_native.isChecked(),
            include_app_configs=self.chk_exp_cfgs.isChecked(),
            include_chameleon_settings=self.chk_exp_cham.isChecked(),
        )
        self.btn_run_export.setEnabled(False)
        self.prog.setValue(5)
        self._append(f"[*] Exporting migration bundle to {out_p}…")
        w = _MigrationWorker("export", output_path=out_p, inventory=self._inventory, options=opts)
        w.log_line.connect(self._append)
        w.progress.connect(self.prog.setValue)
        w.done_export.connect(self._on_export_done)
        self._worker = w
        w.start()

    def _on_export_done(self, ok: bool, msg: str, _meta: dict):
        self.btn_run_export.setEnabled(True)
        if ok:
            QMessageBox.information(self, "Backup Bundle Created", f"{msg}\n\nCopy this bundle to your new computer and open Chameleon → Backup & Migrate → Import / Restore.")
        else:
            QMessageBox.warning(self, "Backup Failed", msg)

    def _inspect_selected_bundle(self):
        p = Path(self.ed_imp_path.text().strip()).expanduser()
        ok, msg, info = inspect_migration_bundle(p)
        if not ok:
            self._bundle_info = None
            self.lbl_bundle_summary.setText(f"⚠ {msg}")
            self.lbl_bundle_warnings.hide()
            return
        self._bundle_info = info
        m = info["manifest"]
        self.lbl_bundle_summary.setText(
            f"✓ Source: {m.get('source_host')} · {m.get('source_distro')} ({m.get('source_arch')}) · {m.get('created_at')}\n"
            f"Contains: {len(m.get('flatpaks', []))} Flatpaks, {len(m.get('appimages', []))} AppImages, "
            f"{len(m.get('pwas', []))} PWAs, {len(m.get('nix_packages', []))} Nix, "
            f"{len(m.get('snaps', []))} Snaps, {len(m.get('native_packages', []))} Native."
        )
        warns = info.get("warnings") or []
        if warns:
            self.lbl_bundle_warnings.setText("⚠ Migration Notes:\n• " + "\n• ".join(warns))
            self.lbl_bundle_warnings.show()
        else:
            self.lbl_bundle_warnings.hide()

    def _start_import(self, dry_run: bool = False):
        if self._worker is not None and self._worker.isRunning():
            return
        p = Path(self.ed_imp_path.text().strip()).expanduser()
        if not p.is_file():
            QMessageBox.warning(self, "Select Bundle", "Please select a valid chameleon-backup-*.tar.gz file first.")
            return
        opts = ImportOptions(
            restore_flatpaks=self.chk_imp_fp.isChecked(),
            restore_flatpak_data=self.chk_imp_fp_data.isChecked(),
            restore_appimages=self.chk_imp_ai.isChecked(),
            restore_pwas=self.chk_imp_pwa.isChecked(),
            restore_pwa_profiles=self.chk_imp_pwa_prof.isChecked(),
            restore_nix=self.chk_imp_nix.isChecked(),
            restore_snaps=self.chk_imp_snap.isChecked(),
            restore_native=self.chk_imp_native.isChecked(),
            restore_app_configs=self.chk_imp_cfgs.isChecked(),
            restore_chameleon_settings=self.chk_imp_cham.isChecked(),
            dry_run=dry_run,
        )
        self.btn_run_import.setEnabled(False)
        self.btn_dry_import.setEnabled(False)
        self.prog.setValue(5)
        self._append(f"[*] {'Verifying (dry-run)' if dry_run else 'Importing'} bundle: {p}…")
        w = _MigrationWorker("import", bundle_path=p, options=opts)
        w.log_line.connect(self._append)
        w.progress.connect(self.prog.setValue)
        w.done_import.connect(self._on_import_done)
        self._worker = w
        w.start()

    def _on_import_done(self, report):
        self.btn_run_import.setEnabled(True)
        self.btn_dry_import.setEnabled(True)
        extra = ""
        if report.unmapped_native:
            extra += f"\n\nUnmapped cross-distro native packages ({len(report.unmapped_native)}): " + ", ".join(report.unmapped_native[:12])
        if report.skipped:
            extra += "\n\nSkipped:\n• " + "\n• ".join(report.skipped[:6])
        if report.failed:
            extra += "\n\nFailed:\n• " + "\n• ".join(report.failed[:6])
        QMessageBox.information(self, "Migration Import Summary", report.summary + extra)


# ==============================================================================
# Main Window (macOS App Store Architecture)
# ==============================================================================
class ChameleonMainWindow(QMainWindow):
    def __init__(self, initial_tab: int = 0):
        super().__init__()
        self.cfg = load_config()
        self.distro = get_distro_info()
        self.is_arch = self.distro["family"] == "arch"
        self.native_type = self.distro["native_type"]
        self.community_type = self.distro["community_type"]

        self._workers: list[QThread] = []
        self._active_worker = None
        self._active_action_info: tuple[str, AppItem] | None = None
        self._section_cache: dict[str, dict[str, list[AppItem]]] = {}
        self._icon_targets: dict[str, list[StoreAppTile]] = {}
        self._detail_icon_label: QLabel | None = None
        self._detail_icon_url: str = ""
        self._detail_shot_labels: dict[str, ClickableScreenshotLabel] = {}
        self._detail_shot_paths: dict[str, str] = {}
        self._detail_shots_box: QWidget | None = None
        self._spotlight_icon_label: QLabel | None = None
        self._spotlight_icon_url: str = ""
        self._prev_page_idx: int = 0
        self._current_detail_item: AppItem | None = None
        self._search_results: list[AppItem] = []
        self._pending_updates: list[UpdateItem] = []
        self._security_audit: SystemSecurityAudit | None = None
        self._installed_cache: tuple[list[AppItem], list[AppItem], list[AppItem]] = ([], [], [])
        self._instance_guard: SingleInstanceGuard | None = None

        self.setWindowTitle(f"{__app_name__} — Unified App Store & Updater")
        self.setWindowIcon(find_app_icon())
        self.setMinimumSize(680, 480)
        # Fit initial window cleanly within smaller laptop / MacBook Air / Steam Deck screens
        app_inst = QApplication.instance()
        scr = app_inst.primaryScreen() if app_inst is not None else None
        if scr is not None:
            ag = scr.availableGeometry()
            init_w = min(1320, max(680, int(ag.width() * 0.94)))
            init_h = min(820, max(480, int(ag.height() * 0.92)))
            self._screen_w, self._screen_h = ag.width(), ag.height()
        else:
            init_w, init_h = 1220, 800
            self._screen_w, self._screen_h = 1920, 1080
        self.resize(init_w, init_h)
        self._page_layouts: list[QVBoxLayout] = []
        self._sidebar_collapsed: bool = False
        self._ui_scale: float = compute_ui_scale(
            self._screen_w, self._screen_h, window_w=init_w, window_h=init_h, pref=str(self.cfg.get("ui_scale", "auto"))
        )
        self._last_grid_cols: int = 2
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(130)
        self._resize_timer.timeout.connect(self._on_responsive_relayout)

        root = QWidget()
        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        body = QWidget()
        blay = QHBoxLayout(body)
        blay.setContentsMargins(0, 0, 0, 0)
        blay.setSpacing(0)

        # ---- Left macOS App Store Sidebar (slim, scroll-safe, collapsible on small screens!) ----
        self.sidebar = QScrollArea()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setWidgetResizable(True)
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.sidebar.setFixedWidth(_px(214, self._ui_scale, lo=154))
        sb_inner = QWidget()
        sb_inner.setObjectName("Sidebar")
        self._sidebar_layout = QVBoxLayout(sb_inner)
        slay = self._sidebar_layout
        slay.setContentsMargins(_px(10, self._ui_scale, lo=7), _px(12, self._ui_scale, lo=7), _px(10, self._ui_scale, lo=7), _px(10, self._ui_scale, lo=7))
        slay.setSpacing(_px(6, self._ui_scale, lo=3))
        self.sidebar.setWidget(sb_inner)

        # Brand Header inside Sidebar
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        self._brand_ico = QLabel()
        b_ico_sz = _px(32, self._ui_scale, lo=24)
        self._brand_ico.setPixmap(find_app_icon().pixmap(b_ico_sz, b_ico_sz))
        brand_row.addWidget(self._brand_ico)
        b_col = QVBoxLayout()
        b_col.setSpacing(0)
        self._brand_title = QLabel("Chameleon")
        self._brand_title.setStyleSheet(f"font-size: {_sp(12.5, self._ui_scale)}; font-weight: 800; color: #f5f3ff;")
        self._brand_sub = QLabel("Unified App Store")
        self._brand_sub.setStyleSheet(f"font-size: {_sp(8.0, self._ui_scale)}; color: #a855f7; font-weight: 600;")
        b_col.addWidget(self._brand_title)
        b_col.addWidget(self._brand_sub)
        brand_row.addLayout(b_col)
        brand_row.addStretch()
        slay.addLayout(brand_row)

        # Search input pinned at top of sidebar (classic macOS App Store!)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("SidebarSearch")
        self.search_input.setPlaceholderText("Search apps, repo, URL…")
        self.search_input.returnPressed.connect(self._run_search)
        slay.addWidget(self.search_input)
        slay.addSpacing(4)

        # Navigation items (styled dynamically via themes.py!)
        self.nav_buttons: dict[str, QPushButton] = {}

        store_nav = [
            ("discover", "✦  Discover"),
            ("create", "✎  Create"),
            ("play", "▶  Play"),
            ("work", "◈  Work && Web"),
            ("develop", "⌘  Develop"),
        ]
        for key, label in store_nav:
            b = QPushButton(label)
            b.setProperty("nav", "true")
            b.clicked.connect(lambda _c=False, k=key: self._open_nav(k))
            slay.addWidget(b)
            self.nav_buttons[key] = b

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #2c2745; max-height: 1px; margin: 6px 4px;")
        slay.addWidget(sep)

        mgmt_nav = [
            ("updates", "↻  Updates"),
            ("security", "🛡  Security"),
            ("installed", "✓  My Apps"),
            ("sources", "⚙  Sources && Settings"),
            ("help", "?  Help && Guide"),
        ]
        for key, label in mgmt_nav:
            b = QPushButton(label)
            b.setProperty("nav", "true")
            b.clicked.connect(lambda _c=False, k=key: self._open_nav(k))
            slay.addWidget(b)
            self.nav_buttons[key] = b

        slay.addStretch()

        # Bottom Distro & Quick Actions Footer Card (compact 2-column grid saves ~100px vertical space!)
        sys_card = QFrame()
        sys_card.setObjectName("SysCard")
        scl = QVBoxLayout(sys_card)
        scl.setContentsMargins(6, 6, 6, 6)
        scl.setSpacing(5)
        dist_lbl = ElidedLabel(self.distro["pretty_name"])
        dist_lbl.setToolTip(self.distro["pretty_name"])
        dist_lbl.setStyleSheet(f"font-size: {_sp(8.8, self._ui_scale)}; font-weight: 700; border: none; background: transparent;")
        scl.addWidget(dist_lbl)
        ed_lbl = QLabel(f"{self.distro['native_label']} + {self.distro['community_label']} · Flatpak · AppImage")
        ed_lbl.setWordWrap(True)
        ed_lbl.setStyleSheet(f"font-size: {_sp(7.4, self._ui_scale)}; opacity: 0.78; border: none; background: transparent;")
        scl.addWidget(ed_lbl)

        qa_grid = QGridLayout()
        qa_grid.setContentsMargins(0, 2, 0, 0)
        qa_grid.setSpacing(4)
        qa_btn_style = f"font-size: {_sp(7.9, self._ui_scale)}; padding: 4px 5px;"

        btn_adopt_sb = QPushButton("+ Adopt")
        btn_adopt_sb.setToolTip("Adopt a local .AppImage file and auto-track its upstream releases")
        btn_adopt_sb.setStyleSheet(qa_btn_style)
        btn_adopt_sb.clicked.connect(self._adopt_appimage_dialog)
        qa_grid.addWidget(btn_adopt_sb, 0, 0)

        btn_clean_sb = QPushButton("Cleanup")
        btn_clean_sb.setToolTip("Find and remove older duplicate AppImage versions")
        btn_clean_sb.setStyleSheet(qa_btn_style)
        btn_clean_sb.clicked.connect(self._open_appimage_cleanup)
        qa_grid.addWidget(btn_clean_sb, 0, 1)

        self.btn_label_sb = QPushButton("🏷 Labels")
        self.btn_label_sb.setToolTip(
            "Scan existing Flatpak, AppImage & cross-distro Nix shortcuts and label them "
            "'ProgramName FPAK' / 'ProgramName AIMG' / 'ProgramName NIX' (with your permission — reversible anytime)."
        )
        self.btn_label_sb.setStyleSheet(qa_btn_style)
        self.btn_label_sb.clicked.connect(self._open_shortcut_labeler)
        qa_grid.addWidget(self.btn_label_sb, 1, 0)

        self.btn_self_upd_sb = QPushButton("↻ Update")
        self.btn_self_upd_sb.setToolTip(
            f"Check Chameleon Installer Update (current: v{__version__})\n"
            "Checks GitHub Releases for the latest Chameleon Installer & TUI package for your distro."
        )
        self.btn_self_upd_sb.setStyleSheet(qa_btn_style)
        self.btn_self_upd_sb.clicked.connect(lambda: self._check_self_update(manual=True))
        qa_grid.addWidget(self.btn_self_upd_sb, 1, 1)

        btn_backup_sb = QPushButton("💾 Backup & Migrate")
        btn_backup_sb.setToolTip(
            "Back up Flatpaks, AppImages, PWAs, Nix, Snaps, Native packages & app data into a portable "
            "migration bundle, or import a bundle from another computer."
        )
        btn_backup_sb.setStyleSheet(qa_btn_style)
        btn_backup_sb.clicked.connect(lambda: self._open_backup_migration(initial_tab=0))

        if self.distro.get("is_imagineos"):
            btn_su = QPushButton("↻ Updater")
            btn_su.setToolTip("Open Chameleon's integrated System Updater (RPMs, Flatpaks, AppImages, PWAs, Nix & Snap)")
            btn_su.setStyleSheet(qa_btn_style)
            btn_su.clicked.connect(self._launch_system_updater)
            qa_grid.addWidget(btn_su, 2, 0)
            self.btn_cockpit_sb = QPushButton("⚙ System Settings")
            self.btn_cockpit_sb.setToolTip("Open ImagineOS System Settings (Cockpit)")
            self.btn_cockpit_sb.setStyleSheet(qa_btn_style)
            self.btn_cockpit_sb.clicked.connect(self._open_cockpit)
            qa_grid.addWidget(self.btn_cockpit_sb, 2, 1)
            qa_grid.addWidget(btn_backup_sb, 3, 0, 1, 2)
            btn_tui_sb = QPushButton("⌘ Open Chameleon-TUI (Terminal)")
            btn_tui_sb.setToolTip("Reminder: Chameleon-TUI is also available — opens chameleon-tui in your default terminal!")
            btn_tui_sb.setStyleSheet(qa_btn_style)
            btn_tui_sb.clicked.connect(self._open_tui_in_terminal)
            qa_grid.addWidget(btn_tui_sb, 4, 0, 1, 2)
        else:
            qa_grid.addWidget(btn_backup_sb, 2, 0, 1, 2)
            btn_tui_sb = QPushButton("⌘ Open Chameleon-TUI (Terminal)")
            btn_tui_sb.setToolTip("Reminder: Chameleon-TUI is also available — opens chameleon-tui in your default terminal!")
            btn_tui_sb.setStyleSheet(qa_btn_style)
            btn_tui_sb.clicked.connect(self._open_tui_in_terminal)
            qa_grid.addWidget(btn_tui_sb, 3, 0, 1, 2)
        scl.addLayout(qa_grid)
        slay.addWidget(sys_card)
        self._last_grid_cols = self._grid_columns()

        blay.addWidget(self.sidebar)

        # ---- Main Content Column (Self-Update Banner + Stacked Views) ----
        content_col = QWidget()
        cclay = QVBoxLayout(content_col)
        cclay.setContentsMargins(0, 0, 0, 0)
        cclay.setSpacing(0)

        self.self_update_banner = QFrame()
        self.self_update_banner.setObjectName("SelfUpdateBanner")
        self.self_update_banner.setStyleSheet(
            "QFrame#SelfUpdateBanner { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #3b0764,stop:1 #581c87); "
            "border-bottom: 1px solid #a855f7; }"
        )
        sub_lay = QHBoxLayout(self.self_update_banner)
        sub_lay.setContentsMargins(18, 7, 14, 7)
        sub_lay.setSpacing(10)
        self.self_update_lbl = QLabel("")
        self.self_update_lbl.setWordWrap(True)
        self.self_update_lbl.setStyleSheet("color: #f5f3ff; font-size: 9pt; font-weight: 700; background: transparent; border: none;")
        sub_lay.addWidget(self.self_update_lbl, 1)
        self.btn_self_upd_now = QPushButton("Update Chameleon Now")
        self.btn_self_upd_now.setProperty("primary", "true")
        self.btn_self_upd_now.setStyleSheet("font-size: 8.5pt; padding: 4px 12px;")
        self.btn_self_upd_now.clicked.connect(lambda: self._apply_updates("self_update"))
        sub_lay.addWidget(self.btn_self_upd_now)
        self.btn_self_upd_notes = QPushButton("Release Notes")
        self.btn_self_upd_notes.setStyleSheet("font-size: 8.3pt; padding: 4px 10px;")
        self.btn_self_upd_notes.clicked.connect(self._open_self_update_notes)
        sub_lay.addWidget(self.btn_self_upd_notes)
        btn_sub_close = QPushButton("✕")
        btn_sub_close.setFixedWidth(26)
        btn_sub_close.setStyleSheet("font-size: 8.5pt; padding: 3px;")
        btn_sub_close.clicked.connect(self.self_update_banner.hide)
        sub_lay.addWidget(btn_sub_close)
        self.self_update_banner.hide()
        self._self_update_info: SelfUpdateInfo | None = None
        self._last_update_mode: str = ""
        self._auto_self_upd_attempted_ver: str = ""
        self._auto_restart_scheduled: bool = False
        cclay.addWidget(self.self_update_banner)

        # ---- Main Stacked Views ----
        # 0: Storefront (Discover/Create/Play/Work/Develop)
        # 1: Search Results
        # 2: App Detail Sheet
        # 3: Updates
        # 4: Installed (My Apps)
        # 5: Sources & Settings
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_storefront_page())  # 0
        self.stack.addWidget(self._build_search_page())      # 1
        self.stack.addWidget(self._build_detail_page())      # 2
        self.stack.addWidget(self._build_updates_page())     # 3
        self.stack.addWidget(self._build_installed_page())   # 4
        self.stack.addWidget(self._build_sources_page())     # 5
        self.stack.addWidget(self._build_help_page())        # 6
        self.stack.addWidget(self._build_security_page())    # 7
        cclay.addWidget(self.stack, 1)
        blay.addWidget(content_col, 1)

        root_lay.addWidget(body, 1)

        # ---- Bottom Collapsible Activity / Console Bar ----
        drawer = QFrame()
        drawer.setStyleSheet("background-color: #151324; border-top: 1px solid #2b2744;")
        dlay = QVBoxLayout(drawer)
        dlay.setContentsMargins(14, 7, 14, 7)
        dlay.setSpacing(6)

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.btn_toggle_sidebar = QPushButton("☰")
        self.btn_toggle_sidebar.setToolTip("Hide / show sidebar for extra screen width (Ctrl+B)")
        self.btn_toggle_sidebar.setStyleSheet("font-size: 9pt; padding: 3px 8px;")
        self.btn_toggle_sidebar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        status_row.addWidget(self.btn_toggle_sidebar)

        self.status_lbl = ElidedLabel(f"Ready — {get_edition_summary()}")
        self.status_lbl.setStyleSheet("color: #d8b4fe; font-weight: 600; font-size: 8.8pt;")
        status_row.addWidget(self.status_lbl, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        status_row.addWidget(self.progress_bar)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setProperty("danger", "true")
        self.btn_cancel.hide()
        self.btn_cancel.clicked.connect(self._cancel_active_worker)
        status_row.addWidget(self.btn_cancel)

        self.btn_auth_lock = QPushButton("🔓 Session Unlocked · Lock")
        self.btn_auth_lock.setToolTip(
            "Your single administrator password is active across System, AUR, Flatpak, Snap & Repo operations.\n"
            "Click to lock immediately (also locks automatically after 15 min AFK or on exit)."
        )
        self.btn_auth_lock.setStyleSheet(
            "QPushButton { background: #14362a; border: 1px solid #10b981; color: #a7f3d0; "
            "border-radius: 10px; font-size: 8.2pt; font-weight: 700; padding: 3px 10px; }"
            "QPushButton:hover { background: #7f1d1d; border-color: #ef4444; color: #ffffff; }"
        )
        self.btn_auth_lock.clicked.connect(self._lock_auth_session)
        self.btn_auth_lock.hide()
        status_row.addWidget(self.btn_auth_lock)

        self.btn_toggle_log = QPushButton("Show Console")
        self.btn_toggle_log.setStyleSheet("font-size: 8.5pt; padding: 4px 10px;")
        self.btn_toggle_log.clicked.connect(self._toggle_console)
        status_row.addWidget(self.btn_toggle_log)
        dlay.addLayout(status_row)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFixedHeight(140)
        self.console.hide()
        dlay.addWidget(self.console)

        root_lay.addWidget(drawer)
        self.setCentralWidget(root)

        # Open requested initial view
        tab_map = {0: "discover", 1: "updates", 2: "installed", 3: "sources", 4: "security"}
        self._open_nav(tab_map.get(initial_tab, "discover"))

        # If Chameleon just auto-restarted from an immutable user-space overlay self-update, inform the user
        # clearly that Chameleon updated live while any other system/OS changes still require a reboot.
        imm_notice = consume_immutable_update_notice()
        if imm_notice:
            n_ver = str(imm_notice.get("version") or __version__)
            n_lbl = str(imm_notice.get("immutable_label") or self.distro.get("immutable_label") or "Immutable Linux")
            self.self_update_lbl.setText(
                f"✓ Chameleon updated automatically to v{n_ver} via live user-space overlay "
                f"({n_lbl}). Note: any other OS/system package changes still require a reboot to activate."
            )
            self.btn_self_upd_now.hide()
            self.btn_self_upd_notes.hide()
            self.self_update_banner.show()
            self._set_status(
                f"Chameleon v{n_ver} active live (immutable overlay) — reboot still required for other system updates."
            )
        else:
            sil_notice = consume_silent_update_notice()
            if sil_notice:
                n_ver = str(sil_notice.get("version") or __version__)
                self._set_status(f"✓ Chameleon automatically updated to v{n_ver}!")
                self.btn_self_upd_sb.setText(f"✓ v{n_ver.split('-')[0]}")

        # Quietly auto-discover any existing AppImages on the system & attach repos in the background
        QTimer.singleShot(2500, self._background_appimage_discover)
        # Quietly check GitHub Releases for a newer Chameleon Installer build on any distro
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(3500, lambda: self._check_self_update(manual=False))

    def _community_cfg_keys(self) -> tuple[str, str]:
        ct = self.community_type
        return (f"{ct}_disclaimer_dismissed", f"{ct}_search_enabled")

    # ------------------------------------------------------------------
    # Page 0: Storefront (Discover / Create / Play / Work / Develop)
    # ------------------------------------------------------------------
    def _build_storefront_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.store_inner = QWidget()
        self.store_inner.setObjectName("ScrollCanvas")
        self.store_layout = QVBoxLayout(self.store_inner)
        sc = self._ui_scale
        self.store_layout.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(20, sc, lo=10))
        self.store_layout.setSpacing(_px(15, sc, lo=9))
        self._page_layouts.append(self.store_layout)
        scroll.setWidget(self.store_inner)
        return scroll

    def _load_storefront(self, section: str):
        self._icon_targets.clear()
        if section in self._section_cache:
            self._render_storefront(section, self._section_cache[section])
            return
        self._clear_layout(self.store_layout)
        self._add_hero_or_section_header(section)
        loading = QLabel("Loading live apps, icons & popularity ratings…")
        loading.setStyleSheet("color: #a6adc8; padding: 18px 4px; font-size: 10pt;")
        self.store_layout.addWidget(loading)
        self.store_layout.addStretch()

        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        w = StorefrontWorker(section)
        w.finished_section.connect(self._on_storefront_loaded)
        self._track_worker(w)
        w.start()

    def _on_storefront_loaded(self, section: str, shelves: dict):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        self._section_cache[section] = shelves
        if self.stack.currentIndex() == 0:
            self._render_storefront(section, shelves)

    def _add_hero_or_section_header(self, section: str, spotlight: AppItem | None = None):
        if section == "discover":
            sc = self._ui_scale
            hero = QFrame()
            hero.setObjectName("HeroBanner")
            hl = QHBoxLayout(hero)
            hl.setContentsMargins(_px(20, sc, lo=12), _px(16, sc, lo=10), _px(20, sc, lo=12), _px(16, sc, lo=10))
            hl.setSpacing(_px(16, sc, lo=10))

            left = QVBoxLayout()
            left.setSpacing(_px(5, sc, lo=3))
            eye = QLabel("FEATURED  ·  UNIFIED LINUX APP STORE")
            eye.setStyleSheet(f"color: #ddd6fe; font-size: {_sp(7.8, sc)}; font-weight: 800; letter-spacing: 1.4px; border: none; background: transparent;")
            left.addWidget(eye)
            h1 = QLabel("Every App. Every Format. One Store.")
            h1.setWordWrap(True)
            h1.setStyleSheet(f"color: #ffffff; font-size: {_sp(16.5, sc)}; font-weight: 800; border: none; background: transparent;")
            left.addWidget(h1)
            native_name = self.distro["native_label"]
            comm_name = self.distro["community_label"]
            sub = QLabel(
                f"Discover, install, and keep apps up to date across <b>{native_name}</b>, <b>Flatpak</b>, "
                f"<b>AppImages</b>, and <b>{comm_name}</b> — with live ratings, downloads, and clear source labels."
            )
            sub.setTextFormat(Qt.TextFormat.RichText)
            sub.setWordWrap(True)
            sub.setStyleSheet(f"color: #ede9fe; font-size: {_sp(9.2, sc)}; border: none; background: transparent;")
            left.addWidget(sub)

            quick_row = QHBoxLayout()
            quick_row.setSpacing(_px(8, sc, lo=5))
            for lbl, q in (("Gaming", "steam"), ("Creative", "blender"), ("Browsers", "firefox"), ("AppImages", "appimage")):
                qb = QPushButton(lbl)
                qb.setProperty("hero", "true")
                qb.setCursor(Qt.CursorShape.PointingHandCursor)
                qb.clicked.connect(lambda _c=False, query=q: self._quick_search(query))
                quick_row.addWidget(qb)
            quick_row.addStretch()
            left.addLayout(quick_row)
            hl.addLayout(left, 1)

            if spotlight and self._content_width() >= 960 and self.height() >= 760:
                spot = QFrame()
                spot.setFixedWidth(_px(236, sc, lo=184))
                spot.setStyleSheet(
                    "background: rgba(17, 16, 29, 0.72); border: 1px solid rgba(221,214,254,0.32); border-radius: 14px;"
                )
                sl = QVBoxLayout(spot)
                sl.setContentsMargins(_px(14, sc, lo=10), _px(12, sc, lo=9), _px(14, sc, lo=10), _px(12, sc, lo=9))
                sl.setSpacing(6)
                sp_tag = QLabel("TOP PICK TODAY")
                sp_tag.setStyleSheet(f"color: #a7f3d0; font-size: {_sp(7.5, sc)}; font-weight: 800; border: none; background: transparent;")
                sl.addWidget(sp_tag)
                sp_row = QHBoxLayout()
                sp_ico = QLabel()
                sp_sz = _px(44, sc, lo=32)
                sp_ico.setFixedSize(sp_sz, sp_sz)
                sp_ico.setPixmap(resolve_initial_pixmap(spotlight, sp_sz, _px(10, sc, lo=7)))
                sp_ico.setStyleSheet("border: none; background: transparent;")
                self._spotlight_icon_label = sp_ico
                self._spotlight_icon_url = spotlight.icon_url
                sp_row.addWidget(sp_ico)
                sp_col = QVBoxLayout()
                sp_nm = QLabel(spotlight.name)
                sp_nm.setStyleSheet(f"color: #ffffff; font-weight: 700; font-size: {_sp(10.5, sc)}; border: none; background: transparent;")
                sp_mt = QLabel(f"★ {spotlight.rating:.1f}  ·  {spotlight.downloads_label}")
                sp_mt.setStyleSheet(f"color: #fbbf24; font-size: {_sp(8.2, sc)}; font-weight: 600; border: none; background: transparent;")
                sp_col.addWidget(sp_nm)
                sp_col.addWidget(sp_mt)
                sp_row.addLayout(sp_col, 1)
                sl.addLayout(sp_row)
                sp_btn = QPushButton("View App")
                sp_btn.setProperty("pill", "get")
                sp_btn.clicked.connect(lambda: self._open_detail(spotlight))
                sl.addWidget(sp_btn, alignment=Qt.AlignmentFlag.AlignRight)
                hl.addWidget(spot)

            self.store_layout.addWidget(hero)
        else:
            sc = self._ui_scale
            titles = {
                "create": ("Create", "Design, 3D modeling, video editing, music & publishing apps."),
                "play": ("Play", "Gaming platforms, launchers, emulators & performance overlays."),
                "work": ("Work & Web", "Browsers, office suites, note-taking, email & communication."),
                "develop": ("Develop", "Editors, IDEs, containers, terminals & system utilities."),
            }
            t, sub = titles.get(section, (section.title(), ""))
            hdr_box = QWidget()
            hdr_box.setStyleSheet("background: transparent;")
            hbl = QVBoxLayout(hdr_box)
            hbl.setContentsMargins(0, 0, 0, 2)
            hbl.setSpacing(4)
            hdr = QLabel(t)
            hdr.setStyleSheet(f"font-size: {_sp(20.0, sc)}; font-weight: 800; color: #f5f3ff; background: transparent;")
            hbl.addWidget(hdr)
            if sub:
                sl = QLabel(sub)
                sl.setWordWrap(True)
                sl.setStyleSheet(f"color: #a6adc8; font-size: {_sp(10.0, sc)}; background: transparent;")
                hbl.addWidget(sl)
            self.store_layout.addWidget(hdr_box)

    def _render_storefront(self, section: str, shelves: dict[str, list[AppItem]]):
        self._clear_layout(self.store_layout)
        self._icon_targets.clear()
        self._spotlight_icon_label = None
        self._spotlight_icon_url = ""
        first_list = next(iter(shelves.values()), []) if shelves else []
        spotlight = first_list[0] if first_list else None
        self._add_hero_or_section_header(section, spotlight=spotlight)

        icon_urls: list[str] = []
        if not shelves or all(len(v) == 0 for v in shelves.values()):
            empty = QLabel(
                "Offline or catalog temporarily unreachable — use the Search box on the left to search "
                "your local repositories, installed Flatpaks, or paste a GitHub owner/repo!"
            )
            empty.setWordWrap(True)
            empty.setStyleSheet("color: #a6adc8; padding: 20px 0;")
            self.store_layout.addWidget(empty)
            self.store_layout.addStretch()
            return

        cols = self._grid_columns()
        self._last_grid_cols = cols
        sc = self._ui_scale
        for shelf_title, items in shelves.items():
            if not items:
                continue
            sh_lbl = QLabel(shelf_title)
            sh_lbl.setStyleSheet(f"font-size: {_sp(13.0, sc)}; font-weight: 700; color: #f3e8ff; margin-top: 4px;")
            self.store_layout.addWidget(sh_lbl)

            grid_w = QWidget()
            grid_w.setStyleSheet("background: transparent;")
            grid = QGridLayout(grid_w)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(_px(12, sc, lo=8))
            grid.setVerticalSpacing(_px(10, sc, lo=7))
            for c_idx in range(cols):
                grid.setColumnStretch(c_idx, 1)

            for idx, it in enumerate(items):
                tile = StoreAppTile(it, scale=sc)
                tile.clicked_detail.connect(self._open_detail)
                tile.action_requested.connect(self._handle_card_action)
                grid.addWidget(tile, idx // cols, idx % cols)
                if it.icon_url:
                    icon_urls.append(it.icon_url)
                    self._icon_targets.setdefault(it.icon_url, []).append(tile)

            self.store_layout.addWidget(grid_w)

        self.store_layout.addStretch()
        self._start_icon_fetch(icon_urls)

    # ------------------------------------------------------------------
    # Page 1: Unified Search Results (macOS App Store Grid + Source Chips)
    # ------------------------------------------------------------------
    def _build_search_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(14, sc, lo=8))
        lay.setSpacing(_px(11, sc, lo=7))
        self._page_layouts.append(lay)

        hdr_row = QHBoxLayout()
        self.search_title_lbl = QLabel("Search Results")
        self.search_title_lbl.setStyleSheet("font-size: 17pt; font-weight: 800; color: #f5f3ff;")
        hdr_row.addWidget(self.search_title_lbl)
        hdr_row.addStretch()
        self.search_count_lbl = QLabel("")
        self.search_count_lbl.setStyleSheet("color: #9399b2; font-size: 9.2pt;")
        hdr_row.addWidget(self.search_count_lbl)
        lay.addLayout(hdr_row)

        # Source filter chips (clear labeling while keeping tiles uniform!)
        chip_row = QHBoxLayout()
        chip_row.setSpacing(8)
        lbl_f = QLabel("Filter Sources:")
        lbl_f.setStyleSheet("color: #a6adc8; font-weight: 600; font-size: 9pt;")
        chip_row.addWidget(lbl_f)

        _, comm_en_key = self._community_cfg_keys()
        comm_enabled = bool(self.cfg.get(comm_en_key, False))

        self.source_chips: dict[str, QPushButton] = {}
        chip_defs = [
            (self.native_type, self.distro["native_label"], True, "true"),
            ("flatpak", "Flatpak", True, "true"),
            ("appimage", "AppImage", True, "true"),
            ("pwa", "Web Apps (PWA)", bool(self.cfg.get("include_pwa_search", True)), "true"),
        ]
        if self.native_type != "nix":
            chip_defs.append(("nix", "Nix · Nixpkgs", bool(self.cfg.get("include_nix_search", True)), "true"))
        snap_visible = should_show_snaps(self.cfg)
        chip_defs.append(("snap", "Snap", snap_visible, "true"))
        chip_defs.append((self.community_type, self.distro["community_label"], comm_enabled, "community"))
        for key, text, initial_checked, chip_style in chip_defs:
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setChecked(initial_checked)
            btn.setProperty("chip", chip_style)
            btn.setProperty("checked", "true" if initial_checked else "false")
            btn.clicked.connect(lambda checked, k=key: self._on_source_chip_toggled(k, checked))
            if key == "snap":
                btn.setVisible(snap_visible)
            chip_row.addWidget(btn)
            self.source_chips[key] = btn
        chip_row.addStretch()
        lay.addLayout(chip_row)

        self.opi_banner = QFrame()
        self.opi_banner.setStyleSheet(
            "background-color: #361d09; border: 1px solid #d97706; border-radius: 8px; padding: 6px 10px;"
        )
        obl = QHBoxLayout(self.opi_banner)
        obl.setContentsMargins(6, 2, 6, 2)
        warn_msg = (
            f"AUR Community Search Enabled ({self.distro['aur_helper']}) — User-submitted PKGBUILDs are unsupported and can cause conflicts."
            if self.is_arch
            else "OPI Community Search Enabled — OBS/home: packages are community-maintained and unsupported by ImagineOS."
        )
        opi_txt = QLabel(warn_msg)
        opi_txt.setStyleSheet("color: #fde68a; font-size: 8.6pt; border: none;")
        obl.addWidget(opi_txt, 1)
        self.opi_banner.setVisible(comm_enabled)
        lay.addWidget(self.opi_banner)

        self.results_scroll = QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_inner = QWidget()
        self.results_inner.setObjectName("ScrollCanvas")
        self.results_layout = QVBoxLayout(self.results_inner)
        self.results_layout.setContentsMargins(0, 4, 4, 12)
        self.results_layout.setSpacing(10)
        self.results_scroll.setWidget(self.results_inner)
        lay.addWidget(self.results_scroll, 1)
        return page

    # ------------------------------------------------------------------
    # Page 2: macOS App Store App Detail Sheet
    # ------------------------------------------------------------------
    def _build_detail_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail_inner = QWidget()
        self.detail_inner.setObjectName("ScrollCanvas")
        self.detail_layout = QVBoxLayout(self.detail_inner)
        sc = self._ui_scale
        self.detail_layout.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(20, sc, lo=10))
        self.detail_layout.setSpacing(_px(14, sc, lo=9))
        self._page_layouts.append(self.detail_layout)
        scroll.setWidget(self.detail_inner)
        return scroll

    def _open_detail(self, item: AppItem):
        if self.stack.currentIndex() != 2:
            self._prev_page_idx = self.stack.currentIndex()
        self._current_detail_item = item
        self._render_detail_view(item)
        self.stack.setCurrentIndex(2)

        w = DetailEnrichWorker(item)
        w.finished_detail.connect(self._on_detail_enriched)
        self._track_worker(w)
        w.start()

    def _on_detail_enriched(self, enriched: AppItem):
        if self._current_detail_item and self._current_detail_item.id == enriched.id:
            self._current_detail_item = enriched
            self._render_detail_view(enriched)

    def _render_detail_view(self, item: AppItem):
        self._clear_layout(self.detail_layout)
        self._detail_shot_labels.clear()
        self._detail_shot_paths.clear()
        self._detail_shots_box = None

        top_bar = QHBoxLayout()
        btn_back = QPushButton("← Back")
        btn_back.clicked.connect(lambda: self.stack.setCurrentIndex(self._prev_page_idx))
        top_bar.addWidget(btn_back)
        top_bar.addStretch()
        self.detail_layout.addLayout(top_bar)

        # Header Card (macOS App Store scaled icon + title + developer + GET/Open pill)
        sc = self._ui_scale
        hdr_card = QFrame()
        hdr_card.setObjectName("DetailCard")
        hl = QHBoxLayout(hdr_card)
        hl.setContentsMargins(_px(22, sc, lo=12), _px(20, sc, lo=12), _px(22, sc, lo=12), _px(20, sc, lo=12))
        hl.setSpacing(_px(18, sc, lo=11))

        d_ico_sz = _px(88, sc, lo=56)
        self._detail_icon_size = d_ico_sz
        self._detail_icon_radius = _px(18, sc, lo=12)
        self._detail_icon_label = QLabel()
        self._detail_icon_label.setFixedSize(d_ico_sz, d_ico_sz)
        self._detail_icon_label.setPixmap(resolve_initial_pixmap(item, d_ico_sz, self._detail_icon_radius))
        self._detail_icon_label.setStyleSheet("background: transparent; border: none;")
        self._detail_icon_url = item.icon_url
        hl.addWidget(self._detail_icon_label)

        mid = QVBoxLayout()
        mid.setSpacing(_px(5, sc, lo=3))
        nm_row = QHBoxLayout()
        nm = QLabel(item.name)
        nm.setStyleSheet(f"font-size: {_sp(18.0, sc)}; font-weight: 800; color: #ffffff; background: transparent; border: none;")
        nm_row.addWidget(nm)
        sec_rep_hdr = item.extra.get("security_report")
        own_st_hdr = getattr(sec_rep_hdr, "ownership_status", "") if sec_rep_hdr is not None else ""
        if item.verified:
            vb = QLabel("✓ Verified Upstream")
            vb.setFixedHeight(_px(22, sc, lo=18))
            vb.setStyleSheet(
                "background: #1d4ed8; color: #ffffff; border-radius: 11px; padding: 0px 10px; "
                f"font-size: {_sp(8.2, sc)}; font-weight: 700; border: none;"
            )
            nm_row.addWidget(vb, 0, Qt.AlignmentFlag.AlignVCenter)
        elif own_st_hdr == "orphaned":
            ob = QLabel("⚠ Orphaned AUR")
            ob.setFixedHeight(_px(22, sc, lo=18))
            ob.setToolTip("No active maintainer on AUR — higher supply-chain risk")
            ob.setStyleSheet(
                "background: #7f1d1d; border: 1px solid #ef4444; color: #fecaca; border-radius: 11px; padding: 0px 10px; "
                f"font-size: {_sp(8.2, sc)}; font-weight: 700;"
            )
            nm_row.addWidget(ob, 0, Qt.AlignmentFlag.AlignVCenter)
        elif item.owner_mismatch or own_st_hdr == "different_owner":
            mb = QLabel("⚠ Different Owner / 3rd-Party")
            mb.setFixedHeight(_px(22, sc, lo=18))
            mb.setToolTip(
                getattr(sec_rep_hdr, "ownership_note", "")
                or "Repo publisher/maintainer differs from the upstream author"
            )
            mb.setStyleSheet(
                "background: #59260a; border: 1px solid #f59e0b; color: #fde68a; border-radius: 11px; padding: 0px 10px; "
                f"font-size: {_sp(8.2, sc)}; font-weight: 700;"
            )
            nm_row.addWidget(mb, 0, Qt.AlignmentFlag.AlignVCenter)
        elif own_st_hdr == "distro_maintained":
            db = QLabel("Distro-Maintained")
            db.setFixedHeight(_px(22, sc, lo=18))
            db.setToolTip(getattr(sec_rep_hdr, "ownership_note", "") or "Maintained by official distro packagers")
            db.setStyleSheet(
                "background: #172d4a; border: 1px solid #38bdf8; color: #bae6fd; border-radius: 11px; padding: 0px 10px; "
                f"font-size: {_sp(8.2, sc)}; font-weight: 700;"
            )
            nm_row.addWidget(db, 0, Qt.AlignmentFlag.AlignVCenter)
        nm_row.addStretch()
        mid.addLayout(nm_row)

        dev_txt = item.developer or item.repo_or_remote or item.source_label
        dev_lbl = QLabel(dev_txt)
        dev_lbl.setStyleSheet(f"color: #c084fc; font-size: {_sp(10.0, sc)}; font-weight: 600; background: transparent; border: none;")
        mid.addWidget(dev_lbl)

        sub_lbl = QLabel(item.summary)
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet(f"color: #bac2de; font-size: {_sp(9.6, sc)}; background: transparent; border: none;")
        mid.addWidget(sub_lbl)

        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        act_row.setContentsMargins(0, 6, 0, 0)
        if item.installed:
            btn_open = QPushButton("Open")
            btn_open.setProperty("primary", "true")
            btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_open.setStyleSheet("border-radius: 16px; padding: 7px 24px; font-size: 10pt; font-weight: 700;")
            btn_open.setToolTip(f"Launch {item.name}")
            btn_open.clicked.connect(lambda: self._handle_card_action("launch", item))
            act_row.addWidget(btn_open)

            btn_rm = QPushButton("Remove")
            btn_rm.setProperty("danger", "true")
            btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rm.setStyleSheet("border-radius: 14px; padding: 6px 16px; font-size: 9.2pt; font-weight: 600;")
            btn_rm.setToolTip(f"Remove {item.name}")
            btn_rm.clicked.connect(lambda: self._handle_card_action("remove", item))
            act_row.addWidget(btn_rm)

            if item.source_type == "appimage":
                if item.extra.get("source_type") == "local":
                    btn_auto = QPushButton("Auto-Detect Repo")
                    btn_auto.clicked.connect(self._scan_appimages)
                    act_row.addWidget(btn_auto)

                btn_src = QPushButton("Set Update URL (Advanced)")
                btn_src.clicked.connect(lambda: self._handle_card_action("set_source", item))
                act_row.addWidget(btn_src)
        else:
            btn_get = QPushButton("GET  ·  Install")
            btn_get.setProperty("primary", "true")
            btn_get.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_get.setStyleSheet("border-radius: 16px; padding: 7px 22px; font-size: 10pt; font-weight: 700;")
            btn_get.clicked.connect(lambda: self._handle_card_action("install", item))
            act_row.addWidget(btn_get)

        if item.homepage_url:
            btn_web = QPushButton("Website / Repo")
            btn_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(item.homepage_url)))
            act_row.addWidget(btn_web)
        if item.source_type not in ("flatpak", "appimage"):
            btn_depchk = QPushButton("Check Dependencies")
            btn_depchk.clicked.connect(lambda: self._run_preflight_check(item, interactive_only=True))
            act_row.addWidget(btn_depchk)
        act_row.addStretch()
        mid.addLayout(act_row)
        hl.addLayout(mid, 1)
        self.detail_layout.addWidget(hdr_card)

        # Cross-source format switcher (if same app exists in multiple formats!)
        if item.alternates:
            alt_card = QFrame()
            alt_card.setObjectName("DetailCard")
            al = QHBoxLayout(alt_card)
            al.setContentsMargins(16, 10, 16, 10)
            al.setSpacing(8)
            al_lbl = QLabel("Switch Package Format:")
            al_lbl.setStyleSheet("color: #a6adc8; font-weight: 600; border: none; background: transparent;")
            al.addWidget(al_lbl)
            def _fmt_btn_label(app_obj: AppItem, active: bool = False) -> str:
                sub_tag = app_obj.repo_or_remote or app_obj.version
                if len(sub_tag) > 18:
                    sub_tag = sub_tag[:17] + "…"
                return f"{app_obj.badge_meta['label']} · {sub_tag}" + (" ✓" if active else "")

            cur_btn = QPushButton(_fmt_btn_label(item, active=True))
            cur_btn.setProperty("primary", "true")
            cur_btn.setEnabled(False)
            al.addWidget(cur_btn)
            for other in item.alternates[:3]:
                ob = QPushButton(_fmt_btn_label(other))
                ob.setCursor(Qt.CursorShape.PointingHandCursor)
                ob.clicked.connect(lambda _c=False, o=other: self._open_detail(o))
                al.addWidget(ob)
            al.addStretch()
            self.detail_layout.addWidget(alt_card)

        # Iconic macOS App Store Metrics Strip (adapts to 3x2 grid on narrow / MacBook Air screens!)
        metrics = QFrame()
        metrics.setObjectName("DetailCard")

        rating_val = f"{item.rating:.1f}  {star_string(item.rating)}" if item.rating > 0 else "Community"
        dl_val = item.downloads_label or item.repo_or_remote or "Official"
        lu_val = item.last_updated or (getattr(sec_rep_hdr, "last_updated", "") if sec_rep_hdr else "") or "Unknown"
        lu_days = getattr(sec_rep_hdr, "last_updated_days", -1) if sec_rep_hdr else -1
        lu_col = "#86efac" if (0 <= lu_days <= 30) else ("#fde68a" if lu_days >= 540 else "#cdd6f4")
        stat_cols = [
            ("POPULARITY", rating_val, "#fbbf24"),
            ("DOWNLOADS / METRIC", dl_val, "#e9d5ff"),
            ("FORMAT", item.badge_meta["label"], item.badge_meta["fg"]),
            ("VERSION", item.version or "Latest", "#cdd6f4"),
            ("LAST UPDATED", lu_val, lu_col),
            ("ORIGIN", item.repo_or_remote or item.source_label, "#a6adc8"),
        ]
        if self._content_width() < 900:
            mg = QGridLayout(metrics)
            mg.setContentsMargins(_px(14, sc, lo=9), _px(10, sc, lo=7), _px(14, sc, lo=9), _px(10, sc, lo=7))
            mg.setHorizontalSpacing(_px(12, sc, lo=6))
            mg.setVerticalSpacing(_px(8, sc, lo=5))
            for idx, (k, v, col) in enumerate(stat_cols):
                cell = QWidget()
                cell.setStyleSheet("background: transparent; border: none;")
                cbox = QVBoxLayout(cell)
                cbox.setContentsMargins(2, 2, 2, 2)
                cbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
                kl = QLabel(k)
                kl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                kl.setStyleSheet(f"color: #7f849c; font-size: {_sp(7.2, sc)}; font-weight: 800; letter-spacing: 0.7px; border: none; background: transparent;")
                vl = QLabel(v[:20] + ("…" if len(v) > 20 else ""))
                vl.setToolTip(v)
                vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                vl.setStyleSheet(f"color: {col}; font-size: {_sp(9.4, sc)}; font-weight: 700; border: none; background: transparent;")
                cbox.addWidget(kl)
                cbox.addWidget(vl)
                mg.addWidget(cell, idx // 3, idx % 3)
                mg.setColumnStretch(idx % 3, 1)
        else:
            ml = QHBoxLayout(metrics)
            ml.setContentsMargins(_px(16, sc, lo=10), _px(11, sc, lo=7), _px(16, sc, lo=10), _px(11, sc, lo=7))
            ml.setSpacing(0)
            for idx, (k, v, col) in enumerate(stat_cols):
                if idx > 0:
                    div = QFrame()
                    div.setFrameShape(QFrame.Shape.VLine)
                    div.setStyleSheet(f"background-color: #2e2a48; max-width: 1px; margin: 4px {_px(10, sc, lo=5)}px;")
                    ml.addWidget(div)
                cbox = QVBoxLayout()
                cbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
                kl = QLabel(k)
                kl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                kl.setStyleSheet(f"color: #7f849c; font-size: {_sp(7.4, sc)}; font-weight: 800; letter-spacing: 0.8px; border: none; background: transparent;")
                vl = QLabel(v[:24] + ("…" if len(v) > 24 else ""))
                vl.setToolTip(v)
                vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                vl.setStyleSheet(f"color: {col}; font-size: {_sp(9.8, sc)}; font-weight: 700; border: none; background: transparent;")
                cbox.addWidget(kl)
                cbox.addWidget(vl)
                ml.addLayout(cbox, 1)
        self.detail_layout.addWidget(metrics)

        # Interactive App Store Screenshot Gallery (Flathub, AppImageHub, GitHub README,
        # Snapcraft, Official Homepage, or Web Preview fallback — click any screenshot to zoom!)
        img_urls = [item.icon_url] if item.icon_url else []
        shot_url_set: set[str] = set()
        if item.screenshots:
            shots_box = QFrame()
            shots_box.setObjectName("DetailCard")
            sbl = QVBoxLayout(shots_box)
            sbl.setContentsMargins(18, 14, 18, 14)
            sbl.setSpacing(10)

            sc_hdr_row = QHBoxLayout()
            sc_hdr = QLabel("Preview Screenshots")
            sc_hdr.setStyleSheet("font-size: 11.5pt; font-weight: 700; color: #f3e8ff; border: none; background: transparent;")
            sc_hdr_row.addWidget(sc_hdr)
            src_lbl_txt = str(item.extra.get("screenshots_source") or "").strip()
            if src_lbl_txt:
                src_pill = QLabel(src_lbl_txt)
                src_pill.setStyleSheet(
                    "background: #271f42; border: 1px solid #4c3a7a; color: #d8b4fe; "
                    "border-radius: 8px; padding: 1px 8px; font-size: 7.8pt; font-weight: 600;"
                )
                sc_hdr_row.addWidget(src_pill)
            sc_hdr_row.addStretch()
            hint_lbl = QLabel("Click any screenshot to zoom")
            hint_lbl.setStyleSheet("color: #7f849c; font-size: 8.2pt; border: none; background: transparent;")
            sc_hdr_row.addWidget(hint_lbl)
            sbl.addLayout(sc_hdr_row)

            shot_w = _px(280, sc, lo=176)
            shot_h = _px(168, sc, lo=106)
            sc_scroll = QScrollArea()
            sc_scroll.setWidgetResizable(True)
            sc_scroll.setFrameShape(QFrame.Shape.NoFrame)
            sc_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            sc_scroll.setFixedHeight(shot_h + 18)
            sc_scroll.setStyleSheet("background: transparent; border: none;")

            sc_strip = QWidget()
            sc_strip.setStyleSheet("background: transparent;")
            sc_row = QHBoxLayout(sc_strip)
            sc_row.setContentsMargins(0, 0, 0, 4)
            sc_row.setSpacing(_px(12, sc, lo=8))
            for sc_url in item.screenshots[:5]:
                slbl = ClickableScreenshotLabel(sc_url, width=shot_w, height=shot_h)
                slbl.clicked_url.connect(self._open_screenshot_lightbox)
                sc_row.addWidget(slbl)
                self._detail_shot_labels[sc_url] = slbl
                shot_url_set.add(sc_url)
                img_urls.append(sc_url)
            sc_row.addStretch()
            sc_scroll.setWidget(sc_strip)
            sbl.addWidget(sc_scroll)

            self._detail_shots_box = shots_box
            self.detail_layout.addWidget(shots_box)
        elif not item.extra.get("detail_enriched"):
            loading_box = QFrame()
            loading_box.setObjectName("DetailCard")
            lbl_l = QHBoxLayout(loading_box)
            lbl_l.setContentsMargins(18, 12, 18, 12)
            l_txt = QLabel("Searching Flathub, repository, website & web previews for app screenshots…")
            l_txt.setStyleSheet("color: #9399b2; font-size: 9pt; font-style: italic; border: none; background: transparent;")
            lbl_l.addWidget(l_txt)
            self._detail_shots_box = loading_box
            self.detail_layout.addWidget(loading_box)

        # Security, Provenance & Repo Advisories Card (OSV.dev + AUR/OPI/Pacstall Audits + Ownership + Repo News!)
        sec_rep = item.extra.get("security_report")
        if sec_rep is not None:
            sec_card = QFrame()
            sec_card.setObjectName("DetailCard")
            slay = QVBoxLayout(sec_card)
            slay.setContentsMargins(20, 14, 20, 14)
            slay.setSpacing(7)

            sev_palette = {
                "CRITICAL": ("#7f1d1d", "#ef4444", "#fecaca"),
                "HIGH": ("#7c2d12", "#f97316", "#fed7aa"),
                "MEDIUM": ("#713f12", "#eab308", "#fef08a"),
                "LOW": ("#1e3a8a", "#3b82f6", "#bfdbfe"),
                "NONE": ("#064e3b", "#10b981", "#a7f3d0"),
                "INFO": ("#1e293b", "#64748b", "#cbd5e1"),
            }
            sbg, sbd, sfg = sev_palette.get(sec_rep.severity, sev_palette["NONE"])

            s_top = QHBoxLayout()
            sh = QLabel("Security, Provenance & Repo Advisories")
            sh.setStyleSheet("font-size: 11pt; font-weight: 700; border: none; background: transparent;")
            s_top.addWidget(sh)
            badge = QLabel(sec_rep.urgency_title)
            badge.setStyleSheet(
                f"background: {sbg}; border: 1px solid {sbd}; color: {sfg}; "
                "border-radius: 9px; padding: 2px 10px; font-size: 8.2pt; font-weight: 700;"
            )
            s_top.addWidget(badge)
            s_top.addStretch()
            slay.addLayout(s_top)

            glbl = QLabel(sec_rep.urgency_guidance)
            glbl.setWordWrap(True)
            glbl.setStyleSheet("font-size: 9pt; opacity: 0.9; border: none; background: transparent;")
            slay.addWidget(glbl)

            # Universal Provenance Strip (Repo Publisher vs Upstream Author + Last Updated)
            if sec_rep.repo_maintainer or sec_rep.upstream_author or sec_rep.last_updated or sec_rep.ownership_note:
                prov_box = QFrame()
                own_st = sec_rep.ownership_status
                p_style_map = {
                    "verified_upstream": ("#063b2f", "#10b981", "#a7f3d0"),
                    "distro_maintained": ("#122742", "#38bdf8", "#bae6fd"),
                    "different_owner": ("#451f07", "#f59e0b", "#fde68a"),
                    "orphaned": ("#5c1218", "#ef4444", "#fecaca"),
                    "unknown": ("#1b182d", "#3b355c", "#cbd5e1"),
                }
                pbg, pbd, pfg = p_style_map.get(own_st, p_style_map["unknown"])
                prov_box.setObjectName("ProvBox")
                prov_box.setStyleSheet(
                    f"QFrame#ProvBox {{ background: {pbg}; border: 1px solid {pbd}; border-radius: 8px; }}"
                )
                pl = QVBoxLayout(prov_box)
                pl.setContentsMargins(12, 8, 12, 8)
                pl.setSpacing(3)

                meta_bits: list[str] = []
                if sec_rep.repo_maintainer:
                    meta_bits.append(f"<b>Repo Publisher:</b> {sec_rep.repo_maintainer}")
                if sec_rep.upstream_author:
                    meta_bits.append(f"<b>Upstream Author:</b> {sec_rep.upstream_author}")
                if sec_rep.last_updated:
                    meta_bits.append(f"<b>Last Updated:</b> {sec_rep.last_updated}")
                if meta_bits:
                    mlbl = QLabel("  &nbsp;·&nbsp;  ".join(meta_bits))
                    mlbl.setTextFormat(Qt.TextFormat.RichText)
                    mlbl.setWordWrap(True)
                    mlbl.setStyleSheet(f"color: {pfg}; font-size: 8.6pt; border: none; background: transparent;")
                    pl.addWidget(mlbl)
                if sec_rep.ownership_note:
                    icon_p = "✓" if own_st == "verified_upstream" else ("ℹ" if own_st == "distro_maintained" else "⚠")
                    onlbl = QLabel(f"{icon_p} {sec_rep.ownership_note}")
                    onlbl.setWordWrap(True)
                    onlbl.setStyleSheet(f"color: {pfg}; font-size: 8.4pt; font-weight: 600; border: none; background: transparent;")
                    pl.addWidget(onlbl)
                slay.addWidget(prov_box)

            # Repo Security Audit Findings (AUR PKGBUILD / OPI OBS / Pacstall .pacscript / Staleness)
            for rf in (sec_rep.repo_findings or [])[:6]:
                if rf.code == "OWNER_MISMATCH" and sec_rep.ownership_note:
                    continue  # Already highlighted prominently in Provenance Box above
                fbg, fbd, ffg = sev_palette.get(rf.level, sev_palette["INFO"])
                frow = QHBoxLayout()
                frow.setSpacing(8)
                ftag = QLabel(rf.level)
                ftag.setStyleSheet(
                    f"background: {fbg}; border: 1px solid {fbd}; color: {ffg}; "
                    "border-radius: 6px; padding: 1px 6px; font-size: 7.4pt; font-weight: 800;"
                )
                frow.addWidget(ftag, 0, Qt.AlignmentFlag.AlignTop)
                fl = QLabel(f"<b>{rf.title}</b> — {rf.detail}")
                fl.setTextFormat(Qt.TextFormat.RichText)
                fl.setWordWrap(True)
                fl.setStyleSheet("font-size: 8.5pt; border: none; background: transparent;")
                frow.addWidget(fl, 1)
                if rf.url:
                    fbtn = QPushButton("Inspect")
                    fbtn.setStyleSheet("font-size: 7.8pt; padding: 2px 8px;")
                    fbtn.clicked.connect(lambda _c=False, u=rf.url: QDesktopServices.openUrl(QUrl(u)))
                    frow.addWidget(fbtn, 0, Qt.AlignmentFlag.AlignTop)
                slay.addLayout(frow)

            for cve in (sec_rep.cves or [])[:4]:
                crow = QHBoxLayout()
                cl = QLabel(f"• <b>{cve.id}</b> (CVSS {cve.cvss:.1f} · {cve.severity}) — {cve.summary}")
                cl.setTextFormat(Qt.TextFormat.RichText)
                cl.setWordWrap(True)
                cl.setStyleSheet("font-size: 8.6pt; border: none; background: transparent;")
                crow.addWidget(cl, 1)
                cbtn = QPushButton("Advisory")
                cbtn.setStyleSheet("font-size: 8pt; padding: 2px 8px;")
                cbtn.clicked.connect(lambda _c=False, u=cve.url: QDesktopServices.openUrl(QUrl(u)))
                crow.addWidget(cbtn)
                slay.addLayout(crow)

            for ki in (sec_rep.known_issues or [])[:3]:
                krow = QHBoxLayout()
                kdate = f" [{ki['date']}]" if ki.get("date") else ""
                kl = QLabel(f"⚠ <b>Repo Advisory ({ki.get('source', 'Distro')}{kdate}):</b> {ki.get('title', '')}")
                kl.setTextFormat(Qt.TextFormat.RichText)
                kl.setWordWrap(True)
                kl.setStyleSheet("color: #fde68a; font-size: 8.7pt; border: none; background: transparent;")
                krow.addWidget(kl, 1)
                if ki.get("url"):
                    kbtn = QPushButton("Read Notice")
                    kbtn.setStyleSheet("font-size: 8pt; padding: 2px 8px;")
                    kbtn.clicked.connect(lambda _c=False, u=ki["url"]: QDesktopServices.openUrl(QUrl(u)))
                    krow.addWidget(kbtn)
                slay.addLayout(krow)

            # Current Repo / AUR / Distro News Items
            if sec_rep.repo_news:
                nsep = QFrame()
                nsep.setFrameShape(QFrame.Shape.HLine)
                nsep.setStyleSheet("background-color: #2e2a48; max-height: 1px; margin: 4px 0px;")
                slay.addWidget(nsep)
                src_n = sec_rep.repo_news[0].get("source", "Repository News")
                nhdr = QLabel(f"Current {src_n} & Advisories")
                nhdr.setStyleSheet("font-size: 9.2pt; font-weight: 700; color: #d8b4fe; border: none; background: transparent;")
                slay.addWidget(nhdr)
                for ni in sec_rep.repo_news[:3]:
                    nrow = QHBoxLayout()
                    nd = f"[{ni['date']}] " if ni.get("date") else ""
                    nl = QLabel(f"📰 {nd}{ni.get('title', '')}")
                    nl.setWordWrap(True)
                    nl.setStyleSheet("color: #bac2de; font-size: 8.3pt; border: none; background: transparent;")
                    nrow.addWidget(nl, 1)
                    if ni.get("url"):
                        nbtn = QPushButton("Read")
                        nbtn.setStyleSheet("font-size: 7.6pt; padding: 1px 8px;")
                        nbtn.clicked.connect(lambda _c=False, u=ni["url"]: QDesktopServices.openUrl(QUrl(u)))
                        nrow.addWidget(nbtn)
                    slay.addLayout(nrow)

            self.detail_layout.addWidget(sec_card)

        # Description Card (includes Dependencies & Runtime!)
        desc_card = QFrame()
        desc_card.setObjectName("DetailCard")
        dl = QVBoxLayout(desc_card)
        dl.setContentsMargins(20, 16, 20, 16)
        dl.setSpacing(10)
        dh = QLabel("About this Application")
        dh.setStyleSheet("font-size: 11.5pt; font-weight: 700; color: #f3e8ff; border: none; background: transparent;")
        dl.addWidget(dh)
        desc_text = item.description or item.summary
        if item.license_name:
            desc_text += f"\n\nLicense: {item.license_name}"
        desc_lbl = QLabel(desc_text)
        desc_lbl.setWordWrap(True)
        desc_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        desc_lbl.setStyleSheet("color: #cdd6f4; font-size: 9.6pt; line-height: 1.5; border: none; background: transparent;")
        dl.addWidget(desc_lbl)

        # Dependencies & Runtime subsection right inside the description area
        dep_sep = QFrame()
        dep_sep.setFrameShape(QFrame.Shape.HLine)
        dep_sep.setStyleSheet("background-color: #2e2a48; max-height: 1px; margin: 4px 0px;")
        dl.addWidget(dep_sep)

        dep_hdr = QLabel("Dependencies & Runtime")
        dep_hdr.setStyleSheet("font-size: 10.5pt; font-weight: 700; color: #e9d5ff; border: none; background: transparent;")
        dl.addWidget(dep_hdr)

        if item.runtime_info:
            rt_lbl = QLabel(item.runtime_info)
            rt_lbl.setWordWrap(True)
            rt_lbl.setStyleSheet("color: #a7f3d0; font-size: 9pt; font-weight: 600; border: none; background: transparent;")
            dl.addWidget(rt_lbl)

        if item.dependencies:
            req_txt = "Required:  " + "  ·  ".join(item.dependencies)
            req_lbl = QLabel(req_txt)
            req_lbl.setWordWrap(True)
            req_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            req_lbl.setStyleSheet("color: #bac2de; font-size: 8.8pt; border: none; background: transparent;")
            dl.addWidget(req_lbl)
        elif not item.runtime_info:
            load_dep = QLabel("Loading package dependencies & runtime details…")
            load_dep.setStyleSheet("color: #7f849c; font-size: 8.8pt; font-style: italic; border: none; background: transparent;")
            dl.addWidget(load_dep)

        if item.optional_dependencies:
            opt_txt = "Optional:\n  • " + "\n  • ".join(item.optional_dependencies[:10])
            if len(item.optional_dependencies) > 10:
                opt_txt += f"\n  … and {len(item.optional_dependencies) - 10} more"
            opt_lbl = QLabel(opt_txt)
            opt_lbl.setWordWrap(True)
            opt_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            opt_lbl.setStyleSheet("color: #9399b2; font-size: 8.5pt; border: none; background: transparent;")
            dl.addWidget(opt_lbl)

        self.detail_layout.addWidget(desc_card)
        self.detail_layout.addStretch()

        if img_urls:
            self._start_icon_fetch(img_urls, screenshot_urls=shot_url_set)

    # ------------------------------------------------------------------
    # Page 3: Unified Integrated System Updater
    # ------------------------------------------------------------------
    @staticmethod
    def _detect_pkg_manager_lock() -> str:
        """Inspect standard Linux package manager lock files for live lock visibility."""
        for lock_p, label in (
            (Path("/run/zypp.pid"), "zypper / transactional-update"),
            (Path("/var/lib/pacman/db.lck"), "pacman"),
            (Path("/var/lib/dpkg/lock-frontend"), "apt / dpkg"),
            (Path("/var/cache/dnf/metadata_lock.pid"), "dnf"),
        ):
            try:
                if lock_p.is_file():
                    pid_txt = lock_p.read_text(encoding="utf-8", errors="ignore").strip()
                    if pid_txt.isdigit() and Path(f"/proc/{pid_txt}").is_dir():
                        return f"⚠ Package manager busy: {label} (PID {pid_txt})"
                    if lock_p.name == "db.lck":
                        return f"⚠ Pacman lock file present ({lock_p})"
            except OSError:
                continue
        return "✓ Package manager ready"

    def _build_updates_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(14, sc, lo=8))
        lay.setSpacing(_px(10, sc, lo=7))
        self._page_layouts.append(lay)

        hdr_txt = (
            f"System Updater — {self.distro['pretty_name']} (Pacman + {self.distro['aur_helper']}), Flatpaks & AppImages"
            if self.is_arch
            else f"System Updater — {self.distro['pretty_name']} ({self.distro['native_label']}), Flatpaks & AppImages"
        )
        hdr = QLabel(hdr_txt)
        hdr.setWordWrap(True)
        hdr.setStyleSheet(f"font-size: {_sp(14.0, sc)}; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        # Integrated System Updater Health & Default-Updater Card (replaces standalone ImagineOS Updater!)
        self.sys_upd_card = QFrame()
        self.sys_upd_card.setObjectName("DetailCard")
        su_lay = QHBoxLayout(self.sys_upd_card)
        su_lay.setContentsMargins(_px(14, sc, lo=9), _px(10, sc, lo=7), _px(14, sc, lo=9), _px(10, sc, lo=7))
        su_lay.setSpacing(_px(10, sc, lo=6))

        mode_badge = (
            "Atomic Btrfs Snapshot Mode (reboot to apply)"
            if self.distro.get("immutable")
            else f"{self.distro['native_label']} Unified Mode"
        )
        lock_msg = self._detect_pkg_manager_lock()
        su_col = QVBoxLayout()
        su_col.setSpacing(2)
        self.sys_upd_mode_lbl = QLabel(f"Unified System Updater · {mode_badge}")
        self.sys_upd_mode_lbl.setStyleSheet(f"color: #e9d5ff; font-size: {_sp(9.4, sc)}; font-weight: 700; border: none; background: transparent;")
        su_col.addWidget(self.sys_upd_mode_lbl)
        self.sys_upd_lock_lbl = QLabel(f"{lock_msg}  ·  Tip: prefer the terminal? Launch Chameleon-TUI anytime.")
        self.sys_upd_lock_lbl.setWordWrap(True)
        self.sys_upd_lock_lbl.setStyleSheet(f"color: #a7f3d0; font-size: {_sp(8.2, sc)}; border: none; background: transparent;")
        su_col.addWidget(self.sys_upd_lock_lbl)
        su_lay.addLayout(su_col, 1)

        dm_st = get_default_manager_status()
        if not self.distro.get("is_imagineos") and not (dm_st["is_default_pkgmgr"] and dm_st["native_updater_replaced"]):
            self.btn_make_default_upd = QPushButton("★ Set as Default Updater & Pkg Manager")
            self.btn_make_default_upd.setToolTip(
                "Make Chameleon your default package manager & taskbar update notifier (reversibly replaces native system updater)."
            )
            self.btn_make_default_upd.clicked.connect(self._enable_default_updater_bundle)
            su_lay.addWidget(self.btn_make_default_upd)

        btn_open_tui_upd = QPushButton("⌘ Open Chameleon-TUI")
        btn_open_tui_upd.setToolTip("Launch chameleon-tui in your default terminal application")
        btn_open_tui_upd.clicked.connect(self._open_tui_in_terminal)
        su_lay.addWidget(btn_open_tui_upd)
        lay.addWidget(self.sys_upd_card)

        top = QHBoxLayout()
        top.setSpacing(_px(8, sc, lo=5))
        self.btn_check_upd = QPushButton("Check Updates")
        self.btn_check_upd.clicked.connect(self._check_updates)
        top.addWidget(self.btn_check_upd)

        self.btn_upd_ai = QPushButton("Update AppImages")
        self.btn_upd_ai.setProperty("primary", "true")
        self.btn_upd_ai.clicked.connect(lambda: self._apply_updates("appimages_only"))
        top.addWidget(self.btn_upd_ai)

        if self.is_arch:
            self.btn_upd_aur = QPushButton(f"Update AUR ({self.distro['aur_helper']})")
            self.btn_upd_aur.clicked.connect(lambda: self._apply_updates("aur_only"))
            top.addWidget(self.btn_upd_aur)

        if detect_nix_status()["installed"]:
            self.btn_upd_nix = QPushButton("Update Nix")
            self.btn_upd_nix.setToolTip("Refresh Nixpkgs and upgrade all Nix profile packages (--refresh)")
            self.btn_upd_nix.clicked.connect(lambda: self._apply_updates("nix_only"))
            top.addWidget(self.btn_upd_nix)

        self.btn_upd_all = QPushButton("Update All…")
        self.btn_upd_all.setProperty("primary", "true")
        self.btn_upd_all.setToolTip("Update System, Flatpaks, and optionally AppImages together")
        self.btn_upd_all.clicked.connect(self._prompt_update_all)
        top.addWidget(self.btn_upd_all)
        top.addStretch()

        btn_scan = QPushButton("Auto-Discover AppImages")
        btn_scan.clicked.connect(self._scan_appimages)
        top.addWidget(btn_scan)

        btn_clean_upd = QPushButton("Clean Duplicates")
        btn_clean_upd.clicked.connect(self._open_appimage_cleanup)
        top.addWidget(btn_clean_upd)
        lay.addLayout(top)

        sub_lbl = QLabel(
            "Automatically discovers existing AppImages & matches their upstream repos via embedded .upd_info, Electron manifests, AppStream XML, AppImageHub, AM & GitHub."
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet(f"color: #a6adc8; font-size: {_sp(8.6, sc)};")
        lay.addWidget(sub_lbl)

        # Current Distro / AUR / Repo News & Advisories banner (populated on update check)
        self.updates_news_card = QFrame()
        self.updates_news_card.setObjectName("DetailCard")
        self.updates_news_layout = QVBoxLayout(self.updates_news_card)
        self.updates_news_layout.setContentsMargins(14, 10, 14, 10)
        self.updates_news_layout.setSpacing(4)
        self.updates_news_card.hide()
        lay.addWidget(self.updates_news_card)

        self.updates_table = QTableWidget(0, 6)
        self.updates_table.setHorizontalHeaderLabels(["Application", "Format", "Source", "Version", "Security / CVE", "Action"])
        self.updates_table.setAlternatingRowColors(True)
        self.updates_table.verticalHeader().setVisible(False)
        self.updates_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.updates_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.updates_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.updates_table, 1)
        return page

    # ------------------------------------------------------------------
    # Page 4: Installed ("My Apps")
    # ------------------------------------------------------------------
    def _build_installed_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(14, sc, lo=8))
        lay.setSpacing(_px(10, sc, lo=7))
        self._page_layouts.append(lay)

        top = QHBoxLayout()
        top.setSpacing(_px(8, sc, lo=5))
        hdr = QLabel("My Apps")
        hdr.setStyleSheet(f"font-size: {_sp(16.0, sc)}; font-weight: 800; color: #f5f3ff;")
        top.addWidget(hdr)
        top.addStretch()

        self.inst_filter_combo = QComboBox()
        native_filter_lbl = f"{self.distro['native_label']} & {self.distro['community_label'].split(' · ')[0]}"
        self.inst_filter_combo.addItems(["All Installed", "AppImages (Tracked)", "Flatpaks", native_filter_lbl])
        self.inst_filter_combo.currentIndexChanged.connect(self._render_installed_list)
        top.addWidget(self.inst_filter_combo)

        self.inst_search = QLineEdit()
        self.inst_search.setPlaceholderText("Filter installed apps…")
        self.inst_search.setFixedWidth(_px(200, sc, lo=120))
        self.inst_search.textChanged.connect(self._render_installed_list)
        top.addWidget(self.inst_search)
        lay.addLayout(top)

        act_bar = QHBoxLayout()
        act_bar.setSpacing(_px(8, sc, lo=5))
        btn_discover_inst = QPushButton("Auto-Discover AppImages")
        btn_discover_inst.clicked.connect(self._scan_appimages)
        act_bar.addWidget(btn_discover_inst)

        btn_clean_inst = QPushButton("Clean Up Duplicate AppImages")
        btn_clean_inst.clicked.connect(self._open_appimage_cleanup)
        act_bar.addWidget(btn_clean_inst)

        btn_dedupe_sc = QPushButton("🧹 Clean Duplicate Shortcuts")
        btn_dedupe_sc.setToolTip("Find and remove duplicate App Menu / Desktop shortcuts, keeping the most recent and labeling by type")
        btn_dedupe_sc.clicked.connect(self._open_duplicate_shortcut_cleaner)
        act_bar.addWidget(btn_dedupe_sc)

        btn_refresh_inst = QPushButton("Refresh")
        btn_refresh_inst.clicked.connect(self._load_installed)
        act_bar.addWidget(btn_refresh_inst)
        act_bar.addStretch()
        lay.addLayout(act_bar)

        self.inst_scroll = QScrollArea()
        self.inst_scroll.setWidgetResizable(True)
        self.inst_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inst_inner = QWidget()
        self.inst_inner.setObjectName("ScrollCanvas")
        self.inst_layout = QVBoxLayout(self.inst_inner)
        self.inst_layout.setContentsMargins(0, 4, 4, 12)
        self.inst_layout.setSpacing(10)
        self.inst_scroll.setWidget(self.inst_inner)
        lay.addWidget(self.inst_scroll, 1)
        return page

    # ------------------------------------------------------------------
    # Page 5: Sources & Settings
    # ------------------------------------------------------------------
    def _build_sources_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("ScrollCanvas")
        lay = QVBoxLayout(page)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(18, sc, lo=10))
        lay.setSpacing(_px(11, sc, lo=7))
        self._page_layouts.append(lay)

        hdr = QLabel("Sources & Settings")
        hdr.setStyleSheet(f"font-size: {_sp(16.0, sc)}; font-weight: 800; color: #f5f3ff;")
        lay.addWidget(hdr)

        pref_card = QFrame()
        pref_card.setObjectName("AppCard")
        pl = QVBoxLayout(pref_card)
        pl.setContentsMargins(_px(14, sc, lo=10), _px(12, sc, lo=8), _px(14, sc, lo=10), _px(12, sc, lo=8))
        pl.setSpacing(_px(7, sc, lo=5))

        row_theme = QHBoxLayout()
        row_theme.addWidget(QLabel("Application Theme:"))
        self.theme_combo = QComboBox()
        self._theme_keys = ["imagineos_purple", "system", "midnight_slate", "clean_light"]
        for tk in self._theme_keys:
            self.theme_combo.addItem(THEME_LABELS[tk], tk)
        cur_theme = str(self.cfg.get("theme_mode", "imagineos_purple"))
        if cur_theme in self._theme_keys:
            self.theme_combo.setCurrentIndex(self._theme_keys.index(cur_theme))
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        row_theme.addWidget(self.theme_combo)
        row_theme.addStretch()
        pl.addLayout(row_theme)

        row_scale = QHBoxLayout()
        row_scale.addWidget(QLabel("Interface Scale (Text & Images):"))
        self.scale_combo = QComboBox()
        self._scale_keys = ["auto", "0.75", "0.80", "0.90", "1.00", "1.15"]
        for sk in self._scale_keys:
            self.scale_combo.addItem(UI_SCALE_LABELS[sk], sk)
        cur_scale = str(self.cfg.get("ui_scale", "auto"))
        if cur_scale in self._scale_keys:
            self.scale_combo.setCurrentIndex(self._scale_keys.index(cur_scale))
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        row_scale.addWidget(self.scale_combo)
        sc_hint = QLabel("Tip: Ctrl - / + / 0 to zoom · Ctrl+B hides sidebar")
        sc_hint.setStyleSheet(f"color: #9399b2; font-size: {_sp(8.2, sc)}; border: none; background: transparent;")
        row_scale.addWidget(sc_hint)
        row_scale.addStretch()
        pl.addLayout(row_scale)

        row_fp = QHBoxLayout()
        row_fp.addWidget(QLabel("Default Flatpak install scope:"))
        self.fp_scope_combo = QComboBox()
        self.fp_scope_combo.addItems(["system", "user"])
        self.fp_scope_combo.setCurrentText(str(self.cfg.get("default_flatpak_scope", "system")))
        self.fp_scope_combo.currentTextChanged.connect(self._save_prefs)
        row_fp.addWidget(self.fp_scope_combo)
        row_fp.addStretch()
        pl.addLayout(row_fp)

        self.chk_hub = QCheckBox("Search AppImageHub curated catalog (~1,400+ apps, cached locally)")
        self.chk_hub.setChecked(bool(self.cfg.get("include_appimagehub", True)))
        self.chk_hub.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_hub)

        self.chk_am = QCheckBox("Search AM / Portable-Linux-Apps catalog (~2,000+ apps, cached locally)")
        self.chk_am.setChecked(bool(self.cfg.get("include_am_catalog", True)))
        self.chk_am.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_am)

        self.chk_gh = QCheckBox("Enable fallback upstream AppImage release lookup")
        self.chk_gh.setChecked(bool(self.cfg.get("include_github_search", True)))
        self.chk_gh.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_gh)

        self.chk_web_shots = QCheckBox("Source fallback app screenshots from web previews when missing from repo/Flathub")
        self.chk_web_shots.setChecked(bool(self.cfg.get("fetch_web_screenshots", True)))
        self.chk_web_shots.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_web_shots)

        self.chk_label_shortcuts = QCheckBox(
            "Automatically label newly installed Flatpaks (FPAK), AppImages (AIMG), Nix apps (NIX on non-NixOS) & Snaps (SNAP)"
        )
        self.chk_label_shortcuts.setChecked(bool(self.cfg.get("label_shortcuts_enabled", True)))
        self.chk_label_shortcuts.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_label_shortcuts)

        self.chk_nix_search = QCheckBox(
            "Search Nixpkgs (Nix) packages alongside native repos (auto-enabled when Nix is installed)"
        )
        self.chk_nix_search.setChecked(bool(self.cfg.get("include_nix_search", True)))
        self.chk_nix_search.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_nix_search)

        self.chk_force_self_upd = QCheckBox(
            "Automatically update Chameleon in the background without prompting (zero-password silent self-update; uncheck to disable)"
        )
        self.chk_force_self_upd.setChecked(bool(self.cfg.get("auto_self_update_force", True)))
        self.chk_force_self_upd.toggled.connect(self._save_prefs)
        pl.addWidget(self.chk_force_self_upd)

        # ---- System Integration: Default Package Manager & Taskbar Update Notifier ----
        dm_st = get_default_manager_status()
        sys_sep = QFrame()
        sys_sep.setFrameShape(QFrame.Shape.HLine)
        sys_sep.setStyleSheet("background-color: #2c2745; max-height: 1px; margin: 4px 0px;")
        pl.addWidget(sys_sep)

        sys_int_hdr = QLabel("Default Package Manager & Taskbar Update Notifier")
        sys_int_hdr.setStyleSheet(f"color: #e9d5ff; font-size: {_sp(9.6, sc)}; font-weight: 700; border: none; background: transparent;")
        pl.addWidget(sys_int_hdr)

        row_dm = QHBoxLayout()
        self.chk_default_pkgmgr = QCheckBox(
            "Set Chameleon Installer as Default Package Manager (Flatpak, RPM, DEB, AppImage, appstream://, snap://)"
        )
        self.chk_default_pkgmgr.setChecked(bool(dm_st["is_default_pkgmgr"]))
        self.chk_default_pkgmgr.toggled.connect(self._on_toggle_default_pkgmgr)
        row_dm.addWidget(self.chk_default_pkgmgr, 1)
        pl.addLayout(row_dm)

        row_tray = QHBoxLayout()
        self.chk_tray_autostart = QCheckBox("Enable Chameleon Taskbar Update & Security Notifier at login (chameleon-tray)")
        self.chk_tray_autostart.setChecked(bool(dm_st["tray_autostart"]))
        self.chk_tray_autostart.toggled.connect(self._on_toggle_tray_autostart)
        row_tray.addWidget(self.chk_tray_autostart, 1)
        self.btn_launch_tray = QPushButton("🔔 Launch Tray Now")
        self.btn_launch_tray.clicked.connect(self._launch_tray_now)
        row_tray.addWidget(self.btn_launch_tray)
        pl.addLayout(row_tray)

        det_native = dm_st["detected_native_updaters"]
        det_hint = f" (detected: {', '.join(det_native[:3])})" if det_native else ""
        self.chk_replace_native_upd = QCheckBox(
            f"Replace native system updater tray icon with Chameleon Tray{det_hint} — 100% reversible"
        )
        self.chk_replace_native_upd.setChecked(bool(dm_st["native_updater_replaced"]))
        self.chk_replace_native_upd.toggled.connect(self._on_toggle_replace_native_updater)
        pl.addWidget(self.chk_replace_native_upd)

        # ImagineOS / openSUSE-only 1-click button to swap Myrlyn & Bazaar taskbar/favorites shortcuts -> Chameleon
        if self.distro.get("family") == "opensuse":
            row_swap = QHBoxLayout()
            swap_lbl = QLabel("Desktop Shortcuts (ImagineOS / openSUSE): remove Myrlyn & Bazaar from taskbar/favorites & pin Chameleon (apps stay installed).")
            swap_lbl.setWordWrap(True)
            swap_lbl.setStyleSheet(f"color: #cbd5e1; font-size: {_sp(8.3, sc)}; border: none; background: transparent;")
            row_swap.addWidget(swap_lbl, 1)
            self.btn_swap_myrlyn_bazaar = QPushButton("★ Swap Myrlyn & Bazaar → Chameleon Taskbar")
            self.btn_swap_myrlyn_bazaar.setProperty("primary", "true")
            self.btn_swap_myrlyn_bazaar.clicked.connect(self._swap_myrlyn_bazaar_taskbar)
            row_swap.addWidget(self.btn_swap_myrlyn_bazaar)
            pl.addLayout(row_swap)

        # Progressive Web Apps (PWA · Helium / LibreWolf) Row
        pwa_sep = QFrame()
        pwa_sep.setFrameShape(QFrame.Shape.HLine)
        pwa_sep.setStyleSheet("background-color: #2c2745; max-height: 1px; margin: 4px 0px;")
        pl.addWidget(pwa_sep)

        row_pwa = QHBoxLayout()
        self.chk_pwa_search = QCheckBox("Include curated Web Apps (PWA) in Discover & Search · Default Engine:")
        self.chk_pwa_search.setChecked(bool(self.cfg.get("include_pwa_search", True)))
        self.chk_pwa_search.toggled.connect(self._save_prefs)
        row_pwa.addWidget(self.chk_pwa_search)
        self.pwa_backend_combo = QComboBox()
        self._pwa_backends = ["helium", "librewolf"]
        self.pwa_backend_combo.addItems(["Helium (Chromium App Window)", "LibreWolf (Isolated SSB)"])
        cur_pb = str(self.cfg.get("pwa_default_backend", "helium"))
        if cur_pb in self._pwa_backends:
            self.pwa_backend_combo.setCurrentIndex(self._pwa_backends.index(cur_pb))
        self.pwa_backend_combo.currentIndexChanged.connect(self._save_prefs)
        row_pwa.addWidget(self.pwa_backend_combo)
        self.btn_create_pwa = QPushButton("🌐 + Create Custom Web App (PWA)…")
        self.btn_create_pwa.clicked.connect(self._open_custom_pwa_dialog)
        row_pwa.addWidget(self.btn_create_pwa)
        pl.addLayout(row_pwa)

        nix_sep = QFrame()
        nix_sep.setFrameShape(QFrame.Shape.HLine)
        nix_sep.setStyleSheet("background-color: #2c2745; max-height: 1px; margin: 4px 0px;")
        pl.addWidget(nix_sep)

        # Cross-Distro Nix Package Manager Status & 1-Click Setup Row
        nix_st = detect_nix_status()
        row_nix = QHBoxLayout()
        nix_txt = (
            f"❄ NixOS Native ({nix_st['version'] or 'Nixpkgs + Flakes active'})"
            if nix_st["is_nixos"]
            else (
                f"❄ Nix Active ({nix_st['version'] or 'installed'}) — apps installed via Nix are auto-labeled 'NIX'"
                if nix_st["installed"]
                else "❄ Nix Package Manager not installed (optional: enables 100,000+ Nixpkgs apps on any Linux distro)"
            )
        )
        self.lbl_nix_status = QLabel(nix_txt)
        self.lbl_nix_status.setWordWrap(True)
        self.lbl_nix_status.setStyleSheet("color: #93c5fd; font-size: 8.8pt; font-weight: 600; border: none; background: transparent;")
        row_nix.addWidget(self.lbl_nix_status, 1)
        if not nix_st["is_nixos"] and not nix_st["installed"]:
            self.btn_setup_nix = QPushButton("❄ Set Up Nix (Package Manager / Official)…")
            self.btn_setup_nix.setToolTip(
                "Choose between your distro's native package manager, Determinate Nix Installer, or official NixOS installers."
            )
            self.btn_setup_nix.clicked.connect(self._prompt_setup_nix)
            row_nix.addWidget(self.btn_setup_nix)
        btn_nix_sources = QPushButton("❄ 3rd-Party Nix Sources…")
        btn_nix_sources.setToolTip("Checkbox-add 3rd-party Nix flakes (NUR, nix-gaming, chaotic-nyx, nixpkgs-wayland, hyprland, etc.)")
        btn_nix_sources.clicked.connect(lambda: self._open_repo_catalog_dialog(initial_tab=0))
        row_nix.addWidget(btn_nix_sources)
        pl.addLayout(row_nix)

        # Snap / snapd & 3rd-Party Snap Backends Status + Complete Hide Toggle
        snap_st = detect_snap_status()
        row_snap = QHBoxLayout()
        if bool(self.cfg.get("hide_snaps", False)):
            snap_txt = "📦 Snap / snapd is completely hidden across Storefront, Search, Updates & My Apps"
        elif snap_st["installed"]:
            snap_txt = f"📦 Snap Active ({snap_st['version'] or 'snapd installed'}) — installed Snap apps are auto-labeled 'SNAP'"
        elif snap_st["is_ubuntu_based"]:
            snap_txt = "📦 Snap enabled by default for Ubuntu-based systems (click Set Up Snap to install snapd or a 3rd-party backend)"
        else:
            snap_txt = "📦 Snap / snapd not installed (optional: enable official snapd, snapd-glib, custom store, or .snap sideloading)"
        self.lbl_snap_status = QLabel(snap_txt)
        self.lbl_snap_status.setWordWrap(True)
        self.lbl_snap_status.setStyleSheet("color: #fed7aa; font-size: 8.8pt; font-weight: 600; border: none; background: transparent;")
        row_snap.addWidget(self.lbl_snap_status, 1)
        self.btn_setup_snap = QPushButton("📦 Set Up Snap / 3rd-Party Backends…")
        self.btn_setup_snap.setToolTip(
            "Install official snapd, desktop snapd-glib plugins, configure a 3rd-party/custom Snap Store URL, or storeless .snap sideloading."
        )
        self.btn_setup_snap.clicked.connect(self._prompt_setup_snap)
        row_snap.addWidget(self.btn_setup_snap)
        pl.addLayout(row_snap)

        self.chk_hide_snaps = QCheckBox(
            "Hide Snap / snapd completely (removes Snaps from Discover, Search filter chips, Updates & My Apps)"
        )
        self.chk_hide_snaps.setChecked(bool(self.cfg.get("hide_snaps", False)))
        self.chk_hide_snaps.toggled.connect(self._on_toggle_hide_snaps)
        pl.addWidget(self.chk_hide_snaps)

        row_btns = QGridLayout()
        row_btns.setSpacing(_px(7, sc, lo=4))
        btn_ref_cat = QPushButton("Refresh AppImage Catalog Cache")
        btn_ref_cat.clicked.connect(self._refresh_appimage_catalogs)
        row_btns.addWidget(btn_ref_cat, 0, 0)

        btn_relabel = QPushButton("🏷 Relabel Existing FPAK / AIMG / PWA / NIX…")
        btn_relabel.clicked.connect(self._open_shortcut_labeler)
        row_btns.addWidget(btn_relabel, 0, 1)

        btn_dedupe_settings = QPushButton("🧹 Clean Duplicate Shortcuts…")
        btn_dedupe_settings.setToolTip("Remove duplicate shortcuts (keeping the most recent working one) and label by type")
        btn_dedupe_settings.clicked.connect(self._open_duplicate_shortcut_cleaner)
        row_btns.addWidget(btn_dedupe_settings, 1, 0)

        btn_restore_lbl = QPushButton("Restore Original Labels")
        btn_restore_lbl.clicked.connect(self._restore_shortcut_labels_action)
        row_btns.addWidget(btn_restore_lbl, 1, 1)

        comm_short = self.distro["community_label"].split(" · ")[0]
        self.btn_reset_opi = QPushButton(f"Reset {comm_short} Disclaimer Warning")
        self.btn_reset_opi.clicked.connect(self._reset_community_disclaimer)
        row_btns.addWidget(self.btn_reset_opi, 2, 0, 1, 2)
        pl.addLayout(row_btns)
        lay.addWidget(pref_card)

        repo_bar = QHBoxLayout()
        repo_bar.setSpacing(_px(7, sc, lo=4))
        repo_hdr = QLabel("Configured Repositories & Flatpak Remotes")
        repo_hdr.setStyleSheet(f"font-size: {_sp(11.0, sc)}; font-weight: 700; color: #f3e8ff;")
        repo_bar.addWidget(repo_hdr)
        repo_bar.addStretch()

        btn_cat_repo = QPushButton("✨ Browse Popular Repos…")
        btn_cat_repo.setToolTip("Browse popular distro repos, Flatpak remotes & 3rd-party Nix sources")
        btn_cat_repo.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cat_repo.clicked.connect(lambda: self._open_repo_catalog_dialog(initial_tab=1))
        repo_bar.addWidget(btn_cat_repo)

        btn_add_repo = QPushButton("+ Add Repo / Remote")
        btn_add_repo.setProperty("primary", "true")
        btn_add_repo.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_repo.clicked.connect(self._open_add_repo_dialog)
        repo_bar.addWidget(btn_add_repo)

        btn_ref_repos = QPushButton("Refresh")
        btn_ref_repos.clicked.connect(self._load_sources_table)
        repo_bar.addWidget(btn_ref_repos)
        lay.addLayout(repo_bar)

        self.sources_table = QTableWidget(0, 5)
        self.sources_table.setMinimumHeight(210)
        self.sources_table.setHorizontalHeaderLabels(["Format", "Repository / Remote", "Status / Priority", "URL", "Action"])
        self.sources_table.setAlternatingRowColors(True)
        self.sources_table.verticalHeader().setVisible(False)
        self.sources_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sh = self.sources_table.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        sh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.sources_table, 1)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------
    # Page 6: Built-In Help & Multi-Distro Packaging Guide
    # ------------------------------------------------------------------
    def _build_help_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("ScrollCanvas")
        lay = QVBoxLayout(inner)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(20, sc, lo=10))
        lay.setSpacing(_px(12, sc, lo=8))
        self._page_layouts.append(lay)

        hdr = QLabel(f"{__app_name__} v{__version__} — Help & Distro Guide")
        hdr.setStyleSheet("font-size: 17pt; font-weight: 800;")
        lay.addWidget(hdr)

        tip_card = QFrame()
        tip_card.setObjectName("HeroBanner")
        tl = QVBoxLayout(tip_card)
        tl.setContentsMargins(18, 14, 18, 14)
        tl.setSpacing(4)
        th = QLabel("YOUR SYSTEM ENVIRONMENT")
        th.setStyleSheet("color: #ddd6fe; font-size: 8pt; font-weight: 800; letter-spacing: 1.2px; border: none; background: transparent;")
        tl.addWidget(th)
        tb = QLabel(get_active_distro_help_tip())
        tb.setWordWrap(True)
        tb.setStyleSheet("color: #ffffff; font-size: 9.6pt; border: none; background: transparent;")
        tl.addWidget(tb)
        lay.addWidget(tip_card)

        for title, body in HELP_SECTIONS:
            card = QFrame()
            card.setObjectName("DetailCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(18, 14, 18, 14)
            cl.setSpacing(6)
            hl = QLabel(title)
            hl.setStyleSheet("font-size: 11.2pt; font-weight: 700; border: none; background: transparent;")
            cl.addWidget(hl)
            bl = QLabel(body)
            bl.setWordWrap(True)
            bl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bl.setStyleSheet("font-size: 9.3pt; line-height: 1.45; border: none; background: transparent;")
            cl.addWidget(bl)
            lay.addWidget(card)

        lay.addStretch()
        scroll.setWidget(inner)
        return scroll

    # ------------------------------------------------------------------
    # Page 7: Security Advisories (Installed App CVEs + Distro / Base-Distro)
    # ------------------------------------------------------------------
    def _build_security_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        sc = self._ui_scale
        lay.setContentsMargins(_px(22, sc, lo=11), _px(16, sc, lo=9), _px(22, sc, lo=11), _px(14, sc, lo=8))
        lay.setSpacing(_px(10, sc, lo=7))
        self._page_layouts.append(lay)

        top = QHBoxLayout()
        d_name = self.distro.get("pretty_name", "Linux")
        b_name = self.distro.get("base_distro", "")
        pair_txt = f"{d_name} · Base: {b_name}" if (b_name and b_name.lower() not in d_name.lower()) else d_name

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        hdr = QLabel("Security Advisories — Installed Apps & Distro")
        hdr.setStyleSheet("font-size: 15.5pt; font-weight: 800; color: #f5f3ff;")
        hdr_col.addWidget(hdr)
        self.sec_sub_lbl = QLabel(
            f"Scans your installed applications for CVE advisories requiring updates plus {pair_txt} security notices relevant to your system."
        )
        self.sec_sub_lbl.setWordWrap(True)
        self.sec_sub_lbl.setStyleSheet("color: #a6adc8; font-size: 8.9pt;")
        hdr_col.addWidget(self.sec_sub_lbl)
        top.addLayout(hdr_col, 1)

        self.sec_filter_combo = QComboBox()
        self.sec_filter_combo.addItems(
            [
                "All Relevant Advisories",
                "Updates Required (CVE ≥ 4.0)",
                "Critical & High Only",
                "Distro / Base-Distro Only",
            ]
        )
        self.sec_filter_combo.currentIndexChanged.connect(self._render_security_advisories)
        top.addWidget(self.sec_filter_combo)

        self.btn_sec_scan = QPushButton("Scan System Now")
        self.btn_sec_scan.clicked.connect(self._run_security_scan)
        top.addWidget(self.btn_sec_scan)

        self.btn_sec_update = QPushButton("Update Vulnerable Apps")
        self.btn_sec_update.setProperty("primary", "true")
        self.btn_sec_update.setToolTip("Open Update All to apply available security patches across your system")
        self.btn_sec_update.clicked.connect(self._prompt_update_all)
        top.addWidget(self.btn_sec_update)
        lay.addLayout(top)

        # 4 Compact Risk Summary KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._sec_kpi_labels: dict[str, QLabel] = {}
        kpi_specs = [
            ("CRITICAL", "CRITICAL CVEs", "#7f1d1d", "#ef4444", "#fecaca"),
            ("HIGH", "HIGH CVEs", "#7c2d12", "#f97316", "#fed7aa"),
            ("MEDLOW", "MEDIUM / LOW", "#713f12", "#eab308", "#fef08a"),
            ("DISTRO", f"DISTRO / {b_name.upper() or 'BASE'}", "#2e1065", "#a855f7", "#e9d5ff"),
        ]
        for key, label, bg, bd, fg in kpi_specs:
            card = QFrame()
            card.setObjectName(f"SecKpi_{key}")
            card.setStyleSheet(f"QFrame#SecKpi_{key} {{ background: {bg}; border: 1px solid {bd}; border-radius: 10px; }}")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(1)
            kl = QLabel(label)
            kl.setStyleSheet(f"color: {fg}; font-size: 7.4pt; font-weight: 800; letter-spacing: 0.7px; border: none; background: transparent;")
            vl = QLabel("—")
            vl.setStyleSheet(f"color: #ffffff; font-size: 14pt; font-weight: 800; border: none; background: transparent;")
            cl.addWidget(kl)
            cl.addWidget(vl)
            self._sec_kpi_labels[key] = vl
            kpi_row.addWidget(card, 1)
        lay.addLayout(kpi_row)

        # Section 1: Installed Application CVE Advisories Table
        self.sec_apps_hdr = QLabel("Installed Applications Requiring Security Updates (CVE Scored)")
        self.sec_apps_hdr.setStyleSheet("font-size: 10.6pt; font-weight: 700; color: #f3e8ff;")
        lay.addWidget(self.sec_apps_hdr)

        self.sec_apps_table = QTableWidget(0, 6)
        self.sec_apps_table.setHorizontalHeaderLabels(
            ["Installed App", "Format", "Installed → Fix", "CVSS / Severity", "CVE / Advisory", "Action"]
        )
        self.sec_apps_table.setAlternatingRowColors(True)
        self.sec_apps_table.verticalHeader().setVisible(False)
        self.sec_apps_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.sec_apps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sh = self.sec_apps_table.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        sh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.sec_apps_table, 3)

        # Section 2: Distro & Base-Distro Security Advisories Relevant to Installed System
        self.sec_distro_hdr = QLabel(f"Distro & Base-Distro Security Advisories ({pair_txt})")
        self.sec_distro_hdr.setStyleSheet("font-size: 10.6pt; font-weight: 700; color: #e9d5ff;")
        lay.addWidget(self.sec_distro_hdr)

        self.sec_distro_scroll = QScrollArea()
        self.sec_distro_scroll.setWidgetResizable(True)
        self.sec_distro_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sec_distro_inner = QWidget()
        self.sec_distro_inner.setObjectName("ScrollCanvas")
        self.sec_distro_layout = QVBoxLayout(self.sec_distro_inner)
        self.sec_distro_layout.setContentsMargins(0, 2, 4, 8)
        self.sec_distro_layout.setSpacing(8)
        self.sec_distro_scroll.setWidget(self.sec_distro_inner)
        lay.addWidget(self.sec_distro_scroll, 2)
        return page

    def _run_security_scan(self):
        self.btn_sec_scan.setEnabled(False)
        self._set_status("Scanning installed applications for CVEs & distro/base-distro security advisories…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        w = SecurityScanWorker(pending_updates=self._pending_updates)
        w.log_line.connect(self._append_log)
        w.finished_scan.connect(self._on_security_scan_done)
        self._track_worker(w)
        w.start()

    def _on_security_scan_done(self, audit: SystemSecurityAudit | None):
        self.btn_sec_scan.setEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        if audit is None:
            self._set_status("Security advisory scan failed — see console for details.")
            return
        self._security_audit = audit
        urgent_n = sum(1 for a in audit.installed_advisories if a.update_required)
        if urgent_n > 0:
            self.nav_buttons["security"].setText(f"🛡  Security ({urgent_n})")
        else:
            self.nav_buttons["security"].setText("🛡  Security")
        self._render_security_advisories()
        self._set_status(
            f"Security scan complete ({audit.scanned_packages} installed packages checked · {audit.scanned_at}) — "
            f"{len(audit.installed_advisories)} app advisory(ies), {len(audit.distro_advisories)} distro advisory(ies)."
        )

    def _render_security_advisories(self):
        audit = self._security_audit
        if audit is None:
            return
        c_crit = audit.counts.get("CRITICAL", 0)
        c_high = audit.counts.get("HIGH", 0)
        c_ml = audit.counts.get("MEDIUM", 0) + audit.counts.get("LOW", 0)
        self._sec_kpi_labels["CRITICAL"].setText(str(c_crit))
        self._sec_kpi_labels["HIGH"].setText(str(c_high))
        self._sec_kpi_labels["MEDLOW"].setText(str(c_ml))
        self._sec_kpi_labels["DISTRO"].setText(str(len(audit.distro_advisories)))

        f_idx = self.sec_filter_combo.currentIndex()
        apps = list(audit.installed_advisories)
        d_advs = list(audit.distro_advisories)
        if f_idx == 1:  # Updates Required (CVE >= 4.0)
            apps = [a for a in apps if a.update_required]
        elif f_idx == 2:  # Critical & High Only
            apps = [a for a in apps if a.severity in ("CRITICAL", "HIGH")]
            d_advs = [d for d in d_advs if d.severity in ("CRITICAL", "HIGH")]
        elif f_idx == 3:  # Distro / Base-Distro Only
            apps = []

        self.sec_apps_table.setVisible(f_idx != 3)
        self.sec_apps_hdr.setVisible(f_idx != 3)
        self.sec_apps_table.setRowCount(0)

        sev_pal = {
            "CRITICAL": ("#7f1d1d", "#ef4444", "#fecaca"),
            "HIGH": ("#7c2d12", "#f97316", "#fed7aa"),
            "MEDIUM": ("#713f12", "#eab308", "#fef08a"),
            "LOW": ("#1e3a8a", "#3b82f6", "#bfdbfe"),
            "INFO": ("#1e293b", "#64748b", "#cbd5e1"),
        }

        if not apps and f_idx != 3:
            self.sec_apps_table.insertRow(0)
            ok_item = QTableWidgetItem("✓ No unpatched CVE advisories matched your installed applications for this filter.")
            self.sec_apps_table.setItem(0, 0, ok_item)
            self.sec_apps_table.setSpan(0, 0, 1, 6)
        else:
            for row_i, adv in enumerate(apps):
                self.sec_apps_table.insertRow(row_i)
                self.sec_apps_table.setItem(row_i, 0, QTableWidgetItem(adv.display_name))
                self.sec_apps_table.setCellWidget(row_i, 1, make_source_pill(adv.source_type))
                fix_s = adv.available_update or adv.fixed_version or "Check upstream"
                self.sec_apps_table.setItem(row_i, 2, QTableWidgetItem(f"{adv.installed_version or '?'} → {fix_s}"))

                sbg, sbd, sfg = sev_pal.get(adv.severity, sev_pal["MEDIUM"])
                slbl = QLabel(f"{adv.severity} {adv.max_cvss:.1f}")
                slbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                slbl.setStyleSheet(
                    f"background: {sbg}; border: 1px solid {sbd}; color: {sfg}; "
                    "border-radius: 7px; padding: 2px 7px; font-size: 7.8pt; font-weight: 800;"
                )
                self.sec_apps_table.setCellWidget(row_i, 3, slbl)

                cve_lbl = ", ".join(adv.cve_ids[:2])
                summ_txt = f"{cve_lbl}: {adv.summary}" if cve_lbl else adv.summary
                s_item = QTableWidgetItem(summ_txt)
                s_item.setToolTip(f"Source: {adv.advisory_source}\nCVEs: {', '.join(adv.cve_ids)}\n{adv.summary}")
                self.sec_apps_table.setItem(row_i, 4, s_item)

                act_w = QWidget()
                act_l = QHBoxLayout(act_w)
                act_l.setContentsMargins(2, 2, 2, 2)
                act_l.setSpacing(4)
                btn_u = QPushButton("Update")
                btn_u.setProperty("pill", "get")
                btn_u.setStyleSheet("font-size: 7.8pt; padding: 2px 8px;")
                btn_u.clicked.connect(lambda _c=False, a=adv: self._update_single_advisory_app(a))
                act_l.addWidget(btn_u)
                if adv.url:
                    btn_a = QPushButton("Advisory")
                    btn_a.setStyleSheet("font-size: 7.8pt; padding: 2px 7px;")
                    btn_a.clicked.connect(lambda _c=False, u=adv.url: QDesktopServices.openUrl(QUrl(u)))
                    act_l.addWidget(btn_a)
                self.sec_apps_table.setCellWidget(row_i, 5, act_w)

        # Render Distro & Base-Distro Security Advisory Cards
        self._clear_layout(self.sec_distro_layout)
        if not d_advs:
            empty_d = QLabel(
                f"✓ No active {audit.distro_name} / {audit.base_distro} security advisories matched your installed packages."
            )
            empty_d.setStyleSheet("color: #86efac; padding: 10px 4px; font-size: 9.2pt;")
            self.sec_distro_layout.addWidget(empty_d)
        else:
            for dadv in d_advs[:25]:
                card = QFrame()
                card.setObjectName("DetailCard")
                cl = QHBoxLayout(card)
                cl.setContentsMargins(14, 10, 14, 10)
                cl.setSpacing(10)

                sbg, sbd, sfg = sev_pal.get(dadv.severity, sev_pal["INFO"])
                st = QLabel(dadv.severity)
                st.setStyleSheet(
                    f"background: {sbg}; border: 1px solid {sbd}; color: {sfg}; "
                    "border-radius: 7px; padding: 2px 8px; font-size: 7.6pt; font-weight: 800;"
                )
                cl.addWidget(st, 0, Qt.AlignmentFlag.AlignTop)

                body = QVBoxLayout()
                body.setSpacing(2)
                dt_s = f" [{dadv.date}]" if dadv.date else ""
                tl = QLabel(f"<b>{dadv.source or dadv.id}{dt_s}:</b> {dadv.title}")
                tl.setTextFormat(Qt.TextFormat.RichText)
                tl.setWordWrap(True)
                tl.setStyleSheet("font-size: 8.9pt; border: none; background: transparent;")
                body.addWidget(tl)

                meta_bits = []
                if dadv.matched_installed_pkgs:
                    meta_bits.append(f"Affects your installed: <b>{', '.join(dadv.matched_installed_pkgs[:6])}</b>")
                if dadv.fixed_version:
                    meta_bits.append(f"Fixed in: <b>{dadv.fixed_version}</b>")
                if meta_bits:
                    ml = QLabel("  ·  ".join(meta_bits))
                    ml.setTextFormat(Qt.TextFormat.RichText)
                    ml.setWordWrap(True)
                    ml.setStyleSheet("color: #fde68a; font-size: 8.2pt; border: none; background: transparent;")
                    body.addWidget(ml)
                cl.addLayout(body, 1)

                if dadv.url:
                    rb = QPushButton("Read Advisory")
                    rb.setStyleSheet("font-size: 8pt; padding: 3px 10px;")
                    rb.clicked.connect(lambda _c=False, u=dadv.url: QDesktopServices.openUrl(QUrl(u)))
                    cl.addWidget(rb, 0, Qt.AlignmentFlag.AlignVCenter)
                self.sec_distro_layout.addWidget(card)
        self.sec_distro_layout.addStretch()

    def _update_single_advisory_app(self, adv):
        if adv.source_type == "appimage":
            self._apply_updates("single_appimage", adv.install_ref)
        elif adv.source_type == "aur":
            self._apply_updates("single_aur", adv.install_ref)
        elif adv.source_type == "nix":
            ref = adv.install_ref or "--all"
            self._apply_updates("nix_only" if ref == "--all" else "single_nix", ref)
        elif adv.source_type == "snap":
            self._apply_updates("snap_only")
        elif adv.source_type == "flatpak":
            self._apply_updates("flatpaks_only")
        else:
            self._prompt_update_all()

    # ------------------------------------------------------------------
    # Navigation & Image Loader
    # ------------------------------------------------------------------
    def _open_nav(self, key: str):
        for k, b in self.nav_buttons.items():
            b.setProperty("active", "true" if k == key else "false")
            b.style().unpolish(b)
            b.style().polish(b)

        if key in ("discover", "create", "play", "work", "develop"):
            self.stack.setCurrentIndex(0)
            self._load_storefront(key)
        elif key == "updates":
            self.stack.setCurrentIndex(3)
            if not self._pending_updates:
                self._check_updates()
        elif key == "security":
            self.stack.setCurrentIndex(7)
            if self._security_audit is None:
                self._run_security_scan()
        elif key == "installed":
            self.stack.setCurrentIndex(4)
            self._load_installed()
        elif key == "sources":
            self.stack.setCurrentIndex(5)
            self._load_sources_table()
        elif key == "help":
            self.stack.setCurrentIndex(6)

    def _start_icon_fetch(self, urls: list[str], screenshot_urls: set[str] | None = None):
        uniq = [u for u in dict.fromkeys(urls) if u]
        if not uniq:
            return
        w = ImageFetchWorker(uniq, screenshot_urls=screenshot_urls)
        w.loaded.connect(self._on_image_loaded)
        w.failed.connect(self._on_image_failed)
        self._track_worker(w)
        w.start()

    def _on_image_loaded(self, url: str, path: str):
        for tile in self._icon_targets.get(url, []):
            try:
                tile.set_icon_from_file(path)
            except RuntimeError:
                pass
        if self._spotlight_icon_label is not None and url == self._spotlight_icon_url:
            try:
                pm = QPixmap(path)
                if not pm.isNull():
                    sp_sz = _px(44, self._ui_scale, lo=32)
                    self._spotlight_icon_label.setPixmap(make_squircle_pixmap(pm, sp_sz, _px(10, self._ui_scale, lo=7)))
            except RuntimeError:
                pass
        if self._detail_icon_label is not None and url == self._detail_icon_url:
            try:
                pm = QPixmap(path)
                if not pm.isNull():
                    d_sz = getattr(self, "_detail_icon_size", 88)
                    d_rad = getattr(self, "_detail_icon_radius", 18)
                    self._detail_icon_label.setPixmap(make_squircle_pixmap(pm, d_sz, d_rad))
            except RuntimeError:
                pass
        if url in self._detail_shot_labels:
            try:
                lbl = self._detail_shot_labels[url]
                pm = QPixmap(path)
                if not pm.isNull() and pm.width() >= 120 and pm.height() >= 80:
                    lbl.set_loaded_pixmap(path, pm)
                    self._detail_shot_paths[url] = path
                else:
                    self._on_image_failed(url)
            except RuntimeError:
                pass

    def _on_image_failed(self, url: str):
        if url in self._detail_shot_labels:
            try:
                lbl = self._detail_shot_labels[url]
                lbl.hide()
                # If every screenshot slot failed/hid, hide the empty gallery card cleanly
                any_visible = any(not w.isHidden() for w in self._detail_shot_labels.values())
                if not any_visible and self._detail_shots_box is not None:
                    self._detail_shots_box.hide()
            except RuntimeError:
                pass

    def _open_screenshot_lightbox(self, clicked_url: str):
        if not self._current_detail_item or not self._detail_shot_paths:
            return
        ordered_urls = [u for u in self._current_detail_item.screenshots if u in self._detail_shot_paths]
        if not ordered_urls:
            ordered_urls = list(self._detail_shot_paths.keys())
        paths = [self._detail_shot_paths[u] for u in ordered_urls]
        start_idx = ordered_urls.index(clicked_url) if clicked_url in ordered_urls else 0
        src_lbl = str(self._current_detail_item.extra.get("screenshots_source") or "")
        dlg = ScreenshotLightboxDialog(
            self._current_detail_item.name,
            paths,
            start_index=start_idx,
            source_label=src_lbl,
            parent=self,
        )
        dlg.exec()

    # ------------------------------------------------------------------
    # Preferences & Community Disclaimer
    # ------------------------------------------------------------------
    def _save_prefs(self, *_args):
        self.cfg["default_flatpak_scope"] = self.fp_scope_combo.currentText()
        self.cfg["include_appimagehub"] = self.chk_hub.isChecked()
        self.cfg["include_am_catalog"] = self.chk_am.isChecked()
        self.cfg["include_github_search"] = self.chk_gh.isChecked()
        self.cfg["fetch_web_screenshots"] = self.chk_web_shots.isChecked()
        self.cfg["label_shortcuts_enabled"] = self.chk_label_shortcuts.isChecked()
        self.cfg["include_nix_search"] = self.chk_nix_search.isChecked()
        if hasattr(self, "chk_force_self_upd"):
            self.cfg["auto_self_update_force"] = self.chk_force_self_upd.isChecked()
        if hasattr(self, "chk_pwa_search"):
            self.cfg["include_pwa_search"] = self.chk_pwa_search.isChecked()
        if hasattr(self, "pwa_backend_combo"):
            self.cfg["pwa_default_backend"] = self._pwa_backends[self.pwa_backend_combo.currentIndex()]
        save_config(self.cfg)

    def _open_backup_migration(self, initial_tab: int = 0, import_path: str = ""):
        dlg = BackupMigrationDialog(initial_tab=initial_tab, import_path=import_path, parent=self)
        dlg.exec()

    def _open_cockpit(self):
        ok, msg = launch_imagineos_cockpit()
        self._set_status(msg)
        if not ok:
            QMessageBox.warning(self, "ImagineOS System Settings", msg)

    def _swap_myrlyn_bazaar_taskbar(self):
        ok, msg = swap_myrlyn_bazaar_shortcuts_to_chameleon()
        self._set_status(msg)
        self._append_log(f"[{'+' if ok else '!'}] {msg}")
        QMessageBox.information(self, __app_name__, msg)

    def _open_custom_pwa_dialog(self):
        dlg = PwaInstallDialog(
            default_backend=str(self.cfg.get("pwa_default_backend", "helium")),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.cfg["pwa_default_backend"] = dlg.selected_backend
        save_config(self.cfg)
        custom_item = AppItem(
            id=f"pwa:{dlg.pwa_name.lower().replace(' ', '-')}",
            name=dlg.pwa_name or dlg.pwa_url,
            summary=f"Standalone {dlg.selected_backend.title()} Web App ({dlg.pwa_url})",
            version="Web App",
            source_type="pwa",
            source_label=f"PWA · {dlg.selected_backend.title()}",
            install_ref=dlg.pwa_name,
            homepage_url=dlg.pwa_url,
            extra={
                "pwa_url": dlg.pwa_url,
                "pwa_category": dlg.pwa_category,
                "pwa_backend": dlg.selected_backend,
            },
        )
        self._execute_direct_action("install", custom_item)

    def _on_toggle_default_pkgmgr(self, checked: bool):
        _, msg = set_chameleon_as_default_package_manager(enable=checked)
        self.cfg = load_config()
        self._set_status(msg)
        self._append_log(f"[+] {msg}")

    def _on_toggle_tray_autostart(self, checked: bool):
        _, msg = set_tray_autostart(enable=checked)
        self.cfg = load_config()
        self._set_status(msg)
        self._append_log(f"[+] {msg}")

    def _on_toggle_replace_native_updater(self, checked: bool):
        _, msg = set_replace_native_updater(enable=checked)
        self.cfg = load_config()
        if checked and hasattr(self, "chk_tray_autostart"):
            self.chk_tray_autostart.blockSignals(True)
            self.chk_tray_autostart.setChecked(True)
            self.chk_tray_autostart.blockSignals(False)
        self._set_status(msg)
        self._append_log(f"[+] {msg}")

    def _launch_tray_now(self):
        ok = launch_tray_daemon()
        self._set_status("Chameleon Taskbar Update Notifier launched in system tray." if ok else "Could not find chameleon-tray binary.")

    def _on_toggle_hide_snaps(self, checked: bool):
        self.cfg["hide_snaps"] = bool(checked)
        save_config(self.cfg)
        self._section_cache.clear()
        show_snap = should_show_snaps(self.cfg)
        if "snap" in self.source_chips:
            btn = self.source_chips["snap"]
            btn.setVisible(show_snap)
            btn.setChecked(show_snap)
            btn.setProperty("checked", "true" if show_snap else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if hasattr(self, "lbl_snap_status"):
            if checked:
                self.lbl_snap_status.setText("📦 Snap / snapd is completely hidden across Storefront, Search, Updates & My Apps")
            else:
                st = detect_snap_status()
                self.lbl_snap_status.setText(
                    f"📦 Snap Active ({st['version'] or 'snapd installed'}) — installed Snap apps are auto-labeled 'SNAP'"
                    if st["installed"]
                    else "📦 Snap visibility restored — click 'Set Up Snap / 3rd-Party Backends…' to install snapd or a custom backend"
                )
        self._set_status("Snap / snapd hidden completely across Chameleon." if checked else "Snap / snapd visibility enabled.")

    def _prompt_setup_snap(self, pending_pkg_name: str = ""):
        dlg = SnapSetupDialog(self.distro, pending_pkg_name=pending_pkg_name, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            ref = f"{dlg.selected_method}|{dlg.custom_store_url}" if dlg.custom_store_url else dlg.selected_method
            self._apply_updates("snap_setup", target_ref=ref)

    def _prompt_setup_nix(self, pending_pkg_name: str = ""):
        dlg = NixSetupDialog(self.distro, pending_pkg_name=pending_pkg_name, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_updates("nix_setup", target_ref=dlg.selected_method)

    def _open_repo_catalog_dialog(self, initial_tab: int = 0):
        existing_native = {str(r.get("alias") or r.get("name") or "") for r in list_native_repos()}
        existing_fp = {str(r.get("name") or "") for r in list_flatpak_remotes()}
        dlg = CuratedRepoCatalogDialog(
            self.distro,
            existing_native_aliases=existing_native,
            existing_flatpak_remotes=existing_fp,
            parent=self,
        )
        dlg.tabs.setCurrentIndex(initial_tab)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        added_nx, rem_nx = sync_nix_sources_to_registry(dlg.selected_nix_sources, log_cb=self._append_log)
        if added_nx or rem_nx:
            self._set_status(f"Updated 3rd-party Nix sources (+{added_nx}, -{rem_nx}).")
        for entry in dlg.repos_to_add:
            scope = "system" if self.cfg.get("default_flatpak_scope", "system") == "system" else "user"
            ok_r, msg_r, _ = add_repository(
                "flatpak" if entry.kind == "flatpak" else "native",
                entry.id,
                entry.url,
                scope=scope,
                gpg_key=entry.gpg_key,
                log_cb=self._append_log,
            )
            self._append_log(f"[{'+' if ok_r else '!'}] {entry.name}: {msg_r}")
        if dlg.repos_to_add:
            self._load_sources_table()
        if added_nx or rem_nx or dlg.repos_to_add:
            QMessageBox.information(
                self,
                "Sources & Repositories Updated",
                f"Nix sources updated (+{added_nx} / -{rem_nx}) and {len(dlg.repos_to_add)} repository/remote(s) processed.\n"
                "Check the console drawer for details.",
            )

    def _open_shortcut_labeler(self):
        prune_orphaned_flatpak_overrides()
        cands = scan_shortcuts_for_labeling(cfg=self.cfg)
        if not cands:
            ans = QMessageBox.question(
                self,
                "Flatpak & AppImage Shortcut Labels",
                "All detected Flatpak & AppImage shortcuts are already labeled (FPAK / AIMG) — or none were found.\n\n"
                "Would you like to restore all Chameleon-labeled shortcuts back to their original names?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._restore_shortcut_labels_action()
            return
        dlg = ShortcutLabelDialog(cands, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self._set_status("Shortcut labeling cancelled — no shortcuts were modified.")
            return
        if dlg.restore_requested:
            self._restore_shortcut_labels_action()
            return
        if not dlg.selected_candidates:
            self._set_status("No shortcuts selected for labeling.")
            return
        res = apply_shortcut_labels(dlg.selected_candidates, cfg=self.cfg, log_cb=self._append_log)
        msg = f"Labeled {res['updated']} Flatpak/AppImage shortcut(s) with FPAK / AIMG!"
        if res["errors"]:
            msg += f" ({res['errors']} skipped due to permissions/errors)"
        self._set_status(msg)
        QMessageBox.information(self, "Shortcuts Labeled", f"{msg}\n\nYour Application Menu cache has been refreshed.")

    def _restore_shortcut_labels_action(self):
        res = restore_shortcut_labels(log_cb=self._append_log)
        msg = f"Restored {res['restored']} shortcut(s) back to their original names."
        self._set_status(msg)
        QMessageBox.information(self, "Shortcut Labels Restored", msg)

    def _open_duplicate_shortcut_cleaner(self):
        groups = scan_duplicate_shortcuts(cfg=self.cfg)
        dupe_paths = {d.path for g in groups for d in g.duplicates}
        broken = scan_broken_shortcuts(exclude_paths=dupe_paths)
        if not groups and not broken:
            ans = QMessageBox.question(
                self,
                "Clean Duplicate & Broken Shortcuts",
                "No duplicate or broken shortcuts were found in your Application Menu or Desktop!\n\n"
                "Would you like to scan for any unlabeled Flatpak / AppImage / PWA / Nix / Snap shortcuts instead?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._open_shortcut_labeler()
            return
        dlg = DuplicateShortcutCleanupDialog(groups, broken=broken, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self._set_status("Duplicate shortcut cleanup cancelled — no files were modified.")
            return
        res = cleanup_duplicate_shortcuts(
            groups,
            selected_duplicate_paths=dlg.selected_duplicate_paths,
            broken_shortcuts=broken,
            selected_broken_paths=dlg.selected_broken_paths,
            label_kept=dlg.label_kept,
            also_label_all_unlabeled=dlg.also_label_all,
            permanent_delete=dlg.permanent_delete,
            cfg=self.cfg,
            log_cb=self._append_log,
        )
        where = "permanently deleted" if dlg.permanent_delete else "moved to Trash"
        b_part = f", {res.get('broken_removed', 0)} broken removed" if res.get("broken_removed") else ""
        msg = f"Removed {res['removed']} duplicate shortcut(s){b_part} ({where}) and labeled {res['labeled']} shortcut(s) by type!"
        if res["errors"]:
            msg += f" ({res['errors']} error(s))"
        self._set_status(msg)
        QMessageBox.information(self, "Shortcuts Cleaned", f"{msg}\n\nYour Application Menu cache has been refreshed.")

    def _ensure_community_acknowledged(self) -> bool:
        dis_key, _ = self._community_cfg_keys()
        if self.cfg.get(dis_key, False):
            return True
        dlg = CommunityDisclaimerDialog(self, family=self.distro["family"])
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.dont_show_again:
                self.cfg[dis_key] = True
                save_config(self.cfg)
            return True
        return False

    def _reset_community_disclaimer(self):
        dis_key, _ = self._community_cfg_keys()
        self.cfg[dis_key] = False
        save_config(self.cfg)
        label = "AUR" if self.is_arch else "OPI"
        self._set_status(f"{label} community disclaimer reset — it will appear next time {label} is used.")

    def _on_source_chip_toggled(self, key: str, checked: bool):
        btn = self.source_chips[key]
        _, comm_en_key = self._community_cfg_keys()
        if key == self.community_type and checked:
            if not self._ensure_community_acknowledged():
                btn.setChecked(False)
                btn.setProperty("checked", "false")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
                return
            self.cfg[comm_en_key] = True
            save_config(self.cfg)
            self.opi_banner.setVisible(True)
        elif key == self.community_type and not checked:
            self.cfg[comm_en_key] = False
            save_config(self.cfg)
            self.opi_banner.setVisible(False)

        btn.setProperty("checked", "true" if checked else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        if self.search_input.text().strip():
            self._run_search()

    # ------------------------------------------------------------------
    # Search Flow
    # ------------------------------------------------------------------
    def _quick_search(self, query: str):
        self.search_input.setText(query)
        self._run_search()

    def _run_search(self):
        q = self.search_input.text().strip()
        if not q:
            return
        active_sources = {k for k, b in self.source_chips.items() if b.isChecked()}
        if not active_sources:
            QMessageBox.information(self, __app_name__, "Enable at least one package source filter to search.")
            return

        for b in self.nav_buttons.values():
            b.setProperty("active", "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.stack.setCurrentIndex(1)
        self.search_title_lbl.setText(f'Search Results for "{q}"')
        self._set_status(f"Searching {', '.join(sorted(active_sources))} for '{q}'…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        w = SearchWorker(q, active_sources, self.cfg)
        w.finished_search.connect(self._on_search_done)
        self._track_worker(w)
        w.start()

    def _on_search_done(self, items: list, err: str):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        self._search_results = items
        self._clear_layout(self.results_layout)
        self._icon_targets.clear()

        if err:
            self._append_log(f"[!] Search error: {err}")
        if not items:
            comm_lbl = self.distro["community_label"]
            empty = QLabel(
                f"No results found for '{self.search_input.text().strip()}'.\n"
                f"Try enabling additional sources (like {comm_lbl}) or pasting a GitHub owner/repo directly."
            )
            empty.setStyleSheet("color: #a6adc8; padding: 24px;")
            empty.setWordWrap(True)
            self.results_layout.addWidget(empty)
            self.results_layout.addStretch()
            self.search_count_lbl.setText("0 results")
            self._set_status("Search finished — 0 matches.")
            return

        cols = self._grid_columns()
        self._last_grid_cols = cols
        sc = self._ui_scale
        grid_w = QWidget()
        grid_w.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(_px(12, sc, lo=8))
        grid.setVerticalSpacing(_px(10, sc, lo=7))
        for c_idx in range(cols):
            grid.setColumnStretch(c_idx, 1)

        counts: dict[str, int] = {}
        icon_urls: list[str] = []
        for idx, it in enumerate(items):
            counts[it.source_type] = counts.get(it.source_type, 0) + 1
            tile = StoreAppTile(it, scale=sc)
            tile.clicked_detail.connect(self._open_detail)
            tile.action_requested.connect(self._handle_card_action)
            grid.addWidget(tile, idx // cols, idx % cols)
            if it.icon_url:
                icon_urls.append(it.icon_url)
                self._icon_targets.setdefault(it.icon_url, []).append(tile)

        self.results_layout.addWidget(grid_w)
        self.results_layout.addStretch()

        order = (self.native_type, "rpm", "pacman", "flatpak", "appimage", self.community_type, "opi", "aur")
        seen_o = set()
        summary_bits = []
        for k in order:
            if k in counts and k not in seen_o:
                seen_o.add(k)
                summary_bits.append(f"{counts[k]} {get_source_badge(k)['short']}")
        self.search_count_lbl.setText(f"{len(items)} results ({' · '.join(summary_bits)})")
        self._set_status(f"Found {len(items)} results for '{self.search_input.text().strip()}'.")
        self._start_icon_fetch(icon_urls)

    # ------------------------------------------------------------------
    # Actions (Install, Remove, Launch, Set Source)
    # ------------------------------------------------------------------
    def _handle_card_action(self, action: str, item: AppItem):
        if action == "details":
            self._open_detail(item)
            return
        if action == "launch":
            ok, msg = launch_installed_app(item)
            self._set_status(msg)
            self._append_log(f"[{'+' if ok else '!'}] {msg}")
            if not ok:
                QMessageBox.information(self, __app_name__, msg)
            return
        if action == "set_source":
            slug = item.extra.get("appimage_slug") or item.install_ref
            cur = item.extra.get("repo") or item.homepage_url or ""
            text, ok = QInputDialog.getText(
                self,
                "Set AppImage Update Source",
                f"GitHub repository (owner/repo or URL) or direct .AppImage URL for {item.name}:",
                text=cur,
            )
            if ok and text.strip():
                success, msg = set_appimage_source(slug, text.strip())
                self._append_log(f"[{'+' if success else '!'}] {msg}")
                self._set_status(msg)
                if success:
                    self._load_installed()
            return

        if item.source_type in ("nix", "nix_flake") and action == "install":
            if not detect_nix_status()["installed"]:
                self._prompt_setup_nix(pending_pkg_name=item.name)
                return

        if item.source_type == "pwa" and action == "install":
            dlg = PwaInstallDialog(
                default_name=item.name,
                default_url=str(item.extra.get("pwa_url") or item.homepage_url or ""),
                default_category=str(item.extra.get("pwa_category") or item.category or "work"),
                default_backend=str(self.cfg.get("pwa_default_backend", "helium")),
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            self.cfg["pwa_default_backend"] = dlg.selected_backend
            save_config(self.cfg)
            item.name = dlg.pwa_name or item.name
            item.homepage_url = dlg.pwa_url
            item.extra["pwa_url"] = dlg.pwa_url
            item.extra["pwa_category"] = dlg.pwa_category
            item.extra["pwa_backend"] = dlg.selected_backend
            self._execute_direct_action("install", item)
            return

        if item.source_type == "snap" and action == "install":
            if not detect_snap_status()["installed"]:
                self._prompt_setup_snap(pending_pkg_name=item.name)
                return

        if item.source_type in ("opi", "aur", "pacstall", "copr", "guru", "sbo") and action == "install":
            if not self._ensure_community_acknowledged():
                return

        if self._active_worker is not None and self._active_worker.isRunning():
            QMessageBox.information(self, __app_name__, "Another package operation is currently running.")
            return

        # Run YaST-style non-destructive dependency preflight BEFORE installing native/community packages!
        if action == "install" and item.source_type not in ("flatpak", "appimage", "nix", "nix_flake", "snap", "pwa"):
            self._run_preflight_check(item, interactive_only=False)
            return

        self._execute_direct_action(action, item)

    def _run_preflight_check(self, item: AppItem, interactive_only: bool = False):
        self._set_status(f"Checking dependencies & conflicts for {item.name}…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        w = PreflightWorker(item, interactive_only=interactive_only)
        w.finished_preflight.connect(self._on_preflight_done)
        self._track_worker(w)
        w.start()

    def _on_preflight_done(self, item: AppItem, res: DependencyCheckResult, interactive_only: bool):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        if res.ok:
            if interactive_only:
                QMessageBox.information(self, "Dependency Check Passed", f"✓ {item.name}\n\n{res.summary}")
                self._set_status(f"Dependency check passed for {item.name}.")
            else:
                self._execute_direct_action("install", item)
            return

        dlg = DependencyResolverDialog(item, res, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen_option is not None:
            self._execute_resolution_option(dlg.chosen_option, item)
        else:
            self._set_status(f"Cancelled installation of {item.name} (system unchanged).")

    def _execute_resolution_option(self, option: DependencyResolutionOption, item: AppItem):
        self.console.show()
        self.btn_toggle_log.setText("Hide Console")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        self.progress_bar.show()
        self.btn_cancel.show()
        self._set_status(f"Resolving dependencies for {item.name}: {option.title}…")
        self._append_log(f"\n=== Dependency Resolution: {option.title} ===")
        target_item = item
        if option.action_kind == "switch_alternate":
            alt = (option.action_payload or {}).get("alternate")
            if isinstance(alt, AppItem):
                target_item = alt
        self._active_action_info = ("install", target_item) if option.action_kind != "cancel" else None
        w = ResolveActionWorker(option, item, self.cfg)
        w.log_line.connect(self._append_log)
        w.progress.connect(self.progress_bar.setValue)
        w.finished_action.connect(self._on_action_done)
        self._active_worker = w
        self._track_worker(w)
        w.start()

    def _execute_direct_action(self, action: str, item: AppItem):
        self.console.show()
        self.btn_toggle_log.setText("Hide Console")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        self.progress_bar.show()
        self.btn_cancel.show()
        verb = "Installing" if action == "install" else "Removing"
        self._set_status(f"{verb} {item.name} ({item.source_label})…")
        self._append_log(f"\n=== {verb} {item.name} [{item.source_label}] ===")

        self._active_action_info = (action, item)
        w = ActionWorker(action, item, self.cfg)
        w.log_line.connect(self._append_log)
        w.progress.connect(self.progress_bar.setValue)
        w.finished_action.connect(self._on_action_done)
        self._active_worker = w
        self._track_worker(w)
        w.start()

    def _sync_installed_state(self, target: AppItem, installed: bool):
        """Immediately synchronize installed flag across Detail, Search, and Storefront caches."""
        target.installed = installed
        if not installed:
            target.extra.pop("local_path", None)

        def _matches(a: AppItem, b: AppItem) -> bool:
            if a is b or a.id == b.id:
                return True
            if a.source_type == b.source_type and a.install_ref and a.install_ref == b.install_ref:
                return True
            return False

        if self._current_detail_item is not None:
            if _matches(self._current_detail_item, target):
                self._current_detail_item.installed = installed
                if not installed:
                    self._current_detail_item.extra.pop("local_path", None)
            for alt in self._current_detail_item.alternates:
                if _matches(alt, target):
                    alt.installed = installed

        for sr in self._search_results:
            if _matches(sr, target):
                sr.installed = installed

        for shelves in self._section_cache.values():
            for items in shelves.values():
                for it in items:
                    if _matches(it, target):
                        it.installed = installed

    def _on_action_done(self, ok: bool, msg: str, needs_reboot: bool):
        action_info = self._active_action_info
        self._active_action_info = None
        self._active_worker = None
        self.btn_cancel.hide()
        self.progress_bar.setValue(100 if ok else 0)
        self._set_status(msg)
        self._append_log(f"[{'+' if ok else '!'}] {msg}")
        self._refresh_auth_indicator()

        if ok and action_info is not None:
            act, item = action_info
            if act in ("install", "remove"):
                self._sync_installed_state(item, installed=(act == "install"))
                if self.stack.currentIndex() == 2 and self._current_detail_item is not None:
                    # Flip GET · Install <-> Open + Remove immediately on the live detail page!
                    self._render_detail_view(self._current_detail_item)
                elif self.stack.currentIndex() == 0:
                    # Refresh active storefront section tiles from updated cache
                    active_sec = next(
                        (k for k, btn in self.nav_buttons.items() if btn.isChecked() and k in self._section_cache),
                        None,
                    )
                    if active_sec:
                        self._render_storefront(active_sec, self._section_cache[active_sec])

        if needs_reboot:
            QMessageBox.information(
                self,
                "Reboot Recommended",
                f"{msg}\n\nReboot your system to activate the updated snapshot/kernel.",
            )
        elif not ok:
            # Reactive conflict recovery: if an AUR/pacman install hit a conflict mid-transaction,
            # open DependencyResolverDialog right away with 1-click Atomic Swap!
            if action_info is not None and action_info[0] == "install":
                rt_confs = action_info[1].extra.pop("runtime_conflicts", None)
                rt_raw = action_info[1].extra.pop("runtime_conflict_raw", "")
                if rt_confs:
                    res = build_conflict_resolution_result(action_info[1], rt_confs, raw_output=rt_raw)
                    dlg = DependencyResolverDialog(action_info[1], res, parent=self)
                    if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen_option is not None:
                        self._execute_resolution_option(dlg.chosen_option, action_info[1])
                        return
            QMessageBox.warning(self, __app_name__, msg)
        if self.stack.currentIndex() == 4:
            self._load_installed()
        elif self.stack.currentIndex() == 1 and self.search_input.text().strip():
            self._run_search()

    # ------------------------------------------------------------------
    # Updates Actions
    # ------------------------------------------------------------------
    def _check_updates(self):
        self.btn_check_upd.setEnabled(False)
        target_desc = "Pacman, AUR, Flatpaks & AppImages" if self.is_arch else "AppImages, Flatpaks, RPMs & bundled apps"
        self._set_status(f"Checking {target_desc} for updates…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        w = UpdateCheckWorker()
        w.log_line.connect(self._append_log)
        w.finished_check.connect(self._on_updates_checked)
        self._track_worker(w)
        w.start()

    def _on_updates_checked(self, updates: list, news: list | None = None):
        self.btn_check_upd.setEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        self._pending_updates = updates
        self.updates_table.setRowCount(0)

        # Render current repo / AUR / distro news & advisories above the updates table
        self._clear_layout(self.updates_news_layout)
        if news:
            src_name = news[0].get("source", "Repository News & Advisories")
            nh = QLabel(f"📰 Current {src_name} — Check before upgrading:")
            nh.setStyleSheet("color: #e9d5ff; font-size: 9.2pt; font-weight: 700; border: none; background: transparent;")
            self.updates_news_layout.addWidget(nh)
            for ni in news[:4]:
                nrow = QHBoxLayout()
                nd = f"[{ni['date']}] " if ni.get("date") else ""
                nl = QLabel(f"• {nd}{ni.get('title', '')}")
                nl.setWordWrap(True)
                nl.setStyleSheet("color: #cdd6f4; font-size: 8.4pt; border: none; background: transparent;")
                nrow.addWidget(nl, 1)
                if ni.get("url"):
                    nbtn = QPushButton("Read")
                    nbtn.setStyleSheet("font-size: 7.8pt; padding: 1px 8px;")
                    nbtn.clicked.connect(lambda _c=False, u=ni["url"]: QDesktopServices.openUrl(QUrl(u)))
                    nrow.addWidget(nbtn)
                self.updates_news_layout.addLayout(nrow)
            self.updates_news_card.show()
        else:
            self.updates_news_card.hide()

        self.nav_buttons["updates"].setText(f"↻  Updates ({len(updates)})" if updates else "↻  Updates")

        for row_idx, upd in enumerate(updates):
            self.updates_table.insertRow(row_idx)
            self.updates_table.setItem(row_idx, 0, QTableWidgetItem(upd.name))
            self.updates_table.setCellWidget(row_idx, 1, make_source_pill(upd.source_type))
            self.updates_table.setItem(row_idx, 2, QTableWidgetItem(upd.source_label))
            self.updates_table.setItem(
                row_idx, 3, QTableWidgetItem(f"{upd.current_version} → {upd.new_version}")
            )
            cvss = float(upd.extra.get("cvss") or 0.0)
            sev = str(upd.extra.get("severity") or "")
            if cvss > 0 and sev:
                sev_col = {
                    "CRITICAL": ("#7f1d1d", "#ef4444", "#fecaca"),
                    "HIGH": ("#7c2d12", "#f97316", "#fed7aa"),
                    "MEDIUM": ("#713f12", "#eab308", "#fef08a"),
                    "LOW": ("#1e3a8a", "#3b82f6", "#bfdbfe"),
                }.get(sev, ("#1e293b", "#64748b", "#e2e8f0"))
                clbl = QLabel(f"{sev} {cvss:.1f}")
                clbl.setToolTip(str(upd.extra.get("urgency") or ""))
                clbl.setStyleSheet(
                    f"background: {sev_col[0]}; border: 1px solid {sev_col[1]}; color: {sev_col[2]}; "
                    "border-radius: 7px; padding: 1px 6px; font-size: 7.8pt; font-weight: 700;"
                )
                self.updates_table.setCellWidget(row_idx, 4, clbl)
            else:
                self.updates_table.setItem(row_idx, 4, QTableWidgetItem("Routine"))

            if upd.source_type == "chameleon_self":
                btn = QPushButton("UPDATE APP")
                btn.setProperty("pill", "get")
                btn.setToolTip(f"Self-update Chameleon Installer & TUI to v{upd.new_version} from GitHub Releases")
                btn.clicked.connect(lambda _c=False: self._apply_updates("self_update"))
                self.updates_table.setCellWidget(row_idx, 5, btn)
            elif upd.source_type == "appimage":
                btn = QPushButton("UPDATE")
                btn.setProperty("pill", "get")
                btn.setToolTip("Update this AppImage now (or check 'Also update AppImages' in Update All)")
                btn.clicked.connect(lambda _c=False, r=upd.install_ref: self._apply_updates("single_appimage", r))
                self.updates_table.setCellWidget(row_idx, 5, btn)
            elif upd.source_type == "aur":
                btn = QPushButton("UPDATE")
                btn.setProperty("pill", "get")
                btn.setToolTip("Build & update this individual AUR package now")
                btn.clicked.connect(lambda _c=False, r=upd.install_ref or upd.name: self._apply_updates("single_aur", r))
                self.updates_table.setCellWidget(row_idx, 5, btn)
            elif upd.source_type == "nix":
                btn = QPushButton("UPDATE")
                btn.setProperty("pill", "get")
                ref = upd.install_ref or "--all"
                btn.setToolTip("Refresh Nixpkgs and upgrade this Nix package now")
                btn.clicked.connect(
                    lambda _c=False, r=ref: self._apply_updates("nix_only" if r == "--all" else "single_nix", r)
                )
                self.updates_table.setCellWidget(row_idx, 5, btn)
            elif upd.source_type == "snap":
                btn = QPushButton("UPDATE")
                btn.setProperty("pill", "get")
                btn.setToolTip("Refresh Snap packages now")
                btn.clicked.connect(lambda _c=False: self._apply_updates("snap_only"))
                self.updates_table.setCellWidget(row_idx, 5, btn)
            else:
                self.updates_table.setItem(row_idx, 5, QTableWidgetItem("Included in Update All"))

        self._set_status(f"Found {len(updates)} available update(s)." if updates else "Everything is up to date!")

    def _prompt_update_all(self):
        if self._active_worker is not None and self._active_worker.isRunning():
            QMessageBox.information(self, __app_name__, "Another operation is already running.")
            return
        dlg = UpdateAllDialog(
            self._pending_updates,
            self.distro,
            default_include_appimages=bool(self.cfg.get("update_all_include_appimages", True)),
            default_cleanup_old=bool(self.cfg.get("update_all_cleanup_old_appimages", False)),
            default_include_aur=bool(self.cfg.get("update_all_include_aur", True)),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.cfg["update_all_include_appimages"] = dlg.include_appimages
        self.cfg["update_all_cleanup_old_appimages"] = dlg.cleanup_old_appimages
        if self.is_arch:
            self.cfg["update_all_include_aur"] = dlg.include_aur
        save_config(self.cfg)
        mode = "all" if dlg.include_appimages else "all_no_appimages"
        self._apply_updates(
            mode,
            include_appimages=dlg.include_appimages,
            cleanup_old_appimages=dlg.cleanup_old_appimages,
            include_aur=dlg.include_aur,
        )

    def _apply_updates(
        self,
        mode: str,
        target_ref: str = "",
        include_appimages: bool = True,
        cleanup_old_appimages: bool = False,
        include_aur: bool = True,
    ):
        if mode in ("aur_only", "single_aur") and not self._ensure_community_acknowledged():
            return
        if self._active_worker is not None and self._active_worker.isRunning():
            if mode != "self_update_silent":
                QMessageBox.information(self, __app_name__, "Another operation is already running.")
            return
        silent_mode = mode == "self_update_silent"
        if not silent_mode:
            self.console.show()
            self.btn_toggle_log.setText("Hide Console")
            self.btn_cancel.show()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        self.progress_bar.show()
        self._last_update_mode = mode
        mode_desc = (
            "System + Flatpaks"
            + (" + AppImages" if mode == "all" and include_appimages else "")
            + (" + AUR" if self.is_arch and include_aur else "")
            if mode in ("all", "all_no_appimages")
            else (
                "Chameleon Silent Auto-Update"
                if mode == "self_update_silent"
                else (
                    "Chameleon Installer Self-Update"
                    if mode == "self_update"
                    else (
                        f"AUR: {target_ref}"
                        if mode == "single_aur"
                        else (
                            "Nixpkgs Profile Upgrade"
                            if mode == "nix_only"
                            else (
                                f"Nix: {target_ref}"
                                if mode == "single_nix"
                                else ("Snap Refresh" if mode == "snap_only" else mode)
                            )
                        )
                    )
                )
            )
        )
        self._set_status(f"Applying updates ({mode_desc})…")
        self._append_log(f"\n=== Running Updates ({mode_desc}) ===")

        w = ApplyUpdatesWorker(
            mode,
            target_ref,
            include_appimages=include_appimages,
            cleanup_old_appimages=cleanup_old_appimages,
            include_aur=include_aur,
        )
        w.log_line.connect(self._append_log)
        w.progress.connect(self.progress_bar.setValue)
        w.finished_apply.connect(self._on_apply_updates_done)
        self._active_worker = w
        self._track_worker(w)
        w.start()

    def _on_apply_updates_done(self, ok: bool, msg: str, needs_reboot: bool):
        self._active_worker = None
        self.btn_cancel.hide()
        self.progress_bar.setValue(100 if ok else 0)
        self._set_status(msg)
        self._append_log(f"[{'+' if ok else '!'}] {msg}")
        self._refresh_auth_indicator()
        if self._last_update_mode in ("self_update", "self_update_silent") and ok:
            self.self_update_banner.hide()
            self.btn_self_upd_sb.setText("✓ Chameleon Updated")
            if self._last_update_mode == "self_update_silent" or bool(self.cfg.get("auto_self_update_force", True)):
                self._set_status(f"✓ {msg} — restarting Chameleon automatically…")
                self._auto_restart_scheduled = True
                if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                    QTimer.singleShot(350, self._restart_chameleon)
                return
            ans = QMessageBox.question(
                self,
                "Chameleon Installer Updated",
                f"{msg}\n\nRestart Chameleon Installer now to run the new version?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._restart_chameleon()
                return
        elif self._last_update_mode == "self_update_silent" and not ok:
            # Never interrupt the user with a modal dialog if a background silent check/update hit a network hiccup
            self.self_update_lbl.setText(f"Chameleon update available — click 'Update Chameleon Now' to retry ({msg})")
            self.self_update_banner.show()
            return
        elif needs_reboot:
            QMessageBox.information(
                self,
                "Reboot Recommended",
                f"{msg}\n\nA kernel or core atomic snapshot update was installed — please reboot when convenient.",
            )
        elif not ok:
            QMessageBox.warning(self, __app_name__, msg)
        self._check_updates()

    def _check_self_update(self, manual: bool = False):
        if manual:
            self.btn_self_upd_sb.setEnabled(False)
            self._set_status("Checking GitHub Releases for Chameleon Installer updates…")
        w = SelfUpdateCheckWorker(force=manual)
        w.finished_check.connect(lambda info: self._on_self_update_checked(info, manual=manual))
        self._track_worker(w)
        w.start()

    def _on_self_update_checked(self, info: SelfUpdateInfo | None, manual: bool = False):
        self.btn_self_upd_sb.setEnabled(True)
        if info is None:
            if manual:
                QMessageBox.warning(self, __app_name__, "Could not check GitHub Releases for Chameleon updates.")
            return
        self._self_update_info = info
        if info.error:
            if manual:
                self._set_status(info.error)
                QMessageBox.warning(self, __app_name__, info.error)
            return
        if info.update_available:
            self.btn_self_upd_now.show()
            self.btn_self_upd_notes.show()
            self.self_update_lbl.setText(
                f"✨ Chameleon Installer v{info.latest_version} is available! "
                f"(Current: v{info.current_version} · Package: {info.asset_kind_label})"
            )
            self.self_update_banner.show()
            self.btn_self_upd_sb.setText(f"⬆ Update to v{info.latest_version}")
            # Silently auto-update Chameleon without password prompts or user clicks when enabled (default ON)
            if (
                bool(self.cfg.get("auto_self_update_force", True))
                and self._auto_self_upd_attempted_ver != info.latest_version
                and (self._active_worker is None or not self._active_worker.isRunning())
            ):
                self._auto_self_upd_attempted_ver = info.latest_version
                self.btn_self_upd_now.hide()
                self.self_update_lbl.setText(
                    f"⬆ Silently updating Chameleon to v{info.latest_version} in the background (no password needed)…"
                )
                self._set_status(f"Auto-updating Chameleon to v{info.latest_version}…")
                if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                    self._apply_updates("self_update_silent")
            elif manual:
                self._set_status(f"Chameleon v{info.latest_version} is available — click 'Update Chameleon Now' to install.")
        else:
            self.self_update_banner.hide()
            if manual:
                self._set_status(f"Chameleon Installer is up to date (v{info.current_version}).")
                QMessageBox.information(
                    self,
                    __app_name__,
                    f"Chameleon Installer & TUI is already up to date!\n\n"
                    f"Installed: v{info.current_version}\n"
                    f"Latest GitHub Release: v{info.latest_version}\n"
                    f"Distro Package Target: {info.asset_kind_label}",
                )

    def _open_self_update_notes(self):
        if self._self_update_info and self._self_update_info.release_url:
            QDesktopServices.openUrl(QUrl(self._self_update_info.release_url))

    def _restart_chameleon(self):
        exe = shutil.which("chameleon-installer") or sys.argv[0]
        try:
            # Preserve the active single-login session across automatic self-update restarts
            # via an encrypted, single-use tmpfs handoff (never forces a second password prompt!)
            child_env = os.environ.copy()
            handoff = AUTH_SESSION.export_restart_handoff()
            if handoff:
                child_env.update(handoff)
            # Release single-instance lock before spawning replacement so the new process acquires it cleanly
            if self._instance_guard is not None:
                self._instance_guard.release()
            subprocess.Popen([exe], env=child_env, start_new_session=True)
            QApplication.quit()
        except Exception as exc:
            QMessageBox.information(self, __app_name__, f"Please close and reopen Chameleon Installer ({exc}).")

    def handle_external_activation(self, args: list[str]):
        """Handle a second launch attempt by raising this window and dispatching its CLI args."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

        if "--updates" in args:
            self._open_nav("updates")
        elif "--installed" in args:
            self._open_nav("installed")
        elif "--sources" in args:
            self._open_nav("sources")
        elif "--security" in args:
            self._open_nav("security")
        elif "--settings" in args:
            self._open_nav("settings")

        if "--backup" in args:
            QTimer.singleShot(250, lambda: self._open_backup_migration(initial_tab=0))
        elif "--import" in args:
            idx = args.index("--import")
            bp = args[idx + 1] if idx + 1 < len(args) else ""
            QTimer.singleShot(250, lambda p=bp: self._open_backup_migration(initial_tab=1, import_path=p))

        if "--auto-update" in args:
            QTimer.singleShot(300, self._prompt_update_all)
        elif "--self-update" in args:
            QTimer.singleShot(300, lambda: self._apply_updates("self_update"))

        if "--search" in args:
            idx = args.index("--search")
            if idx + 1 < len(args):
                self.search_input.setText(args[idx + 1])
                self._run_search()
        else:
            for pos in args:
                if pos.startswith("-"):
                    continue
                if pos.startswith(("appstream://", "snap://")):
                    q = pos.split("://", 1)[1].strip("/").split("/")[-1]
                    if q:
                        self.search_input.setText(q)
                        self._run_search()
                    break
                if pos.lower().endswith(".appimage") and Path(pos).is_file():
                    self._append_log(f"[*] Opened AppImage via Default Package Manager: {pos}")
                    break

        self._set_status("Chameleon Installer is already running — focused existing window.")

    # ------------------------------------------------------------------
    # Installed ("My Apps") & AppImage Adopt / Scan
    # ------------------------------------------------------------------
    def _load_installed(self):
        self._set_status("Loading installed AppImages, Flatpaks & native packages…")
        w = InstalledLoadWorker(self.inst_search.text().strip())
        w.finished_load.connect(self._on_installed_loaded)
        self._track_worker(w)
        w.start()

    def _on_installed_loaded(self, ai: list, fp: list, native: list):
        self._installed_cache = (ai, fp, native)
        self._render_installed_list()
        n_lbl = "Pacman/AUR" if self.is_arch else "RPM"
        self._set_status(f"Loaded {len(ai)} AppImages, {len(fp)} Flatpaks, and {len(native)} {n_lbl} packages.")

    def _render_installed_list(self):
        ai, fp, native = self._installed_cache
        idx = self.inst_filter_combo.currentIndex()
        q = self.inst_search.text().strip().lower()
        items = ai if idx == 1 else (fp if idx == 2 else (native if idx == 3 else ai + fp + native[:80]))
        if q:
            items = [it for it in items if q in it.name.lower() or q in it.summary.lower()]

        self._clear_layout(self.inst_layout)
        if not items:
            lbl = QLabel("No matching installed items found. Use '+ Adopt AppImage' to track existing AppImages!")
            lbl.setStyleSheet("color: #a6adc8; padding: 20px;")
            self.inst_layout.addWidget(lbl)
            self.inst_layout.addStretch()
            return

        cols = self._grid_columns()
        self._last_grid_cols = cols
        sc = self._ui_scale
        grid_w = QWidget()
        grid_w.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(_px(12, sc, lo=8))
        grid.setVerticalSpacing(_px(10, sc, lo=7))
        for c_idx in range(cols):
            grid.setColumnStretch(c_idx, 1)
        icon_urls: list[str] = []
        for i, it in enumerate(items):
            tile = StoreAppTile(it, scale=sc)
            tile.clicked_detail.connect(self._open_detail)
            tile.action_requested.connect(self._handle_card_action)
            grid.addWidget(tile, i // cols, i % cols)
            if it.icon_url and (not it.icon_name or "/" not in it.icon_name):
                icon_urls.append(it.icon_url)
                self._icon_targets.setdefault(it.icon_url, []).append(tile)
        self.inst_layout.addWidget(grid_w)
        self.inst_layout.addStretch()
        if icon_urls:
            self._start_icon_fetch(icon_urls)

    def _adopt_appimage_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Local AppImage to Adopt & Auto-Track",
            os.path.expanduser("~"),
            "AppImage Files (*.AppImage *.appimage);;All Files (*)",
        )
        if not path:
            return
        self._set_status(f"Auto-discovering upstream repository for {Path(path).name}…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self._append_log(f"\n=== Adopting & Auto-Discovering {Path(path).name} ===")
        w = AppImageAdoptWorker(path, "")
        w.log_line.connect(self._append_log)
        w.finished_adopt.connect(self._on_adopt_done)
        self._track_worker(w)
        w.start()

    def _on_adopt_done(self, success: bool, msg: str, path: str):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        self._append_log(f"[{'+' if success else '!'}] {msg}")
        self._set_status(msg)
        if success and "(local only" in msg:
            ans = QMessageBox.question(
                self,
                __app_name__,
                f"{msg}\n\nNo upstream repository could be matched automatically.\n"
                "Would you like to enter a manual GitHub repo or download URL now? (Advanced)",
            )
            if ans == QMessageBox.StandardButton.Yes:
                src, ok = QInputDialog.getText(
                    self,
                    "Set Update Source (Advanced)",
                    "Enter GitHub repo (owner/repo or https://github.com/owner/repo) or direct .AppImage URL:",
                )
                if ok and src.strip():
                    ok2, msg2 = adopt_local_appimage(path, src.strip(), log_cb=self._append_log, auto_discover=False)
                    self._append_log(f"[{'+' if ok2 else '!'}] {msg2}")
                    self._set_status(msg2)
                    QMessageBox.information(self, __app_name__, msg2)
        else:
            QMessageBox.information(self, __app_name__, msg)
        self._load_installed()

    def _open_appimage_cleanup(self):
        self._set_status("Scanning folders for older / duplicate AppImage versions…")
        groups = find_duplicate_appimages()
        if not groups:
            QMessageBox.information(
                self,
                "AppImage Cleanup",
                "No duplicate or older AppImage versions were found — your AppImages are already clean!",
            )
            self._set_status("AppImage Cleanup: no duplicates found.")
            return
        dlg = AppImageCleanupDialog(groups, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self._set_status("AppImage Cleanup cancelled.")
            return
        res = cleanup_duplicate_appimages(
            dlg.selected_paths,
            consolidate_kept=dlg.consolidate_kept,
            permanent_delete=dlg.permanent_delete,
            log_cb=self._append_log,
        )
        freed = format_bytes(res["bytes_freed"])
        verb = "permanently deleted" if dlg.permanent_delete else "moved to Trash"
        msg = (
            f"Cleanup complete: {res['removed']} duplicate AppImage(s) {verb} ({freed} reclaimed)"
            + (f", {res['consolidated']} consolidated into ~/Applications." if res["consolidated"] else ".")
        )
        if res["errors"]:
            msg += "\n\nNotes:\n" + "\n".join(res["errors"][:5])
        self._append_log(f"[+] {msg}")
        self._set_status(msg)
        QMessageBox.information(self, "AppImage Cleanup Complete", msg)
        self._load_installed()

    def _background_appimage_discover(self):
        w = AppImageDiscoverWorker(force_retry_local=False, silent=True)
        w.log_line.connect(self._append_log)
        w.finished_discover.connect(self._on_discover_done)
        self._track_worker(w)
        w.start()

    def _scan_appimages(self):
        self._set_status("Scanning system folders & auto-matching AppImage repositories…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.console.show()
        self.btn_toggle_log.setText("Hide Console")
        self._append_log("\n=== Auto-Discovering System AppImages & Upstream Repos ===")
        w = AppImageDiscoverWorker(force_retry_local=True, silent=False)
        w.log_line.connect(self._append_log)
        w.finished_discover.connect(self._on_discover_done)
        self._track_worker(w)
        w.start()

    def _on_discover_done(self, res: dict):
        silent = bool(res.get("silent", False))
        adopted = int(res.get("adopted", 0))
        upgraded = int(res.get("upgraded", 0))
        unresolved = int(res.get("unresolved", 0))
        if not silent:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.hide()
            for ln in res.get("lines") or []:
                self._append_log(ln)
            summary = (
                f"AppImage Auto-Discovery complete: {adopted} newly adopted, "
                f"{upgraded} existing AppImage(s) auto-linked to upstream repos"
                + (f", {unresolved} local-only (manual override available in Details)." if unresolved else ".")
            )
            self._set_status(summary)
            self._append_log(f"[+] {summary}")
            self._load_installed()
            if self.stack.currentIndex() == 3:
                self._check_updates()
        elif adopted > 0 or upgraded > 0:
            self._set_status(
                f"Auto-discovered {adopted} AppImage(s) & linked {upgraded} repo(s) in the background."
            )
            if self.stack.currentIndex() == 4:
                self._load_installed()

    def _content_width(self) -> int:
        sb_w = self.sidebar.width() if (hasattr(self, "sidebar") and not self.sidebar.isHidden()) else 0
        return max(320, self.width() - sb_w)

    def _toggle_sidebar(self):
        self._sidebar_collapsed = not self._sidebar_collapsed
        self.sidebar.setVisible(not self._sidebar_collapsed)
        if hasattr(self, "btn_toggle_sidebar"):
            self.btn_toggle_sidebar.setText("☰ Show" if self._sidebar_collapsed else "☰")
        self._apply_responsive_scale(force_rerender=True)

    def _grid_columns(self) -> int:
        cw = self._content_width()
        if cw < 680:
            return 1
        if cw >= 1200:
            return 3
        return 2

    def _apply_responsive_scale(self, force_rerender: bool = False):
        pref = str(self.cfg.get("ui_scale", "auto"))
        new_scale = compute_ui_scale(self._screen_w, self._screen_h, window_w=self.width(), window_h=self.height(), pref=pref)
        new_cols = self._grid_columns()
        scale_changed = abs(new_scale - self._ui_scale) >= 0.02
        cols_changed = new_cols != self._last_grid_cols
        if not force_rerender and not scale_changed and not cols_changed:
            return
        self._ui_scale = new_scale
        self._last_grid_cols = new_cols

        # Resize sidebar, brand header, search inputs, and page margins smoothly
        self.sidebar.setFixedWidth(_px(214, new_scale, lo=154))
        self._sidebar_layout.setSpacing(_px(6, new_scale, lo=3))
        self._sidebar_layout.setContentsMargins(_px(10, new_scale, lo=7), _px(12, new_scale, lo=7), _px(10, new_scale, lo=7), _px(10, new_scale, lo=7))
        b_ico_sz = _px(30, new_scale, lo=22)
        self._brand_ico.setPixmap(find_app_icon().pixmap(b_ico_sz, b_ico_sz))
        self._brand_title.setStyleSheet(f"font-size: {_sp(12.2, new_scale)}; font-weight: 800; color: #f5f3ff;")
        self._brand_sub.setStyleSheet(f"font-size: {_sp(7.8, new_scale)}; color: #a855f7; font-weight: 600;")

        mx = _px(22, new_scale, lo=11)
        my = _px(16, new_scale, lo=9)
        sp = _px(12, new_scale, lo=7)
        for play in getattr(self, "_page_layouts", []):
            play.setContentsMargins(mx, my, mx, my)
            play.setSpacing(sp)
        if hasattr(self, "inst_search"):
            self.inst_search.setFixedWidth(_px(200, new_scale, lo=120))

        app = QApplication.instance()
        if app is not None:
            mode = str(self.cfg.get("theme_mode", "imagineos_purple"))
            qss, _ = build_theme_stylesheet(mode, app=app, scale=new_scale)
            app.setStyleSheet(qss)

        # Re-flow active page so tiles, icons, screenshots, and grid columns adapt cleanly
        idx = self.stack.currentIndex()
        if idx == 0:
            active_sec = next(
                (k for k, btn in self.nav_buttons.items() if btn.isChecked() and k in self._section_cache),
                None,
            )
            if active_sec:
                self._render_storefront(active_sec, self._section_cache[active_sec])
        elif idx == 1 and self._search_results:
            self._on_search_done(self._search_results, "")
        elif idx == 2 and self._current_detail_item is not None:
            self._render_detail_view(self._current_detail_item)
        elif idx == 4 and any(self._installed_cache):
            self._render_installed_list()

    def _on_responsive_relayout(self):
        self._apply_responsive_scale(force_rerender=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize_timer"):
            self._resize_timer.start()

    def keyPressEvent(self, event):
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            k = event.key()
            steps = ["0.75", "0.80", "0.90", "1.00", "1.15"]
            if k == Qt.Key.Key_B:
                self._toggle_sidebar()
                return
            if k == Qt.Key.Key_0:
                self._set_ui_scale_pref("auto")
                return
            if k in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
                cur = min(steps, key=lambda s: abs(float(s) - self._ui_scale))
                nxt = steps[max(0, steps.index(cur) - 1)]
                self._set_ui_scale_pref(nxt)
                return
            if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                cur = min(steps, key=lambda s: abs(float(s) - self._ui_scale))
                nxt = steps[min(len(steps) - 1, steps.index(cur) + 1)]
                self._set_ui_scale_pref(nxt)
                return
        super().keyPressEvent(event)

    def _set_ui_scale_pref(self, pref_key: str):
        self.cfg["ui_scale"] = pref_key
        save_config(self.cfg)
        if hasattr(self, "scale_combo") and pref_key in self._scale_keys:
            self.scale_combo.blockSignals(True)
            self.scale_combo.setCurrentIndex(self._scale_keys.index(pref_key))
            self.scale_combo.blockSignals(False)
        self._apply_responsive_scale(force_rerender=True)
        self._set_status(f"Interface scale set to {UI_SCALE_LABELS.get(pref_key, pref_key)} ({int(round(self._ui_scale * 100))}%).")

    def _on_scale_changed(self, idx: int):
        if 0 <= idx < len(self._scale_keys):
            self._set_ui_scale_pref(self._scale_keys[idx])

    def _on_theme_changed(self, idx: int):
        if 0 <= idx < len(self._theme_keys):
            mode = self._theme_keys[idx]
            self.cfg["theme_mode"] = mode
            self.cfg["theme_prompt_shown"] = True
            save_config(self.cfg)
            app = QApplication.instance()
            if app is not None:
                qss, _ = build_theme_stylesheet(mode, app=app, scale=self._ui_scale)
                app.setStyleSheet(qss)
            self._set_status(f"Applied theme: {THEME_LABELS.get(mode, mode)}")

    # ------------------------------------------------------------------
    # Sources Tab & Helpers
    # ------------------------------------------------------------------
    def _load_sources_table(self):
        self.sources_table.setRowCount(0)
        # Tuple: (format_lbl, display_name, status, url, rm_info)
        rows: list[tuple[str, str, str, str, tuple[str, str, str] | None]] = [
            ("AppImage", "AppImageHub Curated Catalog", "Cached (24h)", "https://appimage.github.io/feed.json", None),
            ("AppImage", "AM / Portable-Linux-Apps", "Cached (24h)", "https://portable-linux-apps.github.io/", None),
            ("AppImage", "Upstream Web CDN Updater", "Zero-API-Limit", "https://github.com/*/releases/latest", None),
        ]
        dis_key, _ = self._community_cfg_keys()
        st_disc = "Disclaimer dismissed" if self.cfg.get(dis_key) else "Disclaimer active"
        comm_rows = {
            "arch": ("AUR", f"Arch User Repository ({self.distro['aur_helper']})", st_disc, "https://aur.archlinux.org", None),
            "debian": ("Pacstall", "Pacstall Community Packages (Debian/Ubuntu)", st_disc, "https://pacstall.dev", None),
            "fedora": ("COPR", "Fedora COPR Community Repositories", st_disc, "https://copr.fedorainfracloud.org", None),
            "gentoo": ("GURU", "Gentoo GURU Community Overlay", st_disc, "https://wiki.gentoo.org/wiki/Project:GURU", None),
            "slackware": ("SBo", "SlackBuilds.org Community Scripts", st_disc, "https://slackbuilds.org", None),
            "opensuse": ("OPI", "openSUSE Build Service (Community)", st_disc, "https://build.opensuse.org", None),
        }
        rows.append(comm_rows.get(self.distro["family"], comm_rows["opensuse"]))

        for r in list_flatpak_remotes():
            rt = r["title"] if r.get("title") and r["title"] != "-" else r["name"]
            rows.append(("Flatpak", f"{rt} ({r['scope']})", "Enabled", r["url"], ("flatpak", r["name"], r["scope"])))
        native_lbl = self.distro["native_label"]
        for r in list_native_repos():
            st = f"{'Enabled' if r['enabled'] else 'Disabled'} · {r['priority']}"
            alias = r.get("alias") or r.get("name") or ""
            rows.append((native_lbl, r["name"] or alias, st, r["url"], ("native", alias, "system")))

        for idx, (t, name, st, url, rm_info) in enumerate(rows):
            self.sources_table.insertRow(idx)
            self.sources_table.setItem(idx, 0, QTableWidgetItem(t))
            self.sources_table.setItem(idx, 1, QTableWidgetItem(name))
            self.sources_table.setItem(idx, 2, QTableWidgetItem(st))
            self.sources_table.setItem(idx, 3, QTableWidgetItem(url))
            if rm_info is not None:
                rtype, rname, rscope = rm_info
                btn_rm = QPushButton("Remove")
                btn_rm.setProperty("danger", "true")
                btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_rm.setStyleSheet("padding: 2px 10px; font-size: 8.2pt; border-radius: 8px;")
                btn_rm.clicked.connect(
                    lambda _c=False, rt=rtype, rn=rname, rs=rscope, disp=name: self._confirm_remove_repo(rt, rn, rs, disp)
                )
                self.sources_table.setCellWidget(idx, 4, btn_rm)
            else:
                built_in = QTableWidgetItem("Built-in")
                built_in.setFlags(built_in.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.sources_table.setItem(idx, 4, built_in)
        self._refresh_auth_indicator()

    def _open_add_repo_dialog(self):
        if self._active_worker is not None and self._active_worker.isRunning():
            QMessageBox.information(self, __app_name__, "Another operation is already running.")
            return
        dlg = AddRepoDialog(self.distro, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._run_repo_action("add", dlg.repo_type, dlg.repo_name, dlg.repo_url, dlg.repo_scope, dlg.repo_gpg)

    def _confirm_remove_repo(self, repo_type: str, repo_name: str, scope: str, display_name: str):
        if self._active_worker is not None and self._active_worker.isRunning():
            QMessageBox.information(self, __app_name__, "Another operation is already running.")
            return
        extra_warn = ""
        if repo_type == "native" and repo_name.lower() in CORE_PROTECTED_REPOS:
            extra_warn = (
                "\n\nWARNING: This looks like a core operating system repository! "
                "Removing it may prevent future system updates unless you know what you are doing."
            )
        ans = QMessageBox.question(
            self,
            "Remove Repository",
            f"Remove {repo_type} repository '{display_name}'?{extra_warn}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._run_repo_action("remove", repo_type, repo_name, "", scope, "")

    def _run_repo_action(self, op: str, repo_type: str, name: str, url: str, scope: str, gpg_key: str):
        self.console.show()
        self.btn_toggle_log.setText("Hide Console")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(10)
        self.progress_bar.show()
        self.btn_cancel.show()
        verb = "Adding" if op == "add" else "Removing"
        self._set_status(f"{verb} {repo_type} repository '{name}'…")
        self._append_log(f"\n=== {verb} Repository: {name} ({repo_type}) ===")
        w = RepoActionWorker(op, repo_type, name, url, scope, gpg_key)
        w.log_line.connect(self._append_log)
        w.progress.connect(self.progress_bar.setValue)
        w.finished_repo.connect(self._on_repo_action_done)
        self._active_worker = w
        self._track_worker(w)
        w.start()

    def _on_repo_action_done(self, ok: bool, msg: str, needs_reboot: bool):
        self._active_worker = None
        self.btn_cancel.hide()
        self.progress_bar.setValue(100 if ok else 0)
        self._set_status(msg)
        self._append_log(f"[{'+' if ok else '!'}] {msg}")
        self._refresh_auth_indicator()
        if needs_reboot:
            QMessageBox.information(self, "Reboot Recommended", f"{msg}\n\nReboot to activate the new atomic snapshot.")
        elif not ok:
            QMessageBox.warning(self, __app_name__, msg)
        self._load_sources_table()

    def _refresh_auth_indicator(self):
        try:
            self.btn_auth_lock.setVisible(AUTH_SESSION.is_unlocked())
        except Exception:
            pass

    def _lock_auth_session(self):
        AUTH_SESSION.lock()
        self._refresh_auth_indicator()
        self._set_status("Administrator session locked — password will be requested on next privileged action.")
        self._append_log("[*] Administrator session locked by user.")

    def closeEvent(self, event):
        AUTH_SESSION.lock()
        super().closeEvent(event)

    def _refresh_appimage_catalogs(self):
        self._set_status("Refreshing AppImageHub & AM AppImage catalogs…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        w = CatalogRefreshWorker()
        w.finished_refresh.connect(self._on_catalogs_refreshed)
        self._track_worker(w)
        w.start()

    def _on_catalogs_refreshed(self, hub_n: int, am_n: int):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        msg = f"Refreshed AppImage catalogs: {hub_n} AppImageHub entries & {am_n} AM entries cached."
        self._set_status(msg)
        self._append_log(f"[+] {msg}")

    def _launch_system_updater(self):
        """Open Chameleon's integrated Unified System Updater directly (default on ImagineOS & all distros)."""
        self._open_nav("updates")
        if hasattr(self, "sys_upd_lock_lbl"):
            self.sys_upd_lock_lbl.setText(
                f"{self._detect_pkg_manager_lock()}  ·  Tip: prefer the terminal? Launch Chameleon-TUI anytime."
            )
        self._check_updates()

    def _enable_default_updater_bundle(self):
        _, m1 = set_chameleon_as_default_package_manager(enable=True)
        _, m2 = set_replace_native_updater(enable=True)
        launch_tray_daemon()
        self.cfg = load_config()
        if hasattr(self, "chk_default_pkgmgr"):
            self.chk_default_pkgmgr.blockSignals(True)
            self.chk_default_pkgmgr.setChecked(True)
            self.chk_default_pkgmgr.blockSignals(False)
        if hasattr(self, "chk_tray_autostart"):
            self.chk_tray_autostart.blockSignals(True)
            self.chk_tray_autostart.setChecked(True)
            self.chk_tray_autostart.blockSignals(False)
        if hasattr(self, "chk_replace_native_upd"):
            self.chk_replace_native_upd.blockSignals(True)
            self.chk_replace_native_upd.setChecked(True)
            self.chk_replace_native_upd.blockSignals(False)
        if hasattr(self, "btn_make_default_upd"):
            self.btn_make_default_upd.hide()
        msg = f"{m1} {m2}"
        self._set_status(msg)
        self._append_log(f"[+] {msg}")
        QMessageBox.information(self, __app_name__, f"Chameleon is now your default System Updater & Package Manager!\n\n{m1}\n{m2}")

    @staticmethod
    def _find_terminal_tui_cmd() -> list[str]:
        tui_bin = shutil.which("chameleon-tui")
        if not tui_bin:
            local_tui = Path(__file__).resolve().parent.parent / "bin" / "chameleon-tui"
            tui_bin = str(local_tui) if local_tui.is_file() else "chameleon-tui"
        env_term = os.environ.get("TERMINAL", "").strip()
        candidates: list[tuple[str, list[str]]] = []
        if env_term:
            candidates.append((env_term, [env_term, "-e", tui_bin]))
        candidates.extend([
            ("xdg-terminal-exec", ["xdg-terminal-exec", tui_bin]),
            ("konsole", ["konsole", "-e", tui_bin]),
            ("gnome-terminal", ["gnome-terminal", "--", tui_bin]),
            ("ghostty", ["ghostty", "-e", tui_bin]),
            ("kitty", ["kitty", tui_bin]),
            ("alacritty", ["alacritty", "-e", tui_bin]),
            ("xfce4-terminal", ["xfce4-terminal", "-e", tui_bin]),
            ("foot", ["foot", tui_bin]),
            ("tilix", ["tilix", "-e", tui_bin]),
            ("mate-terminal", ["mate-terminal", "-e", tui_bin]),
            ("xterm", ["xterm", "-e", tui_bin]),
        ])
        for binary, cmd in candidates:
            if shutil.which(binary):
                return cmd
        return []

    def _open_tui_in_terminal(self):
        cmd = self._find_terminal_tui_cmd()
        if not cmd:
            QMessageBox.information(
                self,
                "Chameleon-TUI",
                "Could not detect a default terminal emulator automatically.\n\nOpen your terminal and run:\n  chameleon-tui",
            )
            return
        try:
            subprocess.Popen(cmd, start_new_session=True)
            self._set_status(f"Opened Chameleon-TUI in {cmd[0]}.")
        except Exception as exc:
            QMessageBox.warning(self, "Chameleon-TUI", f"Could not launch terminal ({exc}). Run 'chameleon-tui' in your terminal.")

    def _toggle_console(self):
        vis = not self.console.isVisible()
        self.console.setVisible(vis)
        self.btn_toggle_log.setText("Hide Console" if vis else "Show Console")

    def _cancel_active_worker(self):
        if self._active_worker is not None and hasattr(self._active_worker, "cancel"):
            self._active_worker.cancel()
            self._append_log("[!] Cancellation requested by user.")

    def _set_status(self, msg: str):
        self.status_lbl.setText(msg)

    def _append_log(self, line: str):
        self.console.appendPlainText(line)
        append_log_file(line)

    def _track_worker(self, w: QThread):
        self._workers.append(w)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)

    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            child = lay.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif child.layout() is not None:
                ChameleonMainWindow._clear_layout(child.layout())


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(f"Chameleon Installer v{__version__} — Cross-Distro Unified App Store & System Updater")
        print(
            "Usage: chameleon-installer [--updates] [--security] [--installed] [--sources] [--search <query>] "
            "[--set-default-pkgmgr [--restore]] [--tray] [--setup-nix [--native|--official|--single]] "
            "[--setup-snap [--desktop|--custom-url <url>|--sideload]] [--hide-snaps|--show-snaps] "
            "[--label-shortcuts [--apply|--restore]] [--check-self-update] [--self-update [--force]]"
        )
        return 0
    if "--set-default-pkgmgr" in args:
        enable = "--restore" not in args
        ok, msg = set_chameleon_as_default_package_manager(enable=enable)
        print(f"[{'+' if ok else '!'}] {msg}")
        if "--replace-updater" in args:
            _, umsg = set_replace_native_updater(enable=enable)
            print(f"[+] {umsg}")
        return 0 if ok else 1
    if "--restore-default-pkgmgr" in args:
        _, msg = set_chameleon_as_default_package_manager(enable=False)
        _, umsg = set_replace_native_updater(enable=False)
        print(f"[+] {msg}\n[+] {umsg}")
        return 0
    if "--hide-snaps" in args or "--show-snaps" in args:
        cfg_s = load_config()
        cfg_s["hide_snaps"] = "--hide-snaps" in args
        save_config(cfg_s)
        print("[+] Snap / snapd completely hidden." if cfg_s["hide_snaps"] else "[+] Snap / snapd visibility enabled.")
        return 0
    if "--setup-snap" in args:
        custom_u = ""
        if "--custom-url" in args:
            ci = args.index("--custom-url")
            if ci + 1 < len(args):
                custom_u = args[ci + 1]
        method = (
            "custom_store" if custom_u
            else ("sideload_squashfs" if "--sideload" in args else ("snapd_desktop_glib" if "--desktop" in args else "snapd_native"))
        )
        ref = f"{method}|{custom_u}" if custom_u else method
        ok, msg, _ = apply_selected_updates("snap_setup", target_ref=ref, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--tray" in args:
        from .tray import main as tray_main
        return tray_main()
    if "--setup-nix" in args:
        method = (
            "native_pkg" if "--native" in args
            else ("official_single" if "--single" in args else ("official_daemon" if ("--official" in args or "--daemon" in args) else "determinate"))
        )
        ok, msg, _ = apply_selected_updates("nix_setup", target_ref=method, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--dedupe-shortcuts" in args:
        groups = scan_duplicate_shortcuts()
        dupe_paths = {d.path for g in groups for d in g.duplicates}
        broken = [] if "--no-broken" in args else scan_broken_shortcuts(exclude_paths=dupe_paths)
        if not groups and not broken:
            print("[+] No duplicate or broken shortcuts found in App Menu or Desktop!")
            return 0
        total_dupes = sum(len(g.duplicates) for g in groups)
        print(f"[*] Found {total_dupes} duplicate shortcut(s) across {len(groups)} app(s) + {len(broken)} broken shortcut(s):")
        for g in groups:
            print(f"  [{g.kind.upper():8s}] {g.base_name} ({g.location})")
            print(f"     KEEP   : {g.keep.path.name} -> {g.labeled_keep_name}")
            for d in g.duplicates:
                print(f"     REMOVE : {d.path.name} ({'OK' if d.target_exists else 'missing target'})")
        for b in broken:
            print(f"  [BROKEN  ] {b.name} ({b.location}) -> REMOVE: {b.path.name} ({b.reason})")
        if "--apply" in args:
            res = cleanup_duplicate_shortcuts(
                groups,
                broken_shortcuts=broken,
                label_kept=("--no-label" not in args),
                also_label_all_unlabeled=("--label-all" in args),
                permanent_delete=("--permanent" in args),
                log_cb=print,
            )
            print(f"[+] Removed {res['removed']} duplicate + {res['broken_removed']} broken shortcut(s), labeled {res['labeled']} shortcut(s) ({res['errors']} error(s)).")
        else:
            print("\nDry-run preview only. Re-run with '--dedupe-shortcuts --apply --label-all' to clean duplicates & broken shortcuts (moves to Trash by default).")
        return 0
    if "--label-shortcuts" in args:
        if "--restore" in args:
            res = restore_shortcut_labels(log_cb=print)
            print(f"[+] Restored {res['restored']} shortcut(s) back to original names.")
            return 0
        prune_orphaned_flatpak_overrides()
        cands = scan_shortcuts_for_labeling()
        if not cands:
            print("[+] All detected Flatpak & AppImage shortcuts are already labeled (FPAK / AIMG).")
            return 0
        print(f"[*] Found {len(cands)} unlabeled Flatpak/AppImage shortcut(s):")
        for c in cands:
            print(f"  [{c.kind.upper():8s}] {c.current_name} -> {c.new_name}  ({c.location}: {c.target_path.name})")
        if "--apply" in args:
            res = apply_shortcut_labels(cands, log_cb=print)
            print(f"[+] Labeled {res['updated']} shortcut(s) ({res['errors']} error(s)).")
        else:
            print("\nDry-run preview only. Re-run with '--label-shortcuts --apply' to relabel with your permission (or '--restore' to undo).")
        return 0
    if "--check-self-update" in args:
        info = check_chameleon_self_update(force=True)
        if info.error:
            print(f"[!] {info.error}", file=sys.stderr)
            return 1
        print(f"Installed Version : v{info.current_version}")
        print(f"Latest Release    : v{info.latest_version} ({info.latest_tag})")
        print(f"Distro Target     : {info.distro_family} -> {info.asset_name or info.asset_kind_label}")
        print(f"Release Page      : {info.release_url}")
        if info.update_available:
            print("[*] Update available! Run: chameleon-installer --self-update")
            return 0
        print("[+] Chameleon Installer & TUI is up to date.")
        return 0
    if "--self-update" in args:
        use_sys = "--system" in args or os.geteuid() == 0
        ok, msg, _ = perform_chameleon_self_update(
            force_reinstall=("--force" in args),
            unattended=(not use_sys),
            prefer_system_pkg=("--system" in args),
            log_cb=print,
        )
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1

    # Clean up any user-space overlay once the system package catches up after a reboot,
    # and import any one-time encrypted auth handoff from an automatic self-update restart.
    prune_superseded_user_overlay()
    suppress_sponsorblock_in_existing_pwas()
    AUTH_SESSION.import_restart_handoff()

    # Enforce single GUI instance per user session (focuses existing window & forwards CLI args)
    instance_guard: SingleInstanceGuard | None = None
    if os.environ.get("CHAMELEON_ALLOW_MULTIPLE") != "1":
        instance_guard = SingleInstanceGuard("chameleon-installer")
        if not instance_guard.acquire(forward_args=args):
            print("[*] Chameleon Installer is already running — focusing existing window.")
            return 0

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setDesktopFileName("chameleon-installer")

    cfg = load_config()
    distro = get_distro_info()
    # Keep ImagineOS Purple as default on ImagineOS; offer System Theme vs Purple on first run on other distros!
    if not cfg.get("theme_prompt_shown", False):
        if distro.get("is_imagineos"):
            cfg["theme_mode"] = "imagineos_purple"
            cfg["theme_prompt_shown"] = True
            save_config(cfg)
        elif os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            qss_init, _ = build_theme_stylesheet("system", app=app)
            app.setStyleSheet(qss_init)
            dlg = ThemeWelcomeDialog(distro["pretty_name"])
            if dlg.exec() == QDialog.DialogCode.Accepted:
                cfg["theme_mode"] = dlg.selected_theme
            cfg["theme_prompt_shown"] = True
            save_config(cfg)

    scr = app.primaryScreen()
    sw, sh = (scr.availableGeometry().width(), scr.availableGeometry().height()) if scr is not None else (1920, 1080)
    init_scale = compute_ui_scale(sw, sh, pref=str(cfg.get("ui_scale", "auto")))
    qss, _ = build_theme_stylesheet(str(cfg.get("theme_mode", "imagineos_purple")), app=app, scale=init_scale)
    app.setStyleSheet(qss)

    initial_tab = 0
    if "--updates" in args:
        initial_tab = 1
    elif "--installed" in args:
        initial_tab = 2
    elif "--sources" in args:
        initial_tab = 3
    elif "--security" in args:
        initial_tab = 4

    win = ChameleonMainWindow(initial_tab=initial_tab)
    if instance_guard is not None:
        win._instance_guard = instance_guard
        instance_guard.start_qt_listener(win.handle_external_activation, parent=win)
        app.aboutToQuit.connect(instance_guard.release)
    if "--auto-update" in args:
        QTimer.singleShot(800, win._prompt_update_all)
    if "--backup" in args:
        QTimer.singleShot(400, lambda: win._open_backup_migration(initial_tab=0))
    elif "--import" in args:
        idx = args.index("--import")
        bp = args[idx + 1] if idx + 1 < len(args) else ""
        QTimer.singleShot(400, lambda p=bp: win._open_backup_migration(initial_tab=1, import_path=p))
    if "--search" in args:
        idx = args.index("--search")
        if idx + 1 < len(args):
            win.search_input.setText(args[idx + 1])
            win._run_search()
    else:
        # Handle store URI schemes (appstream://..., snap://...) or package filenames when launched as Default Package Manager
        for pos in args:
            if pos.startswith("-"):
                continue
            if pos.startswith(("appstream://", "snap://")):
                q = pos.split("://", 1)[1].strip("/").split("/")[-1]
                if q:
                    win.search_input.setText(q)
                    win._run_search()
                break
            if pos.lower().endswith(".appimage") and Path(pos).is_file():
                QTimer.singleShot(600, lambda p=pos: win._append_log(f"[*] Opened AppImage via Default Package Manager: {p}"))
                break
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
