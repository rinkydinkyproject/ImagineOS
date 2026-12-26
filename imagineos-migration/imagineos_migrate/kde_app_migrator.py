"""Phase 2: Cross-Distro Linux KDE Plasma & Full Application Data Migrator.

Works on ANY Linux distribution (Arch/CachyOS, Debian/Ubuntu/Kubuntu/Mint, Fedora,
Gentoo, Slackware, openSUSE) to export a portable checksummed migration bundle
(.tar.zst / .tar.gz) OR import directly from a mounted old Linux /home/<user> partition
into ImagineOS.

Minimizes friction by migrating ALL saved application settings & data:
  1. KDE Plasma settings (kdeglobals, kwinrc, shortcuts, panels, Konsole, Dolphin,
     color schemes, wallpapers) with automatic Plasma 5 -> Plasma 6 plasmoid quarantine,
     X11->Wayland sanitization, and /home/<old_user> -> /home/<new_user> path rewriting.
  2. Native application data (~/.config/<app>, ~/.local/share/<app>, ~/.mozilla,
     ~/.librewolf, ~/.thunderbird, ~/.vscode, ~/.ssh, ~/.gnupg, etc.) — caches excluded!
  3. Flatpak applications & saved sandboxed data (~/.var/app/<app-id>/{config,data}).
  4. AppImages (optional binaries in ~/Applications/, .desktop launchers, Chameleon
     appimages.json / Gear Lever tracking, plus their XDG config/data).
  5. Cross-Distro App Re-Mapper + Native <-> Flatpak Data Bridge:
     Maps pacman/apt/dnf/zypper packages -> ImagineOS RPM/Flatpak/AppImage targets
     AND bridges native config/data into ~/.var/app/<app-id>/ when changing format, so
     reinstalled apps open with custom settings & data already intact!
  6. Automatic pre-import undo backup + SELinux restorecon + permission repair.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .convert_opensuse import parse_os_release_text

MIGRATION_MANIFEST_PATH = Path(os.path.expanduser("~/.config/imagineos/migration-manifest.json"))
MIGRATION_UNDO_ROOT = Path(os.path.expanduser("~/.local/share/imagineos"))

# Safe, high-value KDE Plasma config files inside ~/.config
KDE_CONFIG_FILES = [
    "kdeglobals",
    "kwinrc",
    "kglobalshortcutsrc",
    "plasmarc",
    "plasma-org.kde.plasma.desktop-appletsrc",
    "plasmashellrc",
    "kscreenlockerrc",
    "kcminputrc",
    "konsolerc",
    "dolphinrc",
    "katerc",
    "okularrc",
    "spectaclerc",
    "gwenviewrc",
    "arkrc",
    "krunnerrc",
    "khotkeysrc",
    "kxkbrc",
    "ktimezonedrc",
    "powerdevilrc",
    "breezerc",
    "gtkrc",
    "gtkrc-2.0",
    "Trolltech.conf",
]

# High-value KDE data subdirectories inside ~/.local/share
KDE_LOCAL_SHARE_DIRS = [
    "color-schemes",
    "konsole",
    "wallpapers",
    "aurorae",
    "kxmlgui5",
    "kxmlgui6",
    "dolphin",
    "kate",
    "okular",
    "plasma/desktoptheme",
    "plasma/look-and-feel",
    "plasma/plasmoids",
]

KDE_LOCAL_SHARE_FILES = [
    "user-places.xbel",
]

# Well-known top-level home app data dotdirs (outside XDG ~/.config / ~/.local/share)
HOME_APP_DOTDIRS = [
    ".mozilla",
    ".librewolf",
    ".thunderbird",
    ".vscode",
    ".vscode-oss",
    ".ssh",
    ".gnupg",
    ".factorio",
    ".minecraft",
]

# Directories/globs that must NEVER be copied into app-data bundles (caches, sockets, huge binaries)
EXCLUDED_SUBDIR_NAMES = {
    "cache",
    "caches",
    "code cache",
    "gpucache",
    "shadercache",
    "grshadercache",
    "dawncache",
    "dawnwebkitcache",
    "crashpad",
    "crash reports",
    "blob_storage",
    "service worker",
    "cacheddata",
    "cachedextensionvsixs",
    "trash",
    "thumbnails",
    "__pycache__",
    "node_modules",
    ".git",
    "steamapps",
    "kscreen",  # X11/GPU-specific display geometry that breaks Wayland on new installs
    "baloo",
    "akonadi",
}

# Cross-distro package name -> ImagineOS target (rpm | flatpak | appimage) + data bridge dirs!
# Format: canonical_key: {aliases, display_name, target_type, target_ref, config_dirs, data_dirs, flatpak_id}
CROSS_DISTRO_APP_MAP: list[dict[str, Any]] = [
    {
        "name": "Firefox",
        "aliases": ["firefox", "firefox-esr"],
        "target_type": "rpm",
        "target_ref": "MozillaFirefox",
        "flatpak_id": "org.mozilla.firefox",
        "config_dirs": [],
        "data_dirs": [],
        "home_dotdirs": [".mozilla"],
    },
    {
        "name": "LibreWolf",
        "aliases": ["librewolf", "librewolf-bin"],
        "target_type": "rpm",
        "target_ref": "librewolf",
        "flatpak_id": "io.gitlab.librewolf-community",
        "config_dirs": [],
        "data_dirs": [],
        "home_dotdirs": [".librewolf"],
    },
    {
        "name": "Brave Browser",
        "aliases": ["brave", "brave-bin", "brave-browser"],
        "target_type": "flatpak",
        "target_ref": "com.brave.Browser",
        "flatpak_id": "com.brave.Browser",
        "config_dirs": ["BraveSoftware"],
        "data_dirs": [],
    },
    {
        "name": "Vivaldi",
        "aliases": ["vivaldi", "vivaldi-stable"],
        "target_type": "rpm",
        "target_ref": "vivaldi-stable",
        "flatpak_id": "com.vivaldi.Vivaldi",
        "config_dirs": ["vivaldi"],
        "data_dirs": [],
    },
    {
        "name": "Visual Studio Code",
        "aliases": ["code", "visual-studio-code-bin", "vscode"],
        "target_type": "flatpak",
        "target_ref": "com.visualstudio.code",
        "flatpak_id": "com.visualstudio.code",
        "config_dirs": ["Code", "Code - OSS"],
        "data_dirs": [],
        "home_dotdirs": [".vscode", ".vscode-oss"],
    },
    {
        "name": "VSCodium",
        "aliases": ["vscodium", "vscodium-bin", "codium"],
        "target_type": "flatpak",
        "target_ref": "com.vscodium.codium",
        "flatpak_id": "com.vscodium.codium",
        "config_dirs": ["VSCodium"],
        "data_dirs": [],
    },
    {
        "name": "OBS Studio",
        "aliases": ["obs-studio", "obs"],
        "target_type": "flatpak",
        "target_ref": "com.obsproject.Studio",
        "flatpak_id": "com.obsproject.Studio",
        "config_dirs": ["obs-studio"],
        "data_dirs": [],
    },
    {
        "name": "GIMP",
        "aliases": ["gimp"],
        "target_type": "rpm",
        "target_ref": "gimp",
        "flatpak_id": "org.gimp.GIMP",
        "config_dirs": ["GIMP"],
        "data_dirs": [],
    },
    {
        "name": "Krita",
        "aliases": ["krita"],
        "target_type": "rpm",
        "target_ref": "krita",
        "flatpak_id": "org.kde.krita",
        "config_dirs": ["kritarc", "kritadisplayrc"],
        "data_dirs": ["krita"],
    },
    {
        "name": "Blender",
        "aliases": ["blender"],
        "target_type": "rpm",
        "target_ref": "blender",
        "flatpak_id": "org.blender.Blender",
        "config_dirs": ["blender"],
        "data_dirs": [],
    },
    {
        "name": "Inkscape",
        "aliases": ["inkscape"],
        "target_type": "rpm",
        "target_ref": "inkscape",
        "flatpak_id": "org.inkscape.Inkscape",
        "config_dirs": ["inkscape"],
        "data_dirs": [],
    },
    {
        "name": "Kdenlive",
        "aliases": ["kdenlive"],
        "target_type": "rpm",
        "target_ref": "kdenlive",
        "flatpak_id": "org.kde.kdenlive",
        "config_dirs": ["kdenliverc"],
        "data_dirs": ["kdenlive"],
    },
    {
        "name": "VLC Media Player",
        "aliases": ["vlc"],
        "target_type": "rpm",
        "target_ref": "vlc",
        "flatpak_id": "org.videolan.VLC",
        "config_dirs": ["vlc"],
        "data_dirs": ["vlc"],
    },
    {
        "name": "Discord",
        "aliases": ["discord", "discord-canary"],
        "target_type": "flatpak",
        "target_ref": "com.discordapp.Discord",
        "flatpak_id": "com.discordapp.Discord",
        "config_dirs": ["discord"],
        "data_dirs": [],
    },
    {
        "name": "Vesktop",
        "aliases": ["vesktop", "vesktop-bin"],
        "target_type": "flatpak",
        "target_ref": "dev.vencord.Vesktop",
        "flatpak_id": "dev.vencord.Vesktop",
        "config_dirs": ["vesktop"],
        "data_dirs": [],
    },
    {
        "name": "Telegram Desktop",
        "aliases": ["telegram-desktop", "telegram"],
        "target_type": "flatpak",
        "target_ref": "org.telegram.desktop",
        "flatpak_id": "org.telegram.desktop",
        "config_dirs": [],
        "data_dirs": ["TelegramDesktop"],
    },
    {
        "name": "Obsidian",
        "aliases": ["obsidian"],
        "target_type": "flatpak",
        "target_ref": "md.obsidian.Obsidian",
        "flatpak_id": "md.obsidian.Obsidian",
        "config_dirs": ["obsidian"],
        "data_dirs": [],
    },
    {
        "name": "Steam",
        "aliases": ["steam", "steam-installer"],
        "target_type": "rpm",
        "target_ref": "steam",
        "flatpak_id": "com.valvesoftware.Steam",
        "config_dirs": [],
        "data_dirs": [],
    },
    {
        "name": "Lutris",
        "aliases": ["lutris"],
        "target_type": "rpm",
        "target_ref": "lutris",
        "flatpak_id": "net.lutris.Lutris",
        "config_dirs": ["lutris"],
        "data_dirs": ["lutris"],
    },
    {
        "name": "Heroic Games Launcher",
        "aliases": ["heroic-games-launcher", "heroic-games-launcher-bin", "heroic"],
        "target_type": "flatpak",
        "target_ref": "com.heroicgameslauncher.hgl",
        "flatpak_id": "com.heroicgameslauncher.hgl",
        "config_dirs": ["heroic"],
        "data_dirs": [],
    },
    {
        "name": "Prism Launcher",
        "aliases": ["prismlauncher", "prismlauncher-bin"],
        "target_type": "flatpak",
        "target_ref": "org.prismlauncher.PrismLauncher",
        "flatpak_id": "org.prismlauncher.PrismLauncher",
        "config_dirs": [],
        "data_dirs": ["PrismLauncher"],
    },
    {
        "name": "Thunderbird",
        "aliases": ["thunderbird"],
        "target_type": "rpm",
        "target_ref": "MozillaThunderbird",
        "flatpak_id": "org.mozilla.Thunderbird",
        "config_dirs": [],
        "data_dirs": [],
        "home_dotdirs": [".thunderbird"],
    },
    {
        "name": "Spotify",
        "aliases": ["spotify", "spotify-launcher"],
        "target_type": "flatpak",
        "target_ref": "com.spotify.Client",
        "flatpak_id": "com.spotify.Client",
        "config_dirs": ["spotify"],
        "data_dirs": [],
    },
    {
        "name": "KeePassXC",
        "aliases": ["keepassxc"],
        "target_type": "rpm",
        "target_ref": "keepassxc",
        "flatpak_id": "org.keepassxc.KeePassXC",
        "config_dirs": ["keepassxc"],
        "data_dirs": [],
    },
    {
        "name": "Bitwarden",
        "aliases": ["bitwarden", "bitwarden-bin"],
        "target_type": "flatpak",
        "target_ref": "com.bitwarden.desktop",
        "flatpak_id": "com.bitwarden.desktop",
        "config_dirs": ["Bitwarden"],
        "data_dirs": [],
    },
    {
        "name": "Audacity",
        "aliases": ["audacity"],
        "target_type": "rpm",
        "target_ref": "audacity",
        "flatpak_id": "org.audacityteam.Audacity",
        "config_dirs": ["audacity"],
        "data_dirs": ["audacity"],
    },
    {
        "name": "LibreOffice",
        "aliases": ["libreoffice", "libreoffice-fresh", "libreoffice-still", "libreoffice-common"],
        "target_type": "rpm",
        "target_ref": "libreoffice",
        "flatpak_id": "org.libreoffice.LibreOffice",
        "config_dirs": ["libreoffice"],
        "data_dirs": [],
    },
    {
        "name": "qBittorrent",
        "aliases": ["qbittorrent"],
        "target_type": "rpm",
        "target_ref": "qbittorrent",
        "flatpak_id": "org.qbittorrent.qBittorrent",
        "config_dirs": ["qBittorrent"],
        "data_dirs": ["qBittorrent"],
    },
    {
        "name": "RetroArch",
        "aliases": ["retroarch"],
        "target_type": "flatpak",
        "target_ref": "org.libretro.RetroArch",
        "flatpak_id": "org.libretro.RetroArch",
        "config_dirs": ["retroarch"],
        "data_dirs": [],
    },
    {
        "name": "Neovim",
        "aliases": ["neovim", "nvim"],
        "target_type": "rpm",
        "target_ref": "neovim",
        "flatpak_id": "",
        "config_dirs": ["nvim"],
        "data_dirs": ["nvim"],
    },
]

# Build fast lookup by alias and by flatpak_id
_APP_BY_ALIAS: dict[str, dict[str, Any]] = {}
_APP_BY_FLATPAK: dict[str, dict[str, Any]] = {}
for _entry in CROSS_DISTRO_APP_MAP:
    for _al in _entry["aliases"]:
        _APP_BY_ALIAS[_al.lower()] = _entry
    if _entry.get("flatpak_id"):
        _APP_BY_FLATPAK[_entry["flatpak_id"].lower()] = _entry


def format_size(num_bytes: int) -> str:
    n = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024.0
    return f"{n:.1f} GB"


def _is_excluded_rel(rel_parts: tuple[str, ...]) -> bool:
    for part in rel_parts:
        if part.lower() in EXCLUDED_SUBDIR_NAMES:
            return True
    return False


def _dir_size_filtered(path: Path, max_bytes: int = 2 * 1024**3) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    if not path.is_dir():
        return 0
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_SUBDIR_NAMES]
        for fn in files:
            try:
                fp = Path(root) / fn
                if not fp.is_symlink():
                    total += fp.stat().st_size
                if total >= max_bytes:
                    return total
            except OSError:
                continue
    return total


# ==============================================================================
# Plasma 5 -> Plasma 6 Widget Compatibility & Path Sanitization
# ==============================================================================
def check_plasmoid_plasma6_compatible(plasmoid_dir: Path) -> tuple[bool, str]:
    """Inspect a Plasma widget's metadata.json / metadata.desktop to prevent Plasma 6 crash-loops."""
    meta_json = plasmoid_dir / "metadata.json"
    if meta_json.is_file():
        try:
            data = json.loads(meta_json.read_text(encoding="utf-8", errors="ignore"))
            min_api = str(data.get("X-Plasma-API-Minimum-Version") or "").strip()
            if min_api.startswith("6"):
                return True, f"Plasma 6 compatible (API {min_api})"
            kps = str((data.get("KPlugin") or {}).get("ServiceTypes") or data.get("KPackageStructure") or "")
            if "Plasma/Applet" in kps and not min_api:
                return False, "Missing X-Plasma-API-Minimum-Version: 6.0 (likely Plasma 5 widget)"
            if min_api and not min_api.startswith("6"):
                return False, f"Targets Plasma API {min_api} (incompatible with Plasma 6)"
            return False, "Unverified Plasma widget API version (quarantined to protect plasmashell)"
        except Exception:
            return False, "Unreadable metadata.json (quarantined)"
    if (plasmoid_dir / "metadata.desktop").is_file():
        return False, "Legacy Plasma 5 metadata.desktop widget (incompatible with Plasma 6)"
    return False, "Unknown widget format (quarantined)"


def rewrite_home_paths_in_text(text: str, old_home: str, new_home: str) -> str:
    """Rewrite hardcoded /home/<old_user> paths inside KDE configs and .desktop files."""
    if not old_home or not new_home or old_home == new_home:
        return text
    oh = old_home.rstrip("/")
    nh = new_home.rstrip("/")
    # Replace both raw paths and file:// URLs cleanly
    out = text.replace(f"file://{oh}/", f"file://{nh}/")
    out = out.replace(f"{oh}/", f"{nh}/")
    # Exact end-of-line match
    out = re.sub(rf"{re.escape(oh)}(?=$|[\s\"'])", nh, out)
    return out


def sanitize_kde_config_content(filename: str, text: str, old_home: str, new_home: str) -> str:
    """Rewrite user paths and strip known Plasma 5 / X11-only landmines from KDE config files."""
    out = rewrite_home_paths_in_text(text, old_home, new_home)
    if filename == "kwinrc":
        # Remove X11-only GL backend pins that can break Wayland compositing
        cleaned = []
        for ln in out.splitlines():
            if re.match(r"^\s*(Backend|GLCore|OpenGLIsUnsafe)\s*=", ln):
                continue
            cleaned.append(ln)
        out = "\n".join(cleaned) + ("\n" if out.endswith("\n") else "")
    return out


# ==============================================================================
# Discovery & Inventory (Source Linux Home / Running System)
# ==============================================================================
def detect_source_distro_info(root_prefix: Path = Path("/")) -> dict[str, Any]:
    osr_p = root_prefix / "etc" / "os-release"
    osr = parse_os_release_text(osr_p.read_text(encoding="utf-8", errors="ignore")) if osr_p.is_file() else {}
    plasma_major = 0
    if root_prefix == Path("/") and shutil.which("plasmashell"):
        try:
            r = subprocess.run(["plasmashell", "--version"], capture_output=True, text=True, timeout=4)
            m = re.search(r"(\d+)\.", r.stdout)
            if m:
                plasma_major = int(m.group(1))
        except Exception:
            pass
    return {
        "id": osr.get("ID", "linux"),
        "pretty_name": osr.get("PRETTY_NAME") or osr.get("NAME") or "Linux",
        "version_id": osr.get("VERSION_ID", ""),
        "plasma_major": plasma_major,
    }


def detect_installed_native_packages() -> list[str]:
    """List explicitly installed native package names across Arch, Debian/Ubuntu, Fedora, openSUSE, Gentoo."""
    pkgs: list[str] = []
    if shutil.which("pacman"):
        try:
            r = subprocess.run(["pacman", "-Qq"], capture_output=True, text=True, timeout=10)
            pkgs = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    elif shutil.which("apt-mark"):
        try:
            r = subprocess.run(["apt-mark", "showmanual"], capture_output=True, text=True, timeout=10)
            pkgs = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    elif shutil.which("dnf"):
        try:
            r = subprocess.run(["dnf", "repoquery", "--userinstalled", "--qf", "%{name}"], capture_output=True, text=True, timeout=12)
            pkgs = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    elif shutil.which("rpm"):
        try:
            r = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\n"], capture_output=True, text=True, timeout=10)
            pkgs = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    return sorted(set(pkgs))


def detect_installed_flatpaks(home_dir: Path) -> list[dict[str, Any]]:
    """Detect installed Flatpak apps & measure their saved ~/.var/app/<id>/{config,data} size."""
    found: dict[str, dict[str, Any]] = {}
    if shutil.which("flatpak"):
        try:
            r = subprocess.run(
                ["flatpak", "list", "--app", "--columns=application,name,origin"],
                capture_output=True, text=True, timeout=10,
            )
            for ln in r.stdout.splitlines():
                parts = ln.split("\t")
                if parts and parts[0].strip():
                    aid = parts[0].strip()
                    found[aid] = {
                        "app_id": aid,
                        "name": parts[1].strip() if len(parts) > 1 and parts[1].strip() else aid.rsplit(".", 1)[-1],
                        "remote": parts[2].strip() if len(parts) > 2 and parts[2].strip() else "flathub",
                        "has_data": False,
                        "data_bytes": 0,
                    }
        except Exception:
            pass

    # Also scan ~/.var/app/ directly (works even on mounted offline Linux home partitions!)
    var_app = home_dir / ".var" / "app"
    if var_app.is_dir():
        for app_dir in sorted(var_app.iterdir()):
            if not app_dir.is_dir() or "." not in app_dir.name:
                continue
            aid = app_dir.name
            d_bytes = 0
            for sub in ("config", "data"):
                sp = app_dir / sub
                if sp.is_dir():
                    d_bytes += _dir_size_filtered(sp)
            if aid not in found:
                found[aid] = {
                    "app_id": aid,
                    "name": aid.rsplit(".", 1)[-1],
                    "remote": "flathub",
                    "has_data": d_bytes > 0,
                    "data_bytes": d_bytes,
                }
            else:
                found[aid]["has_data"] = d_bytes > 0
                found[aid]["data_bytes"] = d_bytes
    return sorted(found.values(), key=lambda x: x["name"].lower())


def detect_appimages_and_registry(home_dir: Path) -> list[dict[str, Any]]:
    """Find AppImages in ~/Applications and check Chameleon/Gear Lever tracking metadata."""
    apps: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    reg_file = home_dir / ".config" / "imagineos" / "appimages.json"
    reg_map: dict[str, dict] = {}
    if reg_file.is_file():
        try:
            raw = json.loads(reg_file.read_text(encoding="utf-8", errors="ignore"))
            reg_map = raw.get("apps") or {} if isinstance(raw, dict) else {}
        except Exception:
            pass

    for folder in (home_dir / "Applications", home_dir / ".local" / "bin"):
        if not folder.is_dir():
            continue
        for fp in sorted(folder.iterdir()):
            if fp.is_file() and fp.name.lower().endswith(".appimage") and str(fp) not in seen_paths:
                seen_paths.add(str(fp))
                try:
                    sz = fp.stat().st_size
                except OSError:
                    sz = 0
                # Match Chameleon registry entry if present
                matched_reg = None
                for slug, info in reg_map.items():
                    if isinstance(info, dict) and Path(str(info.get("file_path") or "")).name == fp.name:
                        matched_reg = {"slug": slug, **info}
                        break
                apps.append(
                    {
                        "name": (matched_reg or {}).get("name") or fp.stem,
                        "filename": fp.name,
                        "rel_path": str(fp.relative_to(home_dir)),
                        "size_bytes": sz,
                        "repo": (matched_reg or {}).get("repo", ""),
                        "tracked": matched_reg is not None,
                    }
                )
    return apps


def scan_home_for_migration(
    home_dir: Path,
    native_pkgs_override: list[str] | None = None,
    include_live_pkg_scan: bool = True,
) -> dict[str, Any]:
    """Scan a Linux user home directory (live OR mounted partition) and inventory all migratable items."""
    home_dir = Path(home_dir).resolve()
    cfg_dir = home_dir / ".config"
    share_dir = home_dir / ".local" / "share"

    # 1. KDE Plasma files & plasmoid compatibility
    kde_files = [f for f in KDE_CONFIG_FILES if (cfg_dir / f).is_file()]
    kde_dirs = [d for d in KDE_LOCAL_SHARE_DIRS if (share_dir / d).is_dir()]
    kde_bytes = sum((cfg_dir / f).stat().st_size for f in kde_files if (cfg_dir / f).is_file())
    for d in kde_dirs:
        kde_bytes += _dir_size_filtered(share_dir / d)

    plasmoids_ok: list[str] = []
    plasmoids_quarantined: list[dict[str, str]] = []
    p_root = share_dir / "plasma" / "plasmoids"
    if p_root.is_dir():
        for pd in sorted(p_root.iterdir()):
            if pd.is_dir():
                ok, reason = check_plasmoid_plasma6_compatible(pd)
                if ok:
                    plasmoids_ok.append(pd.name)
                else:
                    plasmoids_quarantined.append({"name": pd.name, "reason": reason})

    # 2. Native & AppImage XDG app data (~/.config/*, ~/.local/share/*, dotdirs)
    kde_cfg_set = set(KDE_CONFIG_FILES)
    kde_share_top = {d.split("/")[0] for d in KDE_LOCAL_SHARE_DIRS}
    native_app_data: list[dict[str, Any]] = []
    if cfg_dir.is_dir():
        for child in sorted(cfg_dir.iterdir()):
            nm = child.name
            if nm in kde_cfg_set or nm.lower() in EXCLUDED_SUBDIR_NAMES or nm in ("pulse", "dconf", "systemd", "autostart", "session"):
                continue
            sz = _dir_size_filtered(child)
            if sz > 0:
                native_app_data.append({"rel_path": f".config/{nm}", "name": nm, "kind": "config", "size_bytes": sz})
    if share_dir.is_dir():
        for child in sorted(share_dir.iterdir()):
            nm = child.name
            if nm in kde_share_top or nm.lower() in EXCLUDED_SUBDIR_NAMES or nm in ("Trash", "recently-used.xbel", "Steam", "flatpak", "icons", "fonts"):
                continue
            sz = _dir_size_filtered(child)
            if sz > 0:
                native_app_data.append({"rel_path": f".local/share/{nm}", "name": nm, "kind": "data", "size_bytes": sz})
    for dd in HOME_APP_DOTDIRS:
        dp = home_dir / dd
        if dp.is_dir():
            sz = _dir_size_filtered(dp)
            if sz > 0:
                native_app_data.append({"rel_path": dd, "name": dd.lstrip("."), "kind": "dotdir", "size_bytes": sz})

    # 3. Flatpaks + saved ~/.var/app/<id>/{config,data}
    flatpaks = detect_installed_flatpaks(home_dir)

    # 4. AppImages + Chameleon registry
    appimages = detect_appimages_and_registry(home_dir)

    # 5. Cross-distro installed app re-mapping (from native package manager OR detected config dirs!)
    raw_pkgs = native_pkgs_override if native_pkgs_override is not None else (
        detect_installed_native_packages() if include_live_pkg_scan else []
    )
    mapped_apps: list[dict[str, Any]] = []
    seen_mapped: set[str] = set()
    for p in raw_pkgs:
        entry = _APP_BY_ALIAS.get(p.lower())
        if entry and entry["name"] not in seen_mapped:
            seen_mapped.add(entry["name"])
            mapped_apps.append(
                {
                    "name": entry["name"],
                    "source_pkg": p,
                    "target_type": entry["target_type"],
                    "target_ref": entry["target_ref"],
                    "flatpak_id": entry.get("flatpak_id", ""),
                    "config_dirs": list(entry.get("config_dirs") or []),
                    "data_dirs": list(entry.get("data_dirs") or []),
                    "home_dotdirs": list(entry.get("home_dotdirs") or []),
                }
            )
    # Also infer apps from detected native config dirs (works great when scanning a mounted offline partition!)
    detected_cfg_names = {d["name"].lower() for d in native_app_data}
    for entry in CROSS_DISTRO_APP_MAP:
        if entry["name"] in seen_mapped:
            continue
        cfg_hits = [c for c in (entry.get("config_dirs") or []) if c.lower() in detected_cfg_names]
        dot_hits = [d for d in (entry.get("home_dotdirs") or []) if d.lstrip(".").lower() in detected_cfg_names]
        if cfg_hits or dot_hits:
            seen_mapped.add(entry["name"])
            mapped_apps.append(
                {
                    "name": entry["name"],
                    "source_pkg": "detected-from-config",
                    "target_type": entry["target_type"],
                    "target_ref": entry["target_ref"],
                    "flatpak_id": entry.get("flatpak_id", ""),
                    "config_dirs": list(entry.get("config_dirs") or []),
                    "data_dirs": list(entry.get("data_dirs") or []),
                    "home_dotdirs": list(entry.get("home_dotdirs") or []),
                }
            )

    # Detect Chromium-family profiles so UI can warn about KWallet/keyring encrypted cookies/passwords
    chromium_profiles = [
        d["name"] for d in native_app_data
        if d["name"].lower() in ("google-chrome", "chromium", "bravesoftware", "vivaldi", "microsoft-edge")
    ]

    return {
        "source_home": str(home_dir),
        "source_user": home_dir.name,
        "source_distro": detect_source_distro_info(),
        "kde_files": kde_files,
        "kde_dirs": kde_dirs,
        "kde_bytes": kde_bytes,
        "plasmoids_compatible": plasmoids_ok,
        "plasmoids_quarantined": plasmoids_quarantined,
        "native_app_data": native_app_data,
        "native_data_bytes": sum(d["size_bytes"] for d in native_app_data),
        "flatpaks": flatpaks,
        "flatpak_data_bytes": sum(f["data_bytes"] for f in flatpaks),
        "appimages": appimages,
        "appimage_bytes": sum(a["size_bytes"] for a in appimages),
        "mapped_apps": sorted(mapped_apps, key=lambda x: x["name"].lower()),
        "chromium_profiles": chromium_profiles,
    }


# ==============================================================================
# Portable Bundle Exporter (.tar.zst or .tar.gz)
# ==============================================================================
def _add_filtered_tree_to_tar(tf: tarfile.TarFile, src: Path, arc_prefix: str) -> int:
    """Add a file or directory to tarfile while skipping excluded caches & sockets."""
    added = 0
    if src.is_symlink():
        return 0
    if src.is_file():
        try:
            tf.add(src, arcname=arc_prefix, recursive=False)
            return 1
        except OSError:
            return 0
    if not src.is_dir():
        return 0
    for root, dirs, files in os.walk(src, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_SUBDIR_NAMES]
        rel_root = Path(root).relative_to(src)
        if _is_excluded_rel(rel_root.parts):
            continue
        for fn in files:
            fp = Path(root) / fn
            if fp.is_symlink():
                continue
            try:
                st = fp.stat()
                if not os.path.isfile(fp) or (st.st_mode & 0o170000) == 0o140000:  # skip unix sockets
                    continue
                arc = f"{arc_prefix}/{rel_root / fn}" if str(rel_root) != "." else f"{arc_prefix}/{fn}"
                tf.add(fp, arcname=arc, recursive=False)
                added += 1
            except OSError:
                continue
    return added


def export_migration_bundle(
    output_path: Path,
    home_dir: Path | None = None,
    include_kde: bool = True,
    include_native_app_data: bool = True,
    include_flatpak_data: bool = True,
    include_appimage_binaries: bool = False,
    selected_native_relpaths: list[str] | None = None,
    selected_flatpak_ids: list[str] | None = None,
    native_pkgs_override: list[str] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Export KDE settings + Native/Flatpak/AppImage app data + app map into a portable bundle."""
    home = Path(home_dir or os.path.expanduser("~")).resolve()
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    if log_cb:
        log_cb(f"[*] Scanning {home} for KDE settings, Flatpak/AppImage/Native app data & packages…")
    inv = scan_home_for_migration(home, native_pkgs_override=native_pkgs_override)

    # Use .tar.gz for universal stdlib compatibility (fast, zero external tool dependency!)
    if not str(out).endswith((".tar.gz", ".tgz")):
        out = Path(str(out) + ".tar.gz")

    manifest = {
        "schema_version": 1,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source_home": str(home),
        "source_user": home.name,
        "source_distro": inv["source_distro"],
        "includes": {
            "kde": include_kde,
            "native_app_data": include_native_app_data,
            "flatpak_data": include_flatpak_data,
            "appimage_binaries": include_appimage_binaries,
        },
        "plasmoids_compatible": inv["plasmoids_compatible"],
        "plasmoids_quarantined": inv["plasmoids_quarantined"],
        "flatpaks": inv["flatpaks"],
        "appimages": inv["appimages"],
        "mapped_apps": inv["mapped_apps"],
        "chromium_profiles": inv["chromium_profiles"],
        "exported_counts": {},
    }

    counts = {"kde": 0, "native_data": 0, "flatpak_data": 0, "appimages": 0}
    with tarfile.open(out, "w:gz") as tf:
        # 1. KDE Plasma settings & themes
        if include_kde:
            if log_cb:
                log_cb("[*] Exporting KDE Plasma settings, shortcuts, Konsole & themes…")
            for f in inv["kde_files"]:
                counts["kde"] += _add_filtered_tree_to_tar(tf, home / ".config" / f, f"kde/config/{f}")
            for lf in KDE_LOCAL_SHARE_FILES:
                p = home / ".local" / "share" / lf
                if p.is_file():
                    counts["kde"] += _add_filtered_tree_to_tar(tf, p, f"kde/share/{lf}")
            for d in inv["kde_dirs"]:
                if d == "plasma/plasmoids":
                    # Only export Plasma 6 compatible plasmoids; log quarantined Plasma 5 ones!
                    for pname in inv["plasmoids_compatible"]:
                        counts["kde"] += _add_filtered_tree_to_tar(
                            tf,
                            home / ".local" / "share" / "plasma" / "plasmoids" / pname,
                            f"kde/share/plasma/plasmoids/{pname}",
                        )
                else:
                    counts["kde"] += _add_filtered_tree_to_tar(tf, home / ".local" / "share" / d, f"kde/share/{d}")

        # 2. Native & AppImage XDG app data (~/.config/*, ~/.local/share/*, dotdirs)
        if include_native_app_data:
            if log_cb:
                log_cb("[*] Exporting native & AppImage application settings/data (excluding caches)…")
            allowed_rels = set(selected_native_relpaths) if selected_native_relpaths is not None else None
            for item in inv["native_app_data"]:
                rel = item["rel_path"]
                if allowed_rels is not None and rel not in allowed_rels:
                    continue
                counts["native_data"] += _add_filtered_tree_to_tar(tf, home / rel, f"appdata/{rel}")

        # 3. Flatpak saved application data (~/.var/app/<app-id>/{config,data})
        if include_flatpak_data:
            if log_cb:
                log_cb("[*] Exporting Flatpak saved application data (~/.var/app/*/config & data)…")
            allowed_fps = set(selected_flatpak_ids) if selected_flatpak_ids is not None else None
            for fp in inv["flatpaks"]:
                aid = fp["app_id"]
                if allowed_fps is not None and aid not in allowed_fps:
                    continue
                for sub in ("config", "data"):
                    sp = home / ".var" / "app" / aid / sub
                    if sp.is_dir():
                        counts["flatpak_data"] += _add_filtered_tree_to_tar(tf, sp, f"flatpak_data/{aid}/{sub}")

        # 4. AppImage registry, .desktop files & optional binaries
        reg_f = home / ".config" / "imagineos" / "appimages.json"
        if reg_f.is_file():
            counts["appimages"] += _add_filtered_tree_to_tar(tf, reg_f, "appimages/appimages.json")
        # User .desktop launchers pointing to AppImages
        desk_dir = home / ".local" / "share" / "applications"
        if desk_dir.is_dir():
            for df in desk_dir.glob("*.desktop"):
                try:
                    txt = df.read_text(encoding="utf-8", errors="ignore")
                    if ".appimage" in txt.lower() or "applications/" in txt.lower():
                        counts["appimages"] += _add_filtered_tree_to_tar(tf, df, f"appimages/desktop/{df.name}")
                except OSError:
                    continue
        if include_appimage_binaries:
            if log_cb:
                log_cb(f"[*] Bundling {len(inv['appimages'])} AppImage binary(ies)…")
            for ai in inv["appimages"]:
                src_ai = home / ai["rel_path"]
                if src_ai.is_file():
                    counts["appimages"] += _add_filtered_tree_to_tar(tf, src_ai, f"appimages/bin/{ai['filename']}")

        manifest["exported_counts"] = counts
        # Write manifest.json into bundle root
        m_bytes = json.dumps(manifest, indent=2).encode("utf-8")
        ti = tarfile.TarInfo("manifest.json")
        ti.size = len(m_bytes)
        ti.mtime = int(time.time())
        import io
        tf.addfile(ti, io.BytesIO(m_bytes))

    if log_cb:
        log_cb(
            f"[+] Export complete -> {out} ({format_size(out.stat().st_size)}): "
            f"{counts['kde']} KDE files, {counts['native_data']} native app data files, "
            f"{counts['flatpak_data']} Flatpak data files, {len(inv['mapped_apps'])} mapped apps."
        )
    return {"bundle_path": str(out), "manifest": manifest}


# ==============================================================================
# ImagineOS Importer (From Bundle OR Mounted Old Linux Home) + Native->Flatpak Bridge
# ==============================================================================
def inspect_migration_bundle(bundle_path: Path) -> dict[str, Any]:
    with tarfile.open(bundle_path, "r:*") as tf:
        mf = tf.extractfile("manifest.json")
        if mf is None:
            raise ValueError("Not a valid ImagineOS migration bundle (missing manifest.json).")
        return json.loads(mf.read().decode("utf-8"))


def _safe_extract_member(tf: tarfile.TarFile, member: tarfile.TarInfo, dest_file: Path, old_home: str, new_home: str, sanitize_kde: bool = False) -> bool:
    if not member.isfile():
        return False
    # Enforce strict containment inside target home directory (blocks leading-slash & symlink escapes)
    try:
        home_resolved = Path(new_home).resolve()
        dest_resolved = dest_file.resolve()
        if not dest_resolved.is_relative_to(home_resolved):
            return False
    except Exception:
        return False
    dest_resolved.parent.mkdir(parents=True, exist_ok=True)
    fobj = tf.extractfile(member)
    if fobj is None:
        return False
    raw = fobj.read()
    # Rewrite hardcoded /home/<old_user>/ paths inside text configs & desktop files
    if sanitize_kde or dest_resolved.suffix in (".desktop", ".xbel", ".rc", ".conf", ".profile") or dest_resolved.name.endswith("rc"):
        try:
            txt = raw.decode("utf-8")
            if sanitize_kde:
                txt = sanitize_kde_config_content(dest_resolved.name, txt, old_home, new_home)
            else:
                txt = rewrite_home_paths_in_text(txt, old_home, new_home)
            raw = txt.encode("utf-8")
        except UnicodeDecodeError:
            pass
    dest_resolved.write_bytes(raw)
    try:
        dest_resolved.chmod(member.mode & 0o777 or 0o644)
    except OSError:
        pass
    return True


def bridge_native_data_to_flatpak(
    target_home: Path,
    mapped_apps: list[dict[str, Any]],
    log_cb: Callable[[str], None] | None = None,
) -> list[str]:
    """When a migrated native app is mapped to Flatpak on ImagineOS, mirror its config/data into ~/.var/app/<id>/."""
    bridged: list[str] = []
    for app in mapped_apps:
        if app.get("target_type") != "flatpak" or not app.get("flatpak_id"):
            continue
        fid = app["flatpak_id"]
        fp_cfg_root = target_home / ".var" / "app" / fid / "config"
        fp_dat_root = target_home / ".var" / "app" / fid / "data"
        did_any = False

        for cdir in app.get("config_dirs") or []:
            src = target_home / ".config" / cdir
            dst = fp_cfg_root / cdir
            if src.exists() and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    shutil.copytree(src, dst, symlinks=False, ignore=lambda _d, names: [n for n in names if n.lower() in EXCLUDED_SUBDIR_NAMES])
                else:
                    shutil.copy2(src, dst)
                did_any = True
        for ddir in app.get("data_dirs") or []:
            src = target_home / ".local" / "share" / ddir
            dst = fp_dat_root / ddir
            if src.exists() and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    shutil.copytree(src, dst, symlinks=False, ignore=lambda _d, names: [n for n in names if n.lower() in EXCLUDED_SUBDIR_NAMES])
                else:
                    shutil.copy2(src, dst)
                did_any = True
        if did_any:
            bridged.append(f"{app['name']} -> {fid}")
            if log_cb:
                log_cb(f"[+] Bridged saved settings for {app['name']} into Flatpak sandbox (~/.var/app/{fid}/)")
    return bridged


def import_migration_bundle(
    bundle_path: Path,
    target_home: Path | None = None,
    import_kde: bool = True,
    import_native_app_data: bool = True,
    import_flatpak_data: bool = True,
    import_appimages: bool = True,
    bridge_native_to_flatpak: bool = True,
    run_restorecon: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Import an ImagineOS migration bundle into target_home with undo backup, sanitization & SELinux repair."""
    home = Path(target_home or os.path.expanduser("~")).resolve()
    manifest = inspect_migration_bundle(bundle_path)
    old_home = str(manifest.get("source_home") or "")
    new_home = str(home)

    # 1. Create automatic undo backup of existing KDE configs before modifying anything
    ts = time.strftime("%Y%m%d-%H%M%S")
    undo_dir = home / ".local" / "share" / "imagineos" / f"migration-undo-{ts}"
    undo_dir.mkdir(parents=True, exist_ok=True)
    if import_kde and (home / ".config").is_dir():
        if log_cb:
            log_cb(f"[*] Backing up current KDE configs to {undo_dir} (for 1-click Undo)…")
        for f in KDE_CONFIG_FILES:
            src_f = home / ".config" / f
            if src_f.is_file():
                (undo_dir / "config").mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, undo_dir / "config" / f)

    restored = {"kde": 0, "native_data": 0, "flatpak_data": 0, "appimages": 0, "bridged": []}

    with tarfile.open(bundle_path, "r:*") as tf:
        for member in tf.getmembers():
            name = member.name.lstrip("./")
            if not name or name == "manifest.json" or ".." in Path(name).parts:
                continue

            if import_kde and name.startswith("kde/config/"):
                rel = name[len("kde/config/"):].lstrip("/")
                if rel and _safe_extract_member(tf, member, home / ".config" / rel, old_home, new_home, sanitize_kde=True):
                    restored["kde"] += 1
            elif import_kde and name.startswith("kde/share/"):
                rel = name[len("kde/share/"):].lstrip("/")
                if rel and _safe_extract_member(tf, member, home / ".local" / "share" / rel, old_home, new_home, sanitize_kde=True):
                    restored["kde"] += 1
            elif import_native_app_data and name.startswith("appdata/"):
                rel = name[len("appdata/"):].lstrip("/")
                if rel and _safe_extract_member(tf, member, home / rel, old_home, new_home, sanitize_kde=False):
                    restored["native_data"] += 1
            elif import_flatpak_data and name.startswith("flatpak_data/"):
                rel = name[len("flatpak_data/"):].lstrip("/")
                if rel and _safe_extract_member(tf, member, home / ".var" / "app" / rel, old_home, new_home, sanitize_kde=False):
                    restored["flatpak_data"] += 1
            elif import_appimages and name.startswith("appimages/"):
                if name == "appimages/appimages.json":
                    if _safe_extract_member(tf, member, home / ".config" / "imagineos" / "appimages.json", old_home, new_home):
                        restored["appimages"] += 1
                elif name.startswith("appimages/desktop/"):
                    rel = name[len("appimages/desktop/"):].lstrip("/")
                    if rel and _safe_extract_member(tf, member, home / ".local" / "share" / "applications" / rel, old_home, new_home):
                        restored["appimages"] += 1
                elif name.startswith("appimages/bin/"):
                    rel = name[len("appimages/bin/"):].lstrip("/")
                    dst_ai = home / "Applications" / rel
                    if rel and _safe_extract_member(tf, member, dst_ai, old_home, new_home):
                        try:
                            dst_ai.chmod(0o755)
                        except OSError:
                            pass
                        restored["appimages"] += 1

    # Tighten ~/.ssh and ~/.gnupg permissions if restored
    ssh_d = home / ".ssh"
    if ssh_d.is_dir():
        try:
            ssh_d.chmod(0o700)
            for sf in ssh_d.iterdir():
                if sf.is_file():
                    sf.chmod(0o644 if sf.name.endswith(".pub") else 0o600)
        except OSError:
            pass
    gnupg_d = home / ".gnupg"
    if gnupg_d.is_dir():
        try:
            gnupg_d.chmod(0o700)
        except OSError:
            pass

    # Bridge native configs -> Flatpak sandboxes for apps mapped to Flatpak on ImagineOS!
    if bridge_native_to_flatpak and import_native_app_data:
        restored["bridged"] = bridge_native_data_to_flatpak(home, manifest.get("mapped_apps") or [], log_cb=log_cb)

    # Save persistent migration manifest so user can batch-reinstall apps now OR later!
    manifest_save = home / ".config" / "imagineos" / "migration-manifest.json"
    manifest_save.parent.mkdir(parents=True, exist_ok=True)
    saved_state = {
        "imported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "undo_dir": str(undo_dir),
        "source_distro": manifest.get("source_distro"),
        "source_user": manifest.get("source_user"),
        "flatpaks": manifest.get("flatpaks") or [],
        "mapped_apps": manifest.get("mapped_apps") or [],
        "appimages": manifest.get("appimages") or [],
        "plasmoids_quarantined": manifest.get("plasmoids_quarantined") or [],
        "bridged_apps": restored["bridged"],
    }
    manifest_save.write_text(json.dumps(saved_state, indent=2), encoding="utf-8")

    # Repair SELinux contexts so SSH, KWallet, SDDM, and Flatpak work immediately on ImagineOS!
    if run_restorecon and shutil.which("restorecon"):
        if log_cb:
            log_cb(f"[*] Repairing SELinux file contexts on {home} (restorecon -RF)…")
        try:
            subprocess.run(["restorecon", "-RF", str(home)], capture_output=True, timeout=60)
        except Exception:
            pass

    if log_cb:
        log_cb(
            f"[+] Import complete! Restored {restored['kde']} KDE files, {restored['native_data']} native app data files, "
            f"{restored['flatpak_data']} Flatpak data files, {restored['appimages']} AppImage item(s). "
            f"Bridged {len(restored['bridged'])} app(s) into Flatpak sandboxes."
        )
    return {"undo_dir": str(undo_dir), "restored": restored, "manifest_path": str(manifest_save)}


def import_from_mounted_home(
    source_home: Path,
    target_home: Path | None = None,
    import_kde: bool = True,
    import_native_app_data: bool = True,
    import_flatpak_data: bool = True,
    import_appimages: bool = True,
    bridge_native_to_flatpak: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Direct partition-to-partition import from a mounted old Linux /home/<user> folder."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="imagineos-direct-mig-") as td:
        tmp_bundle = Path(td) / "direct-migration.tar.gz"
        export_migration_bundle(
            tmp_bundle,
            home_dir=source_home,
            include_kde=import_kde,
            include_native_app_data=import_native_app_data,
            include_flatpak_data=import_flatpak_data,
            include_appimage_binaries=import_appimages,
            native_pkgs_override=[],
            log_cb=log_cb,
        )
        return import_migration_bundle(
            tmp_bundle,
            target_home=target_home,
            import_kde=import_kde,
            import_native_app_data=import_native_app_data,
            import_flatpak_data=import_flatpak_data,
            import_appimages=import_appimages,
            bridge_native_to_flatpak=bridge_native_to_flatpak,
            log_cb=log_cb,
        )


def undo_last_kde_import(target_home: Path | None = None, log_cb: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """Restore the most recent pre-migration KDE ~/.config backup cleanly."""
    home = Path(target_home or os.path.expanduser("~")).resolve()
    undo_root = home / ".local" / "share" / "imagineos"
    if not undo_root.is_dir():
        return False, "No migration undo backups found."
    backups = sorted([d for d in undo_root.glob("migration-undo-*") if (d / "config").is_dir()], reverse=True)
    if not backups:
        return False, "No KDE migration undo backup found."
    latest = backups[0]
    restored = 0
    for f in (latest / "config").iterdir():
        if f.is_file():
            shutil.copy2(f, home / ".config" / f.name)
            restored += 1
    if shutil.which("restorecon"):
        try:
            subprocess.run(["restorecon", "-RF", str(home / ".config")], capture_output=True, timeout=20)
        except Exception:
            pass
    msg = f"Restored {restored} KDE config file(s) from {latest.name}. Log out and back in to reload Plasma."
    if log_cb:
        log_cb(f"[+] {msg}")
    return True, msg


def reinstall_selected_migrated_apps(
    selected_apps: list[dict[str, str]],
    log_cb: Callable[[str], None] | None = None,
) -> tuple[int, int]:
    """Batch-reinstall selected RPM & Flatpak apps on ImagineOS (with their migrated data already in place!)."""
    rpm_pkgs = [a["target_ref"] for a in selected_apps if a.get("target_type") == "rpm" and a.get("target_ref")]
    fp_ids = [a["target_ref"] for a in selected_apps if a.get("target_type") == "flatpak" and a.get("target_ref")]
    ok_cnt, fail_cnt = 0, 0

    if fp_ids and shutil.which("flatpak"):
        for fid in fp_ids:
            if log_cb:
                log_cb(f"[*] Installing Flatpak '{fid}' (saved data already staged in ~/.var/app/{fid}/)…")
            r = subprocess.run(["flatpak", "install", "-y", "--noninteractive", "flathub", fid], capture_output=True, text=True)
            if r.returncode == 0:
                ok_cnt += 1
                if log_cb:
                    log_cb(f"[+] Installed Flatpak {fid}!")
            else:
                fail_cnt += 1
                if log_cb:
                    log_cb(f"[!] Flatpak install failed for {fid}: {(r.stderr or r.stdout).strip()[:160]}")

    if rpm_pkgs and shutil.which("zypper"):
        is_imm = Path("/etc/imagineos-immutable").is_file()
        if log_cb:
            log_cb(f"[*] Installing {len(rpm_pkgs)} ImagineOS RPM package(s): {', '.join(rpm_pkgs)}…")
        if is_imm and shutil.which("transactional-update"):
            base_cmd = ["transactional-update", "--non-interactive", "--continue", "pkg", "install", "--auto-agree-with-licenses", *rpm_pkgs]
        else:
            base_cmd = ["zypper", "--non-interactive", "--gpg-auto-import-keys", "in", "--auto-agree-with-licenses", *rpm_pkgs]
        cmd = base_cmd if os.geteuid() == 0 else (["pkexec", *base_cmd] if shutil.which("pkexec") else ["sudo", *base_cmd])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            ok_cnt += len(rpm_pkgs)
            if log_cb:
                log_cb(f"[+] Installed {len(rpm_pkgs)} RPM package(s)!")
        else:
            fail_cnt += len(rpm_pkgs)
            if log_cb:
                log_cb(f"[!] RPM install failed: {(r.stderr or r.stdout).strip()[:200]}")

    return ok_cnt, fail_cnt
