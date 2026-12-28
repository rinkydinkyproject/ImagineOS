"""Chameleon Taskbar Update & Security Notifier (`chameleon-tray`).

A lightweight PyQt6 QSystemTrayIcon daemon that can replace native system updaters
(KDE Discover Notifier, Pamac Tray, Ubuntu update-notifier, GNOME Software, etc.):
  - Enforces single-instance execution via `SingleInstanceGuard` (never spawns duplicate tray icons)
  - Periodically checks System, Flatpak, AppImage, Nix & Snap updates + Chameleon self-updates
  - Dynamically badges the tray icon with update count (purple) or security alert (crimson)
  - Sends clickable native desktop toast popups (`notify-send` with interactive actions +
    `QSystemTrayIcon.showMessage()` fallback) whenever updates or security advisories are found,
    on manual checks, and on a configurable periodic reminder schedule while updates remain pending
  - Forces automatic Chameleon Installer self-updates silently when a newer release drops
  - Left-click or clicking a toast opens/focuses the single-instance Chameleon GUI directly on Updates
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import __app_name__, __version__
from .backends import check_all_updates
from .default_manager import (
    get_default_manager_status,
    set_replace_native_updater,
    set_tray_autostart,
)
from .models import detect_immutable_environment, load_config, save_config
from .self_update import check_chameleon_self_update, perform_chameleon_self_update
from .single_instance import SingleInstanceGuard

_NOTIFY_SEND_SUPPORTS_ACTION: bool | None = None


def _find_chameleon_gui_bin() -> str:
    found = shutil.which("chameleon-installer")
    if found:
        return found
    local_bin = Path(__file__).resolve().parent.parent / "bin" / "chameleon-installer"
    if local_bin.is_file():
        return str(local_bin)
    return "chameleon-installer"


def _find_icon_path() -> str:
    here = Path(__file__).resolve().parent.parent
    for cand in (
        here / "assets" / "chameleon-installer.svg",
        Path("/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"),
        Path("/usr/share/pixmaps/chameleon-installer.svg"),
    ):
        if cand.is_file():
            return str(cand)
    return "chameleon-installer"


def _find_base_icon() -> QIcon:
    path = _find_icon_path()
    if os.path.isfile(path):
        ic = QIcon(path)
        if not ic.isNull():
            return ic
    ic = QIcon.fromTheme("chameleon-installer")
    if not ic.isNull():
        return ic
    return QIcon.fromTheme("system-software-update")


def _notify_send_supports_actions(ns_bin: str) -> bool:
    global _NOTIFY_SEND_SUPPORTS_ACTION
    if _NOTIFY_SEND_SUPPORTS_ACTION is not None:
        return _NOTIFY_SEND_SUPPORTS_ACTION
    try:
        res = subprocess.run([ns_bin, "--help"], capture_output=True, text=True, timeout=3)
        help_txt = (res.stdout or "") + (res.stderr or "")
        _NOTIFY_SEND_SUPPORTS_ACTION = ("--action" in help_txt) and ("--wait" in help_txt)
    except Exception:
        _NOTIFY_SEND_SUPPORTS_ACTION = False
    return _NOTIFY_SEND_SUPPORTS_ACTION


def build_desktop_toast_command(
    title: str,
    body: str,
    urgency: str = "normal",
    timeout_ms: int = 10000,
    icon: str | None = None,
    actions: list[tuple[str, str]] | None = None,
    notify_send_bin: str | None = None,
    supports_actions: bool | None = None,
) -> list[str] | None:
    """Build a `notify-send` desktop toast notification command (or None if unavailable)."""
    ns_bin = notify_send_bin if notify_send_bin is not None else shutil.which("notify-send")
    if not ns_bin:
        return None
    cmd = [
        ns_bin,
        "--app-name", __app_name__,
        "--icon", icon or _find_icon_path(),
        "--urgency", urgency if urgency in ("low", "normal", "critical") else "normal",
        "--expire-time", str(max(2000, int(timeout_ms))),
        "--category", "software-update-available",
        "--hint", "string:desktop-entry:chameleon-installer",
    ]
    can_act = _notify_send_supports_actions(ns_bin) if supports_actions is None else supports_actions
    if actions and can_act:
        cmd.append("--wait")
        for key, label in actions:
            cmd.extend(["--action", f"{key}={label}"])
    cmd.extend([title, body])
    return cmd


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
    finished_check = pyqtSignal(int, list, object, str, bool)  # (count, updates, self_update_info, auto_updated_ver, manual)

    def __init__(self, manual: bool = False):
        super().__init__()
        self.manual = manual

    def run(self):
        try:
            updates = check_all_updates()
        except Exception:
            updates = []
        self_info = None
        auto_updated_ver = ""
        try:
            info = check_chameleon_self_update(force=self.manual)
            if info and info.update_available:
                self_info = info
                if bool(load_config().get("auto_self_update_force", True)):
                    ok_su, _, _ = perform_chameleon_self_update(info=info, unattended=True)
                    if ok_su:
                        auto_updated_ver = info.latest_version
                        # Remove chameleon_self from pending updates badge since we just updated silently
                        updates = [u for u in updates if getattr(u, "source_type", "") != "chameleon_self"]
        except Exception:
            pass
        self.finished_check.emit(len(updates), updates, self_info, auto_updated_ver, self.manual)


class ChameleonTrayController(QObject):
    toast_action_triggered = pyqtSignal(str)

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        self.cfg = load_config()
        self.base_icon = _find_base_icon()
        self.last_count = 0
        self.last_notified_count = -1
        self.last_toast_ts = 0.0
        self._last_has_security = False
        self._worker: TrayUpdateCheckWorker | None = None

        self.toast_action_triggered.connect(self._on_toast_action)

        self.tray = QSystemTrayIcon(build_badged_tray_icon(self.base_icon, 0), parent=app)
        self.tray.setToolTip(f"{__app_name__} v{__version__} — Checking for updates…")
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self._on_toast_clicked)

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
        act_check.triggered.connect(lambda: self.check_now(manual=True))
        self.menu.addAction(act_check)
        self.menu.addSeparator()

        st = get_default_manager_status()
        self.act_toasts = QAction("Show Desktop Update Toast Popups", self.menu)
        self.act_toasts.setCheckable(True)
        self.act_toasts.setChecked(bool(self.cfg.get("tray_toast_notifications", True)))
        self.act_toasts.toggled.connect(self._on_toggle_toasts)
        self.menu.addAction(self.act_toasts)

        self.act_auto_self_upd = QAction("Auto-Update Chameleon Silently", self.menu)
        self.act_auto_self_upd.setCheckable(True)
        self.act_auto_self_upd.setChecked(bool(self.cfg.get("auto_self_update_force", True)))
        self.act_auto_self_upd.toggled.connect(self._on_toggle_auto_self_update)
        self.menu.addAction(self.act_auto_self_upd)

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
        self.timer = QTimer(self)
        self.timer.setInterval(interval_min * 60 * 1000)
        self.timer.timeout.connect(lambda: self.check_now(manual=False))
        self.timer.start()

        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(2500, lambda: self.check_now(manual=False))

    def handle_external_activation(self, args: list[str]):
        """Handle IPC ping when a second `chameleon-tray` invocation occurs."""
        if "--check-now" in args:
            self.check_now(manual=True)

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

    def _on_toast_clicked(self):
        if self._last_has_security:
            self._launch_gui("--security")
        else:
            self._launch_gui("--updates")

    def _on_toast_action(self, action_key: str):
        if action_key == "now":
            self._launch_gui("--updates", "--auto-update")
        elif action_key == "security":
            self._launch_gui("--security")
        elif action_key == "updates":
            self._launch_gui("--updates")

    def show_desktop_toast(
        self,
        title: str,
        body: str,
        urgent: bool = False,
        timeout_ms: int = 10000,
        actions: list[tuple[str, str]] | None = None,
    ) -> bool:
        """Display a native desktop toast popup (notify-send with clickable actions + Qt tray fallback)."""
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return True

        cmd = build_desktop_toast_command(
            title=title,
            body=body,
            urgency="critical" if urgent else "normal",
            timeout_ms=timeout_ms,
            actions=actions,
        )
        if cmd:
            def _run_toast():
                try:
                    res = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=max(15, int(timeout_ms / 1000) + 10),
                    )
                    chosen = (res.stdout or "").strip()
                    if chosen:
                        self.toast_action_triggered.emit(chosen)
                except Exception:
                    pass

            threading.Thread(target=_run_toast, daemon=True).start()
            return True

        # Fallback when `notify-send` is not installed
        try:
            self.tray.showMessage(
                title,
                body,
                QSystemTrayIcon.MessageIcon.Warning if urgent else QSystemTrayIcon.MessageIcon.Information,
                timeout_ms,
            )
            return True
        except Exception:
            return False

    def _on_toggle_toasts(self, checked: bool):
        self.cfg = load_config()
        self.cfg["tray_toast_notifications"] = bool(checked)
        save_config(self.cfg)
        if checked:
            self.show_desktop_toast(
                __app_name__,
                "Desktop update toast notifications enabled — you'll be alerted when updates are available.",
                timeout_ms=4500,
            )

    def _on_toggle_autostart(self, checked: bool):
        _, msg = set_tray_autostart(checked)
        self.show_desktop_toast(__app_name__, msg, timeout_ms=4000)

    def _on_toggle_replace(self, checked: bool):
        _, msg = set_replace_native_updater(checked)
        self.show_desktop_toast(__app_name__, msg, timeout_ms=4500)

    def _on_toggle_auto_self_update(self, checked: bool):
        cfg = load_config()
        cfg["auto_self_update_force"] = bool(checked)
        save_config(cfg)
        self.cfg = cfg
        self.show_desktop_toast(
            __app_name__,
            "Silent Chameleon auto-updates enabled (updates automatically in the background with no prompts)."
            if checked
            else "Silent Chameleon auto-updates disabled — you'll only be notified to update manually.",
            timeout_ms=4500,
        )

    def _restart_tray(self):
        tray_bin = shutil.which("chameleon-tray") or str(Path(__file__).resolve().parent.parent / "bin" / "chameleon-tray")
        try:
            guard = getattr(self, "_instance_guard", None)
            if guard is not None:
                guard.release()
            subprocess.Popen(
                [tray_bin],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.app.quit()
        except Exception:
            pass

    def should_send_update_toast(self, count: int, has_sec: bool, manual: bool = False, now: float | None = None) -> bool:
        """Decide whether to pop a desktop toast for the current update check."""
        cfg = load_config()
        if not manual and not bool(cfg.get("tray_toast_notifications", True)):
            return False
        if manual:
            return True
        if count <= 0:
            return False
        ts = time.time() if now is None else now
        remind_hours = max(1.0, float(cfg.get("tray_notify_remind_hours", 4) or 4))
        # Notify immediately when: first detection, count changed/increased, newly urgent security advisory,
        # or periodic reminder window elapsed while updates are still pending.
        if self.last_notified_count != count:
            return True
        if has_sec and not self._last_has_security:
            return True
        if (ts - self.last_toast_ts) >= (remind_hours * 3600.0):
            return True
        return False

    def check_now(self, manual: bool = False):
        if self._worker is not None and self._worker.isRunning():
            return
        self.act_status.setText("Checking for updates…")
        w = TrayUpdateCheckWorker(manual=manual)
        w.finished_check.connect(self._on_check_done)
        self._worker = w
        w.start()

    def _on_check_done(self, count: int, updates: list, self_info, auto_updated_ver: str = "", manual: bool = False):
        self.last_count = count
        if auto_updated_ver:
            imm = detect_immutable_environment()
            imm_note = (
                " (other OS updates still require a reboot)"
                if imm.get("is_immutable")
                else ""
            )
            self.show_desktop_toast(
                __app_name__,
                f"Chameleon automatically updated to v{auto_updated_ver} in the background.{imm_note}",
                timeout_ms=5500,
            )
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QTimer.singleShot(800, self._restart_tray)
            return

        has_sec = any(
            getattr(u, "extra", {}).get("security") or "cve" in str(getattr(u, "source_label", "")).lower()
            for u in updates
        )
        self.tray.setIcon(build_badged_tray_icon(self.base_icon, count, security_urgent=has_sec))
        if count == 0:
            self.last_notified_count = 0
            self._last_has_security = False
            self.act_status.setText("✓ System & apps are up to date")
            self.tray.setToolTip(f"{__app_name__} — All apps & system packages up to date")
            if manual:
                self.show_desktop_toast(
                    f"{__app_name__} — Up to Date",
                    "All system packages, Flatpaks, AppImages, Nix & Snap apps are up to date.",
                    timeout_ms=5000,
                )
        else:
            self.act_status.setText(f"⬆ {count} update(s) available")
            self.tray.setToolTip(f"{__app_name__} — {count} update(s) available (click to update)")
            if self.should_send_update_toast(count, has_sec, manual=manual):
                self.last_notified_count = count
                self._last_has_security = has_sec
                self.last_toast_ts = time.time()
                sample = ", ".join(getattr(u, "name", "") for u in updates[:4] if getattr(u, "name", ""))
                more = f" (+{count - 4} more)" if count > 4 else ""
                title = (
                    f"{__app_name__} — {count} Security & System Update(s) Available"
                    if has_sec
                    else f"{__app_name__} — {count} Update(s) Available"
                )
                body = (
                    f"{sample}{more}\n"
                    f"Click to open Chameleon Installer and install your pending updates."
                )
                actions = [
                    ("updates", "Review & Update"),
                    ("now", "Update All Now"),
                ]
                if has_sec:
                    actions.insert(0, ("security", "View Security Advisories"))
                self.show_desktop_toast(
                    title=title,
                    body=body,
                    urgent=has_sec,
                    timeout_ms=12000 if has_sec else 10000,
                    actions=actions,
                )
            else:
                self._last_has_security = has_sec


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    guard: SingleInstanceGuard | None = None
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen" and os.environ.get("CHAMELEON_ALLOW_MULTIPLE") != "1":
        guard = SingleInstanceGuard("chameleon-tray")
        if not guard.acquire(forward_args=args):
            return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(f"{__app_name__} Tray")
    ctrl = ChameleonTrayController(app)
    ctrl._instance_guard = guard
    if guard is not None:
        guard.start_qt_listener(ctrl.handle_external_activation, parent=ctrl)
        app.aboutToQuit.connect(guard.release)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
