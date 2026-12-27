"""Default Package Manager Registration & Reversible Native Updater Replacement.

Allows users on ImagineOS, openSUSE, Arch/CachyOS, Debian/Ubuntu, Fedora, Gentoo,
Slackware, and NixOS to:
  1. Set Chameleon Installer as their default package/app-store handler in
     `~/.config/mimeapps.list` (Flatpak, RPM, DEB, AppImage, appstream://, snap://)
     with full backup & 1-click Restore.
  2. Enable the `chameleon-tray` taskbar updater/notifier at login
     (`~/.config/autostart/chameleon-tray.desktop`).
  3. Safely & reversibly mask competing native tray updaters (KDE Discover Notifier,
     Pamac Tray, Ubuntu update-notifier, GNOME Software, Octopi, MintUpdate, dnfdragora)
     via user-level `Hidden=true` overrides in `~/.config/autostart/` (zero root required!).
"""
from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .models import CONFIG_DIR, load_config, save_config

CHAMELEON_DESKTOP_ID = "chameleon-installer.desktop"
CHAMELEON_TRAY_AUTOSTART_NAME = "chameleon-tray.desktop"
PREV_MIME_BACKUP = CONFIG_DIR / "prev_mimeapps.json"

PACKAGE_MIME_TYPES = [
    "application/vnd.flatpak.ref",
    "application/vnd.flatpak",
    "application/vnd.flatpak.repo",
    "application/x-rpm",
    "application/vnd.debian.binary-package",
    "application/vnd.appimage",
    "application/x-iso9660-appimage",
    "x-scheme-handler/appstream",
    "x-scheme-handler/snap",
]

COMPETING_NATIVE_UPDATERS = [
    "org.kde.discover.notifier.desktop",
    "pamac-tray.desktop",
    "pamac-tray-plasma.desktop",
    "pamac-tray-budgie.desktop",
    "update-notifier.desktop",
    "gnome-software-service.desktop",
    "org.gnome.Software.desktop",
    "octopi-notifier.desktop",
    "dnfdragora-updater.desktop",
    "mintupdate.desktop",
    "eos-update-notifier.desktop",
    "cachyos-update-notifier.desktop",
]

_MASK_MARKER = "X-Chameleon-Masked-Updater=true"


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))


def _mimeapps_path(config_home: Path | None = None) -> Path:
    return (config_home or _xdg_config_home()) / "mimeapps.list"


def _autostart_dir(config_home: Path | None = None) -> Path:
    return (config_home or _xdg_config_home()) / "autostart"


def _read_mimeapps(path: Path) -> configparser.RawConfigParser:
    cp = configparser.RawConfigParser()
    cp.optionxform = str  # preserve case
    if path.is_file():
        try:
            cp.read(path, encoding="utf-8")
        except Exception:
            pass
    return cp


def _write_mimeapps(path: Path, cp: configparser.RawConfigParser) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        cp.write(fh, space_around_delimiters=False)


def set_chameleon_as_default_package_manager(
    enable: bool = True,
    config_home: Path | None = None,
    backup_file: Path | None = None,
    run_xdg_mime: bool = True,
) -> tuple[bool, str]:
    """Register or restore Chameleon Installer as the default handler for package MIME types."""
    mpath = _mimeapps_path(config_home)
    bfile = backup_file or PREV_MIME_BACKUP
    cp = _read_mimeapps(mpath)
    if not cp.has_section("Default Applications"):
        cp.add_section("Default Applications")

    if enable:
        prev: dict[str, str] = {}
        if bfile.is_file():
            try:
                prev = json.loads(bfile.read_text(encoding="utf-8"))
            except Exception:
                prev = {}
        for mime in PACKAGE_MIME_TYPES:
            cur = cp.get("Default Applications", mime, fallback="").strip()
            if cur and cur != CHAMELEON_DESKTOP_ID and mime not in prev:
                prev[mime] = cur
            cp.set("Default Applications", mime, CHAMELEON_DESKTOP_ID)
        try:
            bfile.parent.mkdir(parents=True, exist_ok=True)
            bfile.write_text(json.dumps(prev, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
        _write_mimeapps(mpath, cp)
        if run_xdg_mime and shutil.which("xdg-mime"):
            try:
                subprocess.run(
                    ["xdg-mime", "default", CHAMELEON_DESKTOP_ID, *PACKAGE_MIME_TYPES],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                )
            except Exception:
                pass
        if config_home is None:
            cfg = load_config()
            cfg["default_package_manager"] = True
            save_config(cfg)
        return True, f"Chameleon Installer is now your default package manager ({len(PACKAGE_MIME_TYPES)} package & store formats registered)."

    # Restore previous defaults
    prev = {}
    if bfile.is_file():
        try:
            prev = json.loads(bfile.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    restored = 0
    for mime in PACKAGE_MIME_TYPES:
        if mime in prev and prev[mime]:
            cp.set("Default Applications", mime, prev[mime])
            restored += 1
        elif cp.get("Default Applications", mime, fallback="").strip() == CHAMELEON_DESKTOP_ID:
            cp.remove_option("Default Applications", mime)
            restored += 1
    _write_mimeapps(mpath, cp)
    if config_home is None:
        cfg = load_config()
        cfg["default_package_manager"] = False
        save_config(cfg)
    return True, f"Restored previous package manager defaults ({restored} MIME handlers reverted)."


def set_tray_autostart(
    enable: bool = True,
    config_home: Path | None = None,
    exec_path: str = "",
) -> tuple[bool, str]:
    """Enable or disable `chameleon-tray` auto-start at desktop login."""
    adir = _autostart_dir(config_home)
    target = adir / CHAMELEON_TRAY_AUTOSTART_NAME
    if enable:
        adir.mkdir(parents=True, exist_ok=True)
        tray_bin = exec_path or shutil.which("chameleon-tray") or "/usr/bin/chameleon-tray"
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Version=1.0\n"
            "Name=Chameleon Update Notifier\n"
            "Comment=Unified taskbar update & CVE security notifier for Chameleon Installer\n"
            f"Exec={tray_bin}\n"
            "Icon=chameleon-installer\n"
            "Terminal=false\n"
            "Categories=System;Settings;PackageManager;\n"
            "X-GNOME-Autostart-enabled=true\n"
            "X-KDE-autostart-phase=2\n"
        )
        target.write_text(content, encoding="utf-8")
        if config_home is None:
            cfg = load_config()
            cfg["tray_enabled"] = True
            save_config(cfg)
        return True, "Chameleon taskbar update notifier enabled at login."
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            pass
    if config_home is None:
        cfg = load_config()
        cfg["tray_enabled"] = False
        save_config(cfg)
    return True, "Chameleon taskbar update notifier removed from login autostart."


def set_replace_native_updater(
    enable: bool = True,
    config_home: Path | None = None,
    system_autostart_dirs: list[Path] | None = None,
) -> tuple[bool, str]:
    """Safely & reversibly hide/restore competing native tray updaters via ~/.config/autostart/ Hidden=true overrides."""
    adir = _autostart_dir(config_home)
    sys_dirs = system_autostart_dirs if system_autostart_dirs is not None else [
        Path("/etc/xdg/autostart"),
        Path("/usr/share/autostart"),
    ]

    if enable:
        adir.mkdir(parents=True, exist_ok=True)
        masked: list[str] = []
        for fname in COMPETING_NATIVE_UPDATERS:
            if any((sd / fname).is_file() for sd in sys_dirs):
                ov = adir / fname
                ov.write_text(
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    f"Name={fname.removesuffix('.desktop')}\n"
                    "Hidden=true\n"
                    "X-GNOME-Autostart-enabled=false\n"
                    f"{_MASK_MARKER}\n",
                    encoding="utf-8",
                )
                masked.append(fname)
        set_tray_autostart(True, config_home=config_home)
        if config_home is None:
            cfg = load_config()
            cfg["replace_native_updater"] = True
            save_config(cfg)
        if masked:
            return True, f"Chameleon Tray now replaces {len(masked)} native updater(s): {', '.join(masked)} (100% reversible)."
        return True, "Chameleon Tray enabled as your taskbar update notifier (no competing native tray updaters found in /etc/xdg/autostart)."

    unmasked = 0
    if adir.is_dir():
        for fname in COMPETING_NATIVE_UPDATERS:
            ov = adir / fname
            if ov.is_file():
                try:
                    if _MASK_MARKER in ov.read_text(encoding="utf-8", errors="ignore"):
                        ov.unlink()
                        unmasked += 1
                except OSError:
                    pass
    if config_home is None:
        cfg = load_config()
        cfg["replace_native_updater"] = False
        save_config(cfg)
    return True, f"Restored {unmasked} native system updater autostart entry(ies)."


def launch_tray_daemon() -> bool:
    """Start `chameleon-tray` detached in the background if not already running."""
    tray_bin = shutil.which("chameleon-tray")
    if not tray_bin:
        local_bin = Path(__file__).resolve().parent.parent / "bin" / "chameleon-tray"
        if local_bin.is_file():
            tray_bin = str(local_bin)
    if not tray_bin:
        return False
    try:
        subprocess.Popen(
            [tray_bin],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def get_default_manager_status(
    config_home: Path | None = None,
    system_autostart_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    mpath = _mimeapps_path(config_home)
    adir = _autostart_dir(config_home)
    sys_dirs = system_autostart_dirs if system_autostart_dirs is not None else [
        Path("/etc/xdg/autostart"),
        Path("/usr/share/autostart"),
    ]
    cp = _read_mimeapps(mpath)
    default_hits = sum(
        1 for mime in PACKAGE_MIME_TYPES
        if cp.get("Default Applications", mime, fallback="").strip() == CHAMELEON_DESKTOP_ID
    )
    detected_native = [f for f in COMPETING_NATIVE_UPDATERS if any((sd / f).is_file() for sd in sys_dirs)]
    masked_native: list[str] = []
    if adir.is_dir():
        for f in COMPETING_NATIVE_UPDATERS:
            p = adir / f
            if p.is_file():
                try:
                    if _MASK_MARKER in p.read_text(encoding="utf-8", errors="ignore"):
                        masked_native.append(f)
                except OSError:
                    pass
    return {
        "is_default_pkgmgr": default_hits >= 4,
        "registered_mime_count": default_hits,
        "tray_autostart": (adir / CHAMELEON_TRAY_AUTOSTART_NAME).is_file(),
        "native_updater_replaced": bool(masked_native) or bool(load_config().get("replace_native_updater", False)),
        "detected_native_updaters": detected_native,
        "masked_native_updaters": masked_native,
    }
