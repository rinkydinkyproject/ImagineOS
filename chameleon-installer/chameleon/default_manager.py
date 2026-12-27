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


def swap_myrlyn_bazaar_shortcuts_to_chameleon(
    config_home: Path | None = None,
    reload_plasma: bool = True,
) -> tuple[bool, str]:
    """ImagineOS / openSUSE helper: remove Myrlyn & Bazaar shortcuts from the KDE Plasma panel,
    taskbar, quicklaunch, standalone panel icons, and favorites — and pin Chameleon Installer in
    their place (keeps Myrlyn & Bazaar applications installed!).
    """
    cfg_dir = config_home or _xdg_config_home()
    applets_rc = cfg_dir / "plasma-org.kde.plasma.desktop-appletsrc"
    remove_bare = {
        "myrlyn-sudo.desktop",
        "myrlyn.desktop",
        "org.opensuse.myrlyn.desktop",
        "io.github.kolunmi.bazaar.desktop",
        "imagineos-bazaar.desktop",
        "imagineos-updater.desktop",
    }
    chameleon_bare = ["chameleon-installer.desktop", "chameleon-updater.desktop"]

    def _entry_basename(entry: str) -> str:
        s = entry.strip().removeprefix("applications:").removeprefix("preferred://")
        if s.startswith("file://"):
            s = s[len("file://"):]
        return os.path.basename(s).lower()

    changed_lists = 0
    if applets_rc.is_file():
        try:
            orig_txt = applets_rc.read_text(encoding="utf-8", errors="ignore")
            backup = cfg_dir / "plasma-org.kde.plasma.desktop-appletsrc.bak-chameleon"
            if not backup.exists():
                backup.write_text(orig_txt, encoding="utf-8")
            new_lines: list[str] = []
            for line in orig_txt.splitlines():
                if line.startswith(("favorites=", "launchers=", "launcherUrls=")):
                    key, raw_val = line.split("=", 1)
                    entries = [e.strip() for e in raw_val.split(",") if e.strip()]
                    use_app_prefix = (key == "launchers") or any(e.startswith("applications:") for e in entries)
                    out_entries: list[str] = []
                    insert_at = -1
                    for e in entries:
                        if _entry_basename(e) in remove_bare:
                            if insert_at < 0:
                                insert_at = len(out_entries)
                            continue
                        out_entries.append(e)
                    if key in ("favorites", "launchers"):
                        to_add = [f"applications:{c}" if use_app_prefix else c for c in chameleon_bare]
                        existing_basenames = {_entry_basename(x) for x in out_entries}
                        missing = [x for x in to_add if _entry_basename(x) not in existing_basenames]
                        if missing:
                            if insert_at >= 0:
                                out_entries[insert_at:insert_at] = missing
                            else:
                                out_entries.extend(missing)
                    new_line = f"{key}=" + ",".join(out_entries)
                    if new_line != line:
                        changed_lists += 1
                    new_lines.append(new_line)
                else:
                    new_lines.append(line)
            if changed_lists > 0:
                applets_rc.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        except OSError as exc:
            return False, f"Could not update KDE Plasma panel config: {exc}"

    # Also apply live via Plasma scripting D-Bus if running inside KDE Plasma
    live_applied = False
    if reload_plasma and config_home is None:
        qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
        if qdbus:
            js = (
                "var rem = {'myrlyn-sudo.desktop':1,'myrlyn.desktop':1,'org.opensuse.myrlyn.desktop':1,"
                "'io.github.kolunmi.bazaar.desktop':1,'imagineos-bazaar.desktop':1,'imagineos-updater.desktop':1};"
                "function bn(s){ return String(s||'').replace(/^applications:/,'').replace(/^file:\\/\\//,'').split('/').pop().toLowerCase(); }"
                "function toArr(v){ if(Array.isArray(v)) return v.filter(function(x){return String(x).length>0;});"
                "  return String(v||'').split(',').map(function(x){return x.trim();}).filter(function(x){return x.length>0;}); }"
                "var p = panels();"
                "for (var i = 0; i < p.length; i++) {"
                "  var ws = p[i].widgets();"
                "  for (var j = 0; j < ws.length; j++) {"
                "    var w = ws[j];"
                "    if (w.type == 'org.kde.plasma.icontasks' || w.type == 'org.kde.plasma.taskmanager') {"
                "      w.currentConfigGroup = ['General'];"
                "      var ls = toArr(w.readConfig('launchers', ''));"
                "      var nl = []; var ins = -1; var seen = {};"
                "      for (var k=0;k<ls.length;k++){ var b=bn(ls[k]); if(rem[b]){if(ins<0)ins=nl.length; continue;} nl.push(ls[k]); seen[b]=1; }"
                "      var add = ['applications:chameleon-installer.desktop','applications:chameleon-updater.desktop'];"
                "      for (var m=add.length-1;m>=0;m--){ var ab=bn(add[m]); if(!seen[ab]){ if(ins>=0) nl.splice(ins,0,add[m]); else nl.push(add[m]); seen[ab]=1; } }"
                "      w.writeConfig('launchers', nl);"
                "    } else if (w.type == 'org.kde.plasma.kickoff' || w.type == 'org.kde.plasma.kicker' || w.type == 'org.kde.plasma.kickerdash') {"
                "      w.currentConfigGroup = ['General'];"
                "      var fv = toArr(w.readConfig('favorites', ''));"
                "      var nf = []; var ins2 = -1; var seen2 = {};"
                "      for (var k=0;k<fv.length;k++){ var b2=bn(fv[k]); if(rem[b2]){if(ins2<0)ins2=nf.length; continue;} nf.push(fv[k]); seen2[b2]=1; }"
                "      var add2 = ['chameleon-installer.desktop','chameleon-updater.desktop'];"
                "      for (var m=add2.length-1;m>=0;m--){ var ab2=bn(add2[m]); if(!seen2[ab2]){ if(ins2>=0) nf.splice(ins2,0,add2[m]); else nf.push(add2[m]); seen2[ab2]=1; } }"
                "      w.writeConfig('favorites', nf);"
                "    } else if (w.type == 'org.kde.plasma.quicklaunch') {"
                "      w.currentConfigGroup = ['General'];"
                "      var ql = toArr(w.readConfig('launcherUrls', ''));"
                "      var nql = ql.filter(function(x){ return !rem[bn(x)]; });"
                "      if (nql.length != ql.length) w.writeConfig('launcherUrls', nql);"
                "    } else if (w.type == 'org.kde.plasma.icon') {"
                "      w.currentConfigGroup = ['General'];"
                "      var u = bn(w.readConfig('url', ''));"
                "      if (rem[u]) w.remove();"
                "    }"
                "  }"
                "}"
            )
            try:
                r = subprocess.run(
                    [qdbus, "org.kde.PlasmaShell", "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", js],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                )
                live_applied = r.returncode == 0
            except Exception:
                pass

    if live_applied or changed_lists > 0:
        return (
            True,
            "Removed Myrlyn & Bazaar shortcuts from the KDE Plasma Panel & favorites and pinned Chameleon Installer! "
            "(Myrlyn & Bazaar remain installed on your system.)",
        )
    return (
        True,
        "Chameleon shortcuts are already pinned in the Panel (or KDE Plasma panel config was not present yet — Myrlyn & Bazaar remain installed).",
    )


def launch_imagineos_cockpit() -> tuple[bool, str]:
    """Launch ImagineOS Cockpit System Administration UI (ImagineOS-only shortcut)."""
    for cand in ("/usr/bin/imagineos-cockpit", shutil.which("imagineos-cockpit") or ""):
        if cand and Path(cand).is_file():
            try:
                subprocess.Popen([cand], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return True, "Launched ImagineOS System Settings (Cockpit)."
            except Exception as exc:
                return False, f"Could not launch System Settings (imagineos-cockpit): {exc}"
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", "https://localhost:9090"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True, "Opened System Settings (Cockpit — https://localhost:9090)."
        except Exception as exc:
            return False, f"Could not open System Settings URL: {exc}"
    return False, "System Settings (Cockpit) launcher not found."
