"""Chameleon Taskbar Update & Security Notifier (`chameleon-tray`).

A lightweight PyQt6 QSystemTrayIcon daemon that can replace native system updaters
(KDE Discover Notifier, Pamac Tray, Ubuntu update-notifier, GNOME Software, etc.):
  - Periodically checks System, Flatpak, AppImage, Nix & Snap updates + Chameleon self-updates
  - Dynamically badges the tray icon with update count (purple/amber) or security alert (crimson)
  - Forces automatic Chameleon Installer self-updates silently when a newer release drops
  - Left-click opens Chameleon directly to Updates (or Discover when up-to-date)
  - Right-click menu gives 1-click Open Updates, Update All, Security Advisories, Check Now,
    Autostart toggle, Replace Native Updater toggle, and Quit.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import __app_name__, __version__
from .backends import check_all_updates
from .default_manager import (
    get_default_manager_status,
    set_replace_native_updater,
    set_tray_autostart,
)
from .models import CACHE_DIR, load_config
from .self_update import check_chameleon_self_update


def _find_chameleon_gui_bin() -> str:
    found = shutil.which("chameleon-installer")
    if found:
        return found
    local_bin = Path(__file__).resolve().parent.parent / "bin" / "chameleon-installer"
    if local_bin.is_file():
        return str(local_bin)
    return "chameleon-installer"


def _find_base_icon() -> QIcon:
    here = Path(__file__).resolve().parent.parent
    for cand in (
        here / "assets" / "chameleon-installer.svg",
        Path("/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"),
        Path("/usr/share/pixmaps/chameleon-installer.svg"),
    ):
        if cand.is_file():
            ic = QIcon(str(cand))
            if not ic.isNull():
                return ic
    ic = QIcon.fromTheme("chameleon-installer")
    if not ic.isNull():
        return ic
    return QIcon.fromTheme("system-software-update")


def build_badged_tray_icon(base_icon: QIcon, count: int = 0, security_urgent: bool = False) -> QIcon:
    """Render a crisp 64x64 tray icon with a live update/security count badge."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    base_pm = base_icon.pixmap(size, size)
    if not base_pm.isNull():
        p.drawPixmap(0, 0, size, size, base_pm)
    else:
        p.setBrush(QColor("#7c3aed"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(4, 4, size - 8, size - 8)
    if count > 0:
        badge_bg = QColor("#dc2626") if security_urgent else QColor("#a855f7")
        p.setBrush(badge_bg)
        p.setPen(QColor("#11101d"))
        p.drawEllipse(28, 2, 34, 34)
        p.setPen(QColor("#ffffff"))
        f = QFont("Sans", 15 if count < 10 else 12, QFont.Weight.Bold)
        p.setFont(f)
        txt = "99+" if count > 99 else str(count)
        p.drawText(QRect(28, 2, 34, 34), Qt.AlignmentFlag.AlignCenter, txt)
    p.end()
    return QIcon(pm)


class TrayUpdateCheckWorker(QThread):
    finished_check = pyqtSignal(int, list, object)  # (count, updates, self_update_info)

    def run(self):
        try:
            updates = check_all_updates()
        except Exception:
            updates = []
        self_info = None
        try:
            info = check_chameleon_self_update()
            if info and info.update_available:
                self_info = info
        except Exception:
            pass
        self.finished_check.emit(len(updates), updates, self_info)


class ChameleonTrayController:
    def __init__(self, app: QApplication):
        self.app = app
        self.cfg = load_config()
        self.base_icon = _find_base_icon()
        self.last_count = 0
        self.last_notified_count = -1
        self._worker: TrayUpdateCheckWorker | None = None

        self.tray = QSystemTrayIcon(build_badged_tray_icon(self.base_icon, 0), parent=app)
        self.tray.setToolTip(f"{__app_name__} v{__version__} — Checking for updates…")
        self.tray.activated.connect(self._on_activated)

        self.menu = QMenu()
        self.act_status = QAction(f"{__app_name__} — Checking updates…", self.menu)
        self.act_status.setEnabled(False)
        self.menu.addAction(self.act_status)
        self.menu.addSeparator()

        act_upd = QAction("Open Integrated System Updater", self.menu)
        act_upd.triggered.connect(lambda: self._launch_gui("--updates"))
        self.menu.addAction(act_upd)

        act_upd_now = QAction("Update System & Apps Now…", self.menu)
        act_upd_now.triggered.connect(lambda: self._launch_gui("--updates", "--auto-update"))
        self.menu.addAction(act_upd_now)

        act_sec = QAction("Security Advisories", self.menu)
        act_sec.triggered.connect(lambda: self._launch_gui("--security"))
        self.menu.addAction(act_sec)

        act_store = QAction("Open Chameleon App Store", self.menu)
        act_store.triggered.connect(lambda: self._launch_gui())
        self.menu.addAction(act_store)

        act_check = QAction("Check for Updates Now", self.menu)
        act_check.triggered.connect(self.check_now)
        self.menu.addAction(act_check)
        self.menu.addSeparator()

        st = get_default_manager_status()
        self.act_autostart = QAction("Start Notifier at Login", self.menu)
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(bool(st["tray_autostart"]))
        self.act_autostart.toggled.connect(self._on_toggle_autostart)
        self.menu.addAction(self.act_autostart)

        self.act_replace = QAction("Replace Native System Updater", self.menu)
        self.act_replace.setCheckable(True)
        self.act_replace.setChecked(bool(st["native_updater_replaced"]))
        self.act_replace.toggled.connect(self._on_toggle_replace)
        self.menu.addAction(self.act_replace)
        self.menu.addSeparator()

        act_quit = QAction("Quit Tray Notifier", self.menu)
        act_quit.triggered.connect(self.app.quit)
        self.menu.addAction(act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.show()

        interval_min = max(10, int(self.cfg.get("tray_check_interval_min", 60) or 60))
        self.timer = QTimer()
        self.timer.setInterval(interval_min * 60 * 1000)
        self.timer.timeout.connect(self.check_now)
        self.timer.start()

        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(2500, self.check_now)

    def _launch_gui(self, *args: str):
        gui_bin = _find_chameleon_gui_bin()
        try:
            subprocess.Popen(
                [gui_bin, *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.last_count > 0:
                self._launch_gui("--updates")
            else:
                self._launch_gui()

    def _on_toggle_autostart(self, checked: bool):
        _, msg = set_tray_autostart(checked)
        self.tray.showMessage(__app_name__, msg, QSystemTrayIcon.MessageIcon.Information, 3500)

    def _on_toggle_replace(self, checked: bool):
        _, msg = set_replace_native_updater(checked)
        self.tray.showMessage(__app_name__, msg, QSystemTrayIcon.MessageIcon.Information, 4500)

    def check_now(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.act_status.setText("Checking for updates…")
        w = TrayUpdateCheckWorker()
        w.finished_check.connect(self._on_check_done)
        self._worker = w
        w.start()

    def _on_check_done(self, count: int, updates: list, self_info):
        self.last_count = count
        if self_info is not None and bool(load_config().get("auto_self_update_force", True)):
            self.tray.showMessage(
                __app_name__,
                f"Updating Chameleon Installer to v{self_info.latest_version} automatically…",
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )
            self._launch_gui("--self-update")

        has_sec = any(
            getattr(u, "extra", {}).get("security") or "cve" in str(getattr(u, "source_label", "")).lower()
            for u in updates
        )
        self.tray.setIcon(build_badged_tray_icon(self.base_icon, count, security_urgent=has_sec))
        if count == 0:
            self.act_status.setText("✓ System & apps are up to date")
            self.tray.setToolTip(f"{__app_name__} — All apps & system packages up to date")
        else:
            self.act_status.setText(f"⬆ {count} update(s) available")
            self.tray.setToolTip(f"{__app_name__} — {count} update(s) available (click to update)")
            if count != self.last_notified_count:
                self.last_notified_count = count
                sample = ", ".join(getattr(u, "name", "") for u in updates[:4] if getattr(u, "name", ""))
                more = f" (+{count - 4} more)" if count > 4 else ""
                self.tray.showMessage(
                    f"{__app_name__} — {count} Update(s) Available",
                    f"{sample}{more}\nClick the tray icon to review and install.",
                    QSystemTrayIcon.MessageIcon.Warning if has_sec else QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )


def _acquire_single_instance_lock() -> object | None:
    try:
        import fcntl
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        lf = (CACHE_DIR / "tray.lock").open("w", encoding="utf-8")
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        lf.write(str(os.getpid()))
        lf.flush()
        return lf
    except Exception:
        return None


def main() -> int:
    lock = _acquire_single_instance_lock()
    if lock is None and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(f"{__app_name__} Tray")
    _ctrl = ChameleonTrayController(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
