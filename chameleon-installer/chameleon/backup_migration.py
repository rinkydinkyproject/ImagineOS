"""Cross-Machine Application & Data Backup, Migration & Import Engine for Chameleon Installer.

Exports a portable, SHA-256-verified `.tar.gz` migration bundle containing:
  - Inventory of Flatpaks (+ remotes & optional `~/.var/app/<id>` app data)
  - Tracked AppImages (+ update/GitHub repo metadata & optional `.AppImage` binaries)
  - Chameleon PWAs (+ URL, backend Helium/LibreWolf, category & optional isolated profiles)
  - Nix packages (`nix profile` / `nix-env`) + enabled 3rd-party Nix flake sources
  - Snap packages (+ `--classic` metadata)
  - Explicitly installed Native & Community packages (automatically filtered to exclude
    hardware drivers, kernels, firmware & base libraries so moving to new hardware is safe)
  - Optional user app configs (`~/.config/<app>`) & Chameleon settings

And restores selectively on any target computer (same distro OR cross-distro, mutable OR
immutable, same CPU arch OR cross-arch with automatic arch-mismatch protection).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .models import (
    CONFIG_DIR,
    AppItem,
    detect_distro_family,
    detect_immutable_environment,
    get_distro_info,
    get_system_arch,
    load_config,
)

BUNDLE_SCHEMA_VERSION = 1

# Exclude bulky caches, game libraries, and sensitive OS vaults from app data/config backups
EXCLUDED_DIR_NAMES = {
    "cache",
    "caches",
    "code cache",
    "gpucache",
    "dawncache",
    "shadercache",
    "grshadercache",
    "crash reports",
    "crashpad",
    "trash",
    ".trash",
    "steamapps",
    "compatdata",
    "shadercache",
    "kwalletd",
    "keyrings",
    "gnupg",
    ".gnupg",
    ".ssh",
    "gvfs",
    "mesa_shader_cache",
    "nvidia",
    "vulkan",
    "blobs_storage",
    "service worker",
}

SENSITIVE_CONFIG_DIRS = {
    "kwalletd",
    "keyrings",
    "pulse",
    "pipewire",
    "dconf",
    "systemd",
    "menus",
    "session",
    "autostart",
    "kde.org",
    "Trolltech.conf",
}

# Hardware-specific / base-OS package prefixes that should NEVER be blindly migrated to a different PC
HARDWARE_BASE_PATTERNS = (
    r"^kernel[-_]",
    r"^linux($|[-_])",
    r"^nvidia",
    r"^cuda",
    r"^broadcom",
    r"^wl-kmp",
    r"^bcm",
    r"^amd-?ucode",
    r"^intel-?ucode",
    r"^ucode-",
    r"^grub2?",
    r"^dracut",
    r"^mkinitcpio",
    r"^initramfs",
    r"^systemd",
    r"^glibc",
    r"^gcc-?libs",
    r"^mesa",
    r"^vulkan-",
    r"^xf86-",
    r"^xorg-",
    r"^wayland",
    r"^pipewire",
    r"^wireplumber",
    r"^firmware",
    r"^linux-firmware",
    r"^sof-firmware",
    r"^base($|-)",
    r"^patterns-",
    r"^openSUSE-",
    r"^suse-",
    r"^cachyos-kernel",
    r"^zypper",
    r"^pacman",
    r"^dpkg",
    r"^apt($|-)",
    r"^dnf",
    r"^rpm($|-)",
    r"^snapper",
    r"^transactional-update",
    r"^lib(?!reoffice|rewolf|recad|resprite)[a-z0-9]",
    r".*-devel$",
    r".*-dev$",
    r".*-debuginfo$",
    r".*-debugsource$",
    r".*-headers$",
    r".*-kmp-",
)
_HW_REGEXES = [re.compile(p, re.IGNORECASE) for p in HARDWARE_BASE_PATTERNS]

# Common cross-distro native package name map (canonical -> {family: pkg_name})
CROSS_DISTRO_PKG_MAP: dict[str, dict[str, str]] = {
    "fd": {"arch": "fd", "opensuse": "fd", "fedora": "fd-find", "debian": "fd-find"},
    "bat": {"arch": "bat", "opensuse": "bat", "fedora": "bat", "debian": "bat"},
    "ripgrep": {"arch": "ripgrep", "opensuse": "ripgrep", "fedora": "ripgrep", "debian": "ripgrep"},
    "firefox": {"arch": "firefox", "opensuse": "MozillaFirefox", "fedora": "firefox", "debian": "firefox"},
    "chromium": {"arch": "chromium", "opensuse": "chromium", "fedora": "chromium", "debian": "chromium"},
    "libreoffice": {"arch": "libreoffice-fresh", "opensuse": "libreoffice", "fedora": "libreoffice", "debian": "libreoffice"},
    "gimp": {"arch": "gimp", "opensuse": "gimp", "fedora": "gimp", "debian": "gimp"},
    "blender": {"arch": "blender", "opensuse": "blender", "fedora": "blender", "debian": "blender"},
    "inkscape": {"arch": "inkscape", "opensuse": "inkscape", "fedora": "inkscape", "debian": "inkscape"},
    "krita": {"arch": "krita", "opensuse": "krita", "fedora": "krita", "debian": "krita"},
    "kdenlive": {"arch": "kdenlive", "opensuse": "kdenlive", "fedora": "kdenlive", "debian": "kdenlive"},
    "obs-studio": {"arch": "obs-studio", "opensuse": "obs-studio", "fedora": "obs-studio", "debian": "obs-studio"},
    "vlc": {"arch": "vlc", "opensuse": "vlc", "fedora": "vlc", "debian": "vlc"},
    "mpv": {"arch": "mpv", "opensuse": "mpv", "fedora": "mpv", "debian": "mpv"},
    "steam": {"arch": "steam", "opensuse": "steam", "fedora": "steam", "debian": "steam-installer"},
    "lutris": {"arch": "lutris", "opensuse": "lutris", "fedora": "lutris", "debian": "lutris"},
    "fastfetch": {"arch": "fastfetch", "opensuse": "fastfetch", "fedora": "fastfetch", "debian": "fastfetch"},
    "neovim": {"arch": "neovim", "opensuse": "neovim", "fedora": "neovim", "debian": "neovim"},
    "htop": {"arch": "htop", "opensuse": "htop", "fedora": "htop", "debian": "htop"},
    "btop": {"arch": "btop", "opensuse": "btop", "fedora": "btop", "debian": "btop"},
    "git": {"arch": "git", "opensuse": "git", "fedora": "git", "debian": "git"},
    "tmux": {"arch": "tmux", "opensuse": "tmux", "fedora": "tmux", "debian": "tmux"},
    "zsh": {"arch": "zsh", "opensuse": "zsh", "fedora": "zsh", "debian": "zsh"},
    "fish": {"arch": "fish", "opensuse": "fish", "fedora": "fish", "debian": "fish"},
    "podman": {"arch": "podman", "opensuse": "podman", "fedora": "podman", "debian": "podman"},
    "distrobox": {"arch": "distrobox", "opensuse": "distrobox", "fedora": "distrobox", "debian": "distrobox"},
    "thunderbird": {"arch": "thunderbird", "opensuse": "MozillaThunderbird", "fedora": "thunderbird", "debian": "thunderbird"},
    "audacity": {"arch": "audacity", "opensuse": "audacity", "fedora": "audacity", "debian": "audacity"},
    "handbrake": {"arch": "handbrake", "opensuse": "handbrake-gtk", "fedora": "HandBrake-gui", "debian": "handbrake"},
}

# Standard user-facing caveats shown in GUI, TUI, CLI, and bundle README
MIGRATION_CAVEATS: list[tuple[str, str]] = [
    (
        "Cross-Distro Native Package Names",
        "Native packages (RPM / Pacman / APT / DNF) vary in naming across distros. Same-distro migrations "
        "restore natively; cross-distro migrations automatically map common apps and list any unmatched "
        "packages for quick review in Chameleon Search.",
    ),
    (
        "Hardware Drivers & Kernels Excluded Automatically",
        "GPU drivers (NVIDIA/CUDA), Wi-Fi drivers (Broadcom), kernels, firmware, and base libraries are "
        "filtered out automatically so migrating from one hardware platform to another will not break boot or graphics.",
    ),
    (
        "CPU Architecture Mismatch (x86_64 vs ARM64)",
        "Bundled .AppImage binaries are CPU-architecture-specific. When importing onto a different CPU "
        "architecture, Chameleon skips incompatible binaries and re-downloads the matching architecture from "
        "each AppImage's tracked GitHub repository whenever available.",
    ),
    (
        "Browser / PWA Logins & Keyring Encryption",
        "Saved passwords, cookies, and web login sessions in Helium/LibreWolf PWAs or browsers are encrypted "
        "by the source machine's keyring/machine-id. Bookmarks, extensions, and settings transfer cleanly, "
        "but you will usually need to sign back into your web accounts on the new computer.",
    ),
    (
        "Caches, Large Game Libraries & Key Vaults Excluded",
        "Browser/Flatpak caches, GPU shader caches, Steam/Lutris game libraries, SSH keys, GPG keyrings, "
        "and KWallet/GNOME Keyring vaults are excluded by default to keep backups portable and secure.",
    ),
    (
        "Immutable OS Targets",
        "On immutable systems (ImagineOS Immutable, MicroOS/Aeon, Silverblue/Bazzite, SteamOS, NixOS), "
        "Flatpaks, AppImages, PWAs, Nix profiles, and user configs restore immediately — while any native "
        "OS package overlays require a reboot to activate the new snapshot.",
    ),
    (
        "Keep Backup Bundles Private",
        "If you include app configs, Flatpak data, or PWA profiles, your backup archive contains personal "
        "app settings and history. Bundles are saved with 0600 permissions — transfer and store them securely.",
    ),
]


@dataclass
class BackupOptions:
    include_flatpaks: bool = True
    include_flatpak_data: bool = True
    include_appimages: bool = True
    include_appimage_binaries: bool = True
    include_pwas: bool = True
    include_pwa_profiles: bool = True
    include_nix: bool = True
    include_snaps: bool = True
    include_native: bool = True
    include_app_configs: bool = False
    include_chameleon_settings: bool = True


@dataclass
class ImportOptions:
    restore_flatpaks: bool = True
    restore_flatpak_data: bool = True
    restore_appimages: bool = True
    restore_pwas: bool = True
    restore_pwa_profiles: bool = True
    restore_nix: bool = True
    restore_snaps: bool = True
    restore_native: bool = True
    restore_app_configs: bool = False
    restore_chameleon_settings: bool = True
    dry_run: bool = False


@dataclass
class MigrationReport:
    ok: bool
    summary: str
    installed: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unmapped_native: list[str] = field(default_factory=list)
    reboot_recommended: bool = False
    notes: list[str] = field(default_factory=list)


def is_hardware_or_base_pkg(name: str) -> bool:
    """Return True if a native package is hardware-specific or a core OS/library package."""
    n = (name or "").strip()
    if not n:
        return True
    return any(rx.search(n) for rx in _HW_REGEXES)


def map_native_package_for_target(pkg: str, src_family: str, dst_family: str) -> str | None:
    """Map a native package name from `src_family` to `dst_family` (or return unchanged if same family)."""
    p = (pkg or "").strip()
    if not p or is_hardware_or_base_pkg(p):
        return None
    if src_family == dst_family:
        return p
    low = p.lower()
    for canon, fam_map in CROSS_DISTRO_PKG_MAP.items():
        if low == canon or low in {v.lower() for v in fam_map.values()}:
            return fam_map.get(dst_family, canon)
    return p


def _dir_size_filtered(root: Path, max_bytes: int = 2 * 1024 * 1024 * 1024) -> int:
    total = 0
    if not root.exists():
        return 0
    if root.is_file():
        try:
            return root.stat().st_size
        except OSError:
            return 0
    for cur_root, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_DIR_NAMES]
        for fn in files:
            fp = os.path.join(cur_root, fn)
            try:
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
                    if total >= max_bytes:
                        return total
            except OSError:
                pass
    return total


def _list_explicit_native_packages(family: str) -> tuple[list[str], list[str]]:
    """Return (native_pkgs, community_pkgs) filtered to exclude hardware drivers & core OS libs."""
    native: list[str] = []
    community: list[str] = []
    try:
        if family == "arch" and shutil.which("pacman"):
            r_nat = subprocess.run(["pacman", "-Qqen"], capture_output=True, text=True, timeout=15)
            if r_nat.returncode == 0:
                native = [ln.strip() for ln in r_nat.stdout.splitlines() if ln.strip() and not is_hardware_or_base_pkg(ln.strip())]
            r_com = subprocess.run(["pacman", "-Qqem"], capture_output=True, text=True, timeout=15)
            if r_com.returncode == 0:
                community = [ln.strip() for ln in r_com.stdout.splitlines() if ln.strip() and not is_hardware_or_base_pkg(ln.strip())]
        elif family == "opensuse" and shutil.which("rpm"):
            # Prefer user-installed / desktop applications from /usr/share/applications -> owning RPMs
            desk_pkgs: set[str] = set()
            desk_files = [str(p) for p in Path("/usr/share/applications").glob("*.desktop") if p.is_file()][:250]
            if desk_files:
                r = subprocess.run(["rpm", "-qf", "--qf", "%{NAME}\n", *desk_files], capture_output=True, text=True, timeout=20)
                for ln in (r.stdout or "").splitlines():
                    nm = ln.strip()
                    if nm and "not owned" not in nm.lower() and not is_hardware_or_base_pkg(nm):
                        desk_pkgs.add(nm)
            native = sorted(desk_pkgs)
        elif family == "debian" and shutil.which("apt-mark"):
            r = subprocess.run(["apt-mark", "showmanual"], capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                native = sorted({ln.strip() for ln in r.stdout.splitlines() if ln.strip() and not is_hardware_or_base_pkg(ln.strip())})
        elif family == "fedora" and shutil.which("dnf"):
            r = subprocess.run(["dnf", "repoquery", "--userinstalled", "--qf", "%{name}"], capture_output=True, text=True, timeout=25)
            if r.returncode == 0:
                native = sorted({ln.strip() for ln in r.stdout.splitlines() if ln.strip() and not is_hardware_or_base_pkg(ln.strip())})
        elif family == "gentoo" and Path("/var/lib/portage/world").is_file():
            world = Path("/var/lib/portage/world").read_text(encoding="utf-8", errors="ignore")
            native = sorted({ln.strip() for ln in world.splitlines() if ln.strip() and not is_hardware_or_base_pkg(ln.strip())})
    except Exception:
        pass
    return native, community


def collect_migration_inventory(
    home_dir: Path | None = None,
    skip_system_probes: bool = False,
) -> dict[str, Any]:
    """Scan this computer for all migrateable apps, packages, PWAs, Nix, Snaps, and user data."""
    home = home_dir or Path.home()
    distro = get_distro_info()
    imm = detect_immutable_environment()

    flatpaks: list[dict[str, Any]] = []
    flatpak_remotes: list[dict[str, Any]] = []
    appimages: list[dict[str, Any]] = []
    pwas: list[dict[str, Any]] = []
    nix_pkgs: list[dict[str, Any]] = []
    nix_sources: list[str] = []
    snaps: list[dict[str, Any]] = []
    native_pkgs: list[str] = []
    community_pkgs: list[str] = []

    if not skip_system_probes:
        try:
            from .backends import list_flatpak_remotes, list_installed_appimages, list_installed_flatpaks

            flatpak_remotes = list_flatpak_remotes()
            for it in list_installed_flatpaks():
                app_id = it.install_ref or ""
                if not app_id:
                    continue
                data_dir = home / ".var" / "app" / app_id
                flatpaks.append(
                    {
                        "id": app_id,
                        "name": it.name,
                        "version": it.version,
                        "remote": it.repo_or_remote or "flathub",
                        "scope": str(it.extra.get("scope") or "system"),
                        "data_bytes": _dir_size_filtered(data_dir) if data_dir.is_dir() else 0,
                    }
                )
            for it in list_installed_appimages():
                fpath = str(it.extra.get("path") or it.install_ref or "")
                fp = Path(fpath) if fpath else None
                size_b = fp.stat().st_size if (fp and fp.is_file()) else 0
                appimages.append(
                    {
                        "name": it.name,
                        "path": fpath,
                        "filename": fp.name if fp else "",
                        "repo": str(it.extra.get("repo") or it.repo_or_remote or ""),
                        "version": it.version,
                        "size_bytes": size_b,
                    }
                )
        except Exception:
            pass

        try:
            from .pwa_backend import list_installed_pwas

            for rec in list_installed_pwas():
                prof_p = Path(str(rec.get("profile_dir") or ""))
                pwas.append(
                    {
                        "slug": str(rec.get("slug") or ""),
                        "name": str(rec.get("name") or ""),
                        "url": str(rec.get("url") or ""),
                        "backend": str(rec.get("backend") or "helium"),
                        "category": str(rec.get("category") or "work"),
                        "icon_url": str(rec.get("icon_url") or ""),
                        "profile_dir": str(prof_p) if prof_p.is_dir() else "",
                        "profile_bytes": _dir_size_filtered(prof_p) if prof_p.is_dir() else 0,
                    }
                )
        except Exception:
            pass

        try:
            from .nix_backend import detect_nix_status, list_installed_nix
            from .repo_catalog import load_enabled_nix_sources

            nix_sources = sorted(load_enabled_nix_sources())
            if detect_nix_status().get("installed"):
                for it in list_installed_nix():
                    nix_pkgs.append(
                        {
                            "name": it.name,
                            "install_ref": it.install_ref,
                            "version": it.version,
                        }
                    )
        except Exception:
            pass

        try:
            from .snap_backend import detect_snap_status, list_installed_snaps

            if detect_snap_status().get("installed"):
                for it in list_installed_snaps():
                    snaps.append(
                        {
                            "name": it.install_ref or it.name,
                            "version": it.version,
                            "classic": bool(it.extra.get("classic", False)),
                        }
                    )
        except Exception:
            pass

        native_pkgs, community_pkgs = _list_explicit_native_packages(distro["family"])

    # Scan candidate user app config directories in ~/.config (non-sensitive, non-cache)
    cfg_root = home / ".config"
    app_configs: list[dict[str, Any]] = []
    if cfg_root.is_dir():
        for entry in sorted(cfg_root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            if entry.name in SENSITIVE_CONFIG_DIRS or entry.name.lower() in EXCLUDED_DIR_NAMES:
                continue
            sz = _dir_size_filtered(entry, max_bytes=256 * 1024 * 1024)
            if 0 < sz < 256 * 1024 * 1024:
                app_configs.append({"name": entry.name, "path": str(entry), "size_bytes": sz})

    return {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "chameleon_version": __version__,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_host": platform.node() or "linux",
        "source_distro": distro["pretty_name"],
        "source_family": distro["family"],
        "source_arch": get_system_arch(),
        "source_immutable": bool(imm["is_immutable"]),
        "source_immutable_label": str(imm["label"]),
        "flatpak_remotes": flatpak_remotes,
        "flatpaks": flatpaks,
        "appimages": appimages,
        "pwas": pwas,
        "nix_sources": nix_sources,
        "nix_packages": nix_pkgs,
        "snaps": snaps,
        "native_packages": native_pkgs,
        "community_packages": community_pkgs,
        "app_configs": app_configs,
    }


def _add_bytes_to_tar(tf: tarfile.TarFile, arcname: str, data: bytes, checksums: dict[str, str]) -> None:
    checksums[arcname] = hashlib.sha256(data).hexdigest()
    ti = tarfile.TarInfo(name=arcname)
    ti.size = len(data)
    ti.mtime = int(time.time())
    ti.mode = 0o644
    tf.addfile(ti, io.BytesIO(data))


def _add_dir_to_tar(
    tf: tarfile.TarFile,
    src_dir: Path,
    arc_prefix: str,
    checksums: dict[str, str],
    max_file_bytes: int = 512 * 1024 * 1024,
) -> int:
    added = 0
    if not src_dir.is_dir():
        return 0
    for cur_root, dirs, files in os.walk(src_dir):
        dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDED_DIR_NAMES)
        for fn in sorted(files):
            fp = Path(cur_root) / fn
            try:
                if fp.is_symlink() or not fp.is_file():
                    continue
                sz = fp.stat().st_size
                if sz > max_file_bytes:
                    continue
                rel = fp.relative_to(src_dir).as_posix()
                arcname = f"{arc_prefix}/{rel}"
                h = hashlib.sha256()
                with open(fp, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                checksums[arcname] = h.hexdigest()
                tf.add(str(fp), arcname=arcname, recursive=False)
                added += 1
            except OSError:
                continue
    return added


def _build_bundle_readme(manifest: dict[str, Any]) -> str:
    lines = [
        "======================================================================",
        f" Chameleon Installer — Cross-Machine Migration Bundle (v{manifest.get('chameleon_version', '')})",
        "======================================================================",
        f"Created       : {manifest.get('created_at', '')}",
        f"Source Host   : {manifest.get('source_host', '')}",
        f"Source Distro : {manifest.get('source_distro', '')} ({manifest.get('source_family', '')} / {manifest.get('source_arch', '')})",
        "",
        "Inventory Summary:",
        f"  - Flatpaks          : {len(manifest.get('flatpaks', []))}",
        f"  - AppImages         : {len(manifest.get('appimages', []))}",
        f"  - Web Apps (PWAs)   : {len(manifest.get('pwas', []))}",
        f"  - Nix Packages      : {len(manifest.get('nix_packages', []))}",
        f"  - Snap Packages     : {len(manifest.get('snaps', []))}",
        f"  - Native Packages   : {len(manifest.get('native_packages', []))}",
        f"  - Community/AUR     : {len(manifest.get('community_packages', []))}",
        "",
        "How to Import on Your New Computer:",
        "  GUI : Open Chameleon Installer -> Backup & Migrate -> Import / Restore Bundle",
        "  CLI : chameleon-installer --import <this-bundle.tar.gz>",
        "        (or: imos import <this-bundle.tar.gz>)",
        "",
        "Important Migration Caveats:",
    ]
    for title, desc in MIGRATION_CAVEATS:
        lines.append(f"  * {title}: {desc}")
    return "\n".join(lines) + "\n"


def export_migration_bundle(
    output_path: Path,
    inventory: dict[str, Any] | None = None,
    options: BackupOptions | None = None,
    home_dir: Path | None = None,
    config_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Create a portable SHA-256-verified `.tar.gz` migration bundle at `output_path`."""
    opts = options or BackupOptions()
    home = home_dir or Path.home()
    cfg_dir = config_dir or CONFIG_DIR

    def _log(m: str) -> None:
        if log_cb:
            log_cb(m)

    if pct_cb:
        pct_cb(5)
    inv = dict(inventory) if inventory is not None else collect_migration_inventory(home_dir=home)
    manifest = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "chameleon_version": __version__,
        "created_at": inv.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_host": inv.get("source_host", platform.node() or "linux"),
        "source_distro": inv.get("source_distro", ""),
        "source_family": inv.get("source_family", detect_distro_family()),
        "source_arch": inv.get("source_arch", get_system_arch()),
        "source_immutable": bool(inv.get("source_immutable", False)),
        "source_immutable_label": str(inv.get("source_immutable_label", "")),
        "options": {
            "include_flatpaks": opts.include_flatpaks,
            "include_flatpak_data": opts.include_flatpak_data,
            "include_appimages": opts.include_appimages,
            "include_appimage_binaries": opts.include_appimage_binaries,
            "include_pwas": opts.include_pwas,
            "include_pwa_profiles": opts.include_pwa_profiles,
            "include_nix": opts.include_nix,
            "include_snaps": opts.include_snaps,
            "include_native": opts.include_native,
            "include_app_configs": opts.include_app_configs,
            "include_chameleon_settings": opts.include_chameleon_settings,
        },
        "flatpak_remotes": inv.get("flatpak_remotes", []) if opts.include_flatpaks else [],
        "flatpaks": inv.get("flatpaks", []) if opts.include_flatpaks else [],
        "appimages": inv.get("appimages", []) if opts.include_appimages else [],
        "pwas": inv.get("pwas", []) if opts.include_pwas else [],
        "nix_sources": inv.get("nix_sources", []) if opts.include_nix else [],
        "nix_packages": inv.get("nix_packages", []) if opts.include_nix else [],
        "snaps": inv.get("snaps", []) if opts.include_snaps else [],
        "native_packages": inv.get("native_packages", []) if opts.include_native else [],
        "community_packages": inv.get("community_packages", []) if opts.include_native else [],
        "app_configs": inv.get("app_configs", []) if opts.include_app_configs else [],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.parent / f".{output_path.name}.tmp.{os.getpid()}"
    checksums: dict[str, str] = {}
    bundled_counts = {
        "flatpak_data_files": 0,
        "appimage_binaries": 0,
        "pwa_profile_files": 0,
        "config_files": 0,
    }

    try:
        old_umask = os.umask(0o177)
        try:
            with tarfile.open(tmp_out, "w:gz") as tf:
                _log(f"[*] Writing migration manifest ({output_path.name})…")
                _add_bytes_to_tar(tf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"), checksums)
                _add_bytes_to_tar(tf, "README-MIGRATION.txt", _build_bundle_readme(manifest).encode("utf-8"), checksums)

                if opts.include_chameleon_settings and cfg_dir.is_dir():
                    for fname in ("config.json", "appimages.json", "pwas.json", "nix_sources.json"):
                        fp = cfg_dir / fname
                        if fp.is_file():
                            _add_bytes_to_tar(tf, f"chameleon_state/{fname}", fp.read_bytes(), checksums)

                if pct_cb:
                    pct_cb(20)

                # Bundle AppImage binaries if opted in
                if opts.include_appimages and opts.include_appimage_binaries:
                    for ai in manifest["appimages"]:
                        p = Path(str(ai.get("path") or ""))
                        if p.is_file() and not p.is_symlink():
                            arc = f"appimages/{p.name}"
                            _log(f"[*] Bundling AppImage binary: {p.name}…")
                            h = hashlib.sha256()
                            with open(p, "rb") as fh:
                                for chunk in iter(lambda: fh.read(65536), b""):
                                    h.update(chunk)
                            checksums[arc] = h.hexdigest()
                            tf.add(str(p), arcname=arc, recursive=False)
                            bundled_counts["appimage_binaries"] += 1

                if pct_cb:
                    pct_cb(45)

                # Bundle Flatpak user app data (~/.var/app/<id>, caches excluded)
                if opts.include_flatpaks and opts.include_flatpak_data:
                    for fp_rec in manifest["flatpaks"]:
                        aid = str(fp_rec.get("id") or "")
                        if not aid:
                            continue
                        dd = home / ".var" / "app" / aid
                        if dd.is_dir():
                            _log(f"[*] Bundling Flatpak app data: {aid}…")
                            bundled_counts["flatpak_data_files"] += _add_dir_to_tar(
                                tf, dd, f"flatpak_data/{aid}", checksums
                            )

                if pct_cb:
                    pct_cb(68)

                # Bundle isolated PWA profiles
                if opts.include_pwas and opts.include_pwa_profiles:
                    for pwa in manifest["pwas"]:
                        prof = Path(str(pwa.get("profile_dir") or ""))
                        slug = str(pwa.get("slug") or "")
                        backend = str(pwa.get("backend") or "helium")
                        if slug and prof.is_dir():
                            _log(f"[*] Bundling PWA profile: {pwa.get('name', slug)} ({backend})…")
                            bundled_counts["pwa_profile_files"] += _add_dir_to_tar(
                                tf, prof, f"pwa_profiles/{backend}/{slug}", checksums
                            )

                if pct_cb:
                    pct_cb(82)

                # Bundle selected user app configs (~/.config/<app>)
                if opts.include_app_configs:
                    for cf in manifest["app_configs"]:
                        cname = str(cf.get("name") or "")
                        cp = Path(str(cf.get("path") or (home / ".config" / cname)))
                        if cname and cp.is_dir():
                            bundled_counts["config_files"] += _add_dir_to_tar(
                                tf, cp, f"app_configs/{cname}", checksums
                            )

                # Write SHA-256 manifest of all bundled files
                sums_lines = [f"{digest}  {arc}" for arc, digest in sorted(checksums.items())]
                sums_bytes = ("\n".join(sums_lines) + "\n").encode("utf-8")
                ti = tarfile.TarInfo(name="checksums.sha256")
                ti.size = len(sums_bytes)
                ti.mtime = int(time.time())
                ti.mode = 0o644
                tf.addfile(ti, io.BytesIO(sums_bytes))
        finally:
            os.umask(old_umask)

        os.chmod(tmp_out, 0o600)
        os.replace(tmp_out, output_path)
        size_mb = output_path.stat().st_size / (1024 * 1024)
        if pct_cb:
            pct_cb(100)
        msg = f"Backup bundle created: {output_path} ({size_mb:.1f} MiB, {len(checksums)} verified files)"
        _log(f"[+] {msg}")
        return True, msg, {"manifest": manifest, "bundled": bundled_counts, "size_bytes": output_path.stat().st_size}
    except Exception as exc:
        try:
            tmp_out.unlink(missing_ok=True)
        except OSError:
            pass
        return False, f"Backup export failed: {exc}", {}


def inspect_migration_bundle(bundle_path: Path) -> tuple[bool, str, dict[str, Any]]:
    """Read manifest, verify bundle integrity, and compute context-aware caveats for this target machine."""
    if not bundle_path.is_file():
        return False, f"Backup bundle not found: {bundle_path}", {}
    try:
        with tarfile.open(bundle_path, "r:gz") as tf:
            names = tf.getnames()
            if "manifest.json" not in names:
                return False, "Invalid Chameleon backup bundle: missing manifest.json.", {}
            mf_fh = tf.extractfile("manifest.json")
            assert mf_fh is not None
            manifest = json.loads(mf_fh.read().decode("utf-8"))
            has_checksums = "checksums.sha256" in names
            has_ai_bins = any(n.startswith("appimages/") for n in names)
            has_fp_data = any(n.startswith("flatpak_data/") for n in names)
            has_pwa_profs = any(n.startswith("pwa_profiles/") for n in names)
            has_cfgs = any(n.startswith("app_configs/") for n in names)
    except Exception as exc:
        return False, f"Could not read backup bundle: {exc}", {}

    dst_family = detect_distro_family()
    dst_arch = get_system_arch()
    dst_imm = detect_immutable_environment()
    src_family = str(manifest.get("source_family") or "")
    src_arch = str(manifest.get("source_arch") or "")

    warnings: list[str] = []
    if src_arch and src_arch != dst_arch:
        warnings.append(
            f"CPU architecture differs ({src_arch} → {dst_arch}): bundled .AppImage binaries will be skipped "
            f"and re-downloaded for {dst_arch} from their tracked GitHub repos where available."
        )
    if src_family and src_family != dst_family:
        warnings.append(
            f"Cross-distro migration ({src_family.title()} → {dst_family.title()}): common native packages will "
            "be auto-mapped; Flatpaks, PWAs, Nix packages, and tracked AppImages migrate 1:1 across distros."
        )
    if dst_imm.get("is_immutable"):
        warnings.append(
            f"Target machine is immutable ({dst_imm.get('label')}): Flatpaks, AppImages, PWAs, Nix packages, "
            "and user configs restore live; any native OS package installs will require a reboot to activate."
        )
    if has_pwa_profs:
        warnings.append(
            "Bundled PWA profiles carry settings/bookmarks, but web account sign-ins (cookies/passwords) "
            "encrypted by the old machine's keyring will require signing back in."
        )

    info = {
        "manifest": manifest,
        "has_checksums": has_checksums,
        "has_appimage_binaries": has_ai_bins,
        "has_flatpak_data": has_fp_data,
        "has_pwa_profiles": has_pwa_profs,
        "has_app_configs": has_cfgs,
        "arch_mismatch": bool(src_arch and src_arch != dst_arch),
        "cross_distro": bool(src_family and src_family != dst_family),
        "target_immutable": bool(dst_imm.get("is_immutable")),
        "warnings": warnings,
    }
    return True, "Bundle verified.", info


def verify_bundle_checksums(bundle_path: Path) -> tuple[bool, str]:
    """Verify every file inside `bundle_path` against its embedded `checksums.sha256`."""
    try:
        with tarfile.open(bundle_path, "r:gz") as tf:
            if "checksums.sha256" not in tf.getnames():
                return True, "No embedded checksums.sha256 (legacy bundle)."
            cs_fh = tf.extractfile("checksums.sha256")
            assert cs_fh is not None
            expected: dict[str, str] = {}
            for line in cs_fh.read().decode("utf-8", errors="ignore").splitlines():
                m = re.match(r"^\s*([a-fA-F0-9]{64})\s+(.+?)\s*$", line)
                if m:
                    expected[m.group(2)] = m.group(1).lower()
            checked = 0
            for arc, exp_dig in expected.items():
                try:
                    m_obj = tf.getmember(arc)
                except KeyError:
                    return False, f"Missing file in bundle: {arc}"
                f_obj = tf.extractfile(m_obj)
                if f_obj is None:
                    continue
                h = hashlib.sha256()
                for chunk in iter(lambda: f_obj.read(65536), b""):
                    h.update(chunk)
                if h.hexdigest().lower() != exp_dig:
                    return False, f"Checksum mismatch for {arc} — backup archive may be corrupted."
                checked += 1
            return True, f"Verified SHA-256 integrity of {checked} bundled file(s)."
    except Exception as exc:
        return False, f"Bundle verification error: {exc}"


def _safe_extract_prefix(
    tf: tarfile.TarFile,
    prefix: str,
    dest_dir: Path,
    backup_existing: bool = True,
) -> int:
    """Safely extract members under `prefix/` into `dest_dir` with path-traversal protection."""
    norm_prefix = prefix.rstrip("/") + "/"
    matching = [m for m in tf.getmembers() if m.name.startswith(norm_prefix) and m.isfile()]
    if not matching:
        return 0
    if backup_existing and dest_dir.exists() and any(dest_dir.iterdir()):
        bak = dest_dir.parent / f"{dest_dir.name}.pre-chameleon-import.bak"
        if not bak.exists():
            try:
                shutil.copytree(dest_dir, bak, symlinks=True, dirs_exist_ok=True)
            except Exception:
                pass
    dest_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = dest_dir.resolve()
    count = 0
    for m in matching:
        rel = m.name[len(norm_prefix):].lstrip("/")
        if not rel or rel.startswith("..") or "/../" in f"/{rel}/":
            continue
        if m.issym() or m.islnk() or m.isdev():
            continue
        out_p = (dest_dir / rel).resolve()
        if not str(out_p).startswith(str(root_resolved)):
            continue
        out_p.parent.mkdir(parents=True, exist_ok=True)
        src_fh = tf.extractfile(m)
        if src_fh is None:
            continue
        with src_fh, open(out_p, "wb") as out_fh:
            shutil.copyfileobj(src_fh, out_fh)
        count += 1
    return count


def import_migration_bundle(
    bundle_path: Path,
    options: ImportOptions | None = None,
    home_dir: Path | None = None,
    config_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> MigrationReport:
    """Verify and selectively import a Chameleon migration bundle onto this machine."""
    opts = options or ImportOptions()
    home = home_dir or Path.home()
    cfg_dir = config_dir or CONFIG_DIR

    def _log(m: str) -> None:
        if log_cb:
            log_cb(m)

    if pct_cb:
        pct_cb(5)
    ok_i, msg_i, info = inspect_migration_bundle(bundle_path)
    if not ok_i:
        return MigrationReport(ok=False, summary=msg_i, failed=[msg_i])

    ok_cs, msg_cs = verify_bundle_checksums(bundle_path)
    if not ok_cs:
        return MigrationReport(ok=False, summary=msg_cs, failed=[msg_cs])
    _log(f"[+] {msg_cs}")

    manifest = info["manifest"]
    dst_family = detect_distro_family()
    dst_arch = get_system_arch()
    src_family = str(manifest.get("source_family") or dst_family)
    arch_mismatch = bool(info["arch_mismatch"])
    target_immutable = bool(info["target_immutable"])

    report = MigrationReport(
        ok=True,
        summary="",
        installed={
            "flatpaks": 0,
            "flatpak_data": 0,
            "appimages": 0,
            "pwas": 0,
            "pwa_profiles": 0,
            "nix": 0,
            "snaps": 0,
            "native": 0,
            "app_configs": 0,
        },
        notes=list(info.get("warnings", [])),
    )

    if opts.dry_run:
        report.summary = (
            f"Dry-run verified: {len(manifest.get('flatpaks', []))} Flatpaks, "
            f"{len(manifest.get('appimages', []))} AppImages, {len(manifest.get('pwas', []))} PWAs, "
            f"{len(manifest.get('nix_packages', []))} Nix, {len(manifest.get('snaps', []))} Snaps, "
            f"{len(manifest.get('native_packages', []))} Native."
        )
        return report

    with tarfile.open(bundle_path, "r:gz") as tf:
        # 1. Flatpaks + Flatpak user data
        if opts.restore_flatpaks and manifest.get("flatpaks"):
            if pct_cb:
                pct_cb(15)
            if shutil.which("flatpak"):
                # Ensure remotes exist
                for rem in manifest.get("flatpak_remotes", []):
                    rname = str(rem.get("name") or "")
                    rurl = str(rem.get("url") or "")
                    rscope = "--user" if str(rem.get("scope") or "user") == "user" else "--system"
                    if rname and rurl:
                        subprocess.run(
                            ["flatpak", "remote-add", "--if-not-exists", rscope, rname, rurl],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=30,
                        )
                from .backends import execute_app_action

                for fp_rec in manifest["flatpaks"]:
                    aid = str(fp_rec.get("id") or "")
                    if not aid:
                        continue
                    _log(f"[*] Restoring Flatpak: {fp_rec.get('name', aid)} ({aid})…")
                    item = AppItem(
                        id=f"flatpak:{aid}",
                        name=str(fp_rec.get("name") or aid),
                        source_type="flatpak",
                        install_ref=aid,
                        repo_or_remote=str(fp_rec.get("remote") or "flathub"),
                        extra={"scope": str(fp_rec.get("scope") or "user")},
                    )
                    ok_a, msg_a, _ = execute_app_action("install", item, log_cb=log_cb)
                    if ok_a:
                        report.installed["flatpaks"] += 1
                    else:
                        report.failed.append(f"Flatpak {aid}: {msg_a}")
                    if opts.restore_flatpak_data:
                        n_files = _safe_extract_prefix(tf, f"flatpak_data/{aid}", home / ".var" / "app" / aid)
                        if n_files:
                            report.installed["flatpak_data"] += 1
            else:
                report.skipped.append("Flatpaks skipped: 'flatpak' is not installed on this machine.")

        # 2. AppImages (binary restore on matching arch, or re-download from GitHub repo on arch mismatch)
        if opts.restore_appimages and manifest.get("appimages"):
            if pct_cb:
                pct_cb(35)
            ai_dir = home / "Applications"
            ai_dir.mkdir(parents=True, exist_ok=True)
            for ai in manifest["appimages"]:
                fname = str(ai.get("filename") or "")
                repo = str(ai.get("repo") or "")
                aname = str(ai.get("name") or fname or "AppImage")
                arc = f"appimages/{fname}" if fname else ""
                if not arch_mismatch and arc and arc in tf.getnames():
                    dest_ai = ai_dir / os.path.basename(fname)
                    src_fh = tf.extractfile(arc)
                    if src_fh is not None:
                        with src_fh, open(dest_ai, "wb") as out_fh:
                            shutil.copyfileobj(src_fh, out_fh)
                        os.chmod(dest_ai, 0o755)
                        try:
                            from .backends import adopt_local_appimage
                            adopt_local_appimage(str(dest_ai), repo_url=repo, display_name=aname, log_cb=log_cb)
                        except Exception:
                            pass
                        report.installed["appimages"] += 1
                        _log(f"[+] Restored AppImage binary: {dest_ai.name}")
                        continue
                if repo:
                    _log(f"[*] Re-downloading {dst_arch} AppImage '{aname}' from {repo}…")
                    try:
                        from .backends import execute_app_action
                        item = AppItem(
                            id=f"appimage:{repo}",
                            name=aname,
                            source_type="appimage",
                            install_ref=repo,
                            repo_or_remote=repo,
                        )
                        ok_a, msg_a, _ = execute_app_action("install", item, log_cb=log_cb)
                        if ok_a:
                            report.installed["appimages"] += 1
                        else:
                            report.failed.append(f"AppImage {aname}: {msg_a}")
                    except Exception as exc:
                        report.failed.append(f"AppImage {aname}: {exc}")
                else:
                    reason = "architecture mismatch & no GitHub repo attached" if arch_mismatch else "no binary or repo URL in bundle"
                    report.skipped.append(f"AppImage {aname} skipped ({reason})")

        # 3. PWAs (auto-installs Helium/LibreWolf if needed + restores isolated profile)
        if opts.restore_pwas and manifest.get("pwas"):
            if pct_cb:
                pct_cb(52)
            from .pwa_backend import get_pwa_data_dir, install_pwa

            for pwa in manifest["pwas"]:
                pname = str(pwa.get("name") or "")
                purl = str(pwa.get("url") or "")
                pback = str(pwa.get("backend") or "helium")
                pcat = str(pwa.get("category") or "work")
                pslug = str(pwa.get("slug") or "")
                if not pname or not purl:
                    continue
                _log(f"[*] Restoring PWA: {pname} ({pback})…")
                ok_p, msg_p = install_pwa(
                    name=pname,
                    url=purl,
                    backend=pback,
                    category=pcat,
                    icon_url=str(pwa.get("icon_url") or ""),
                    log_cb=log_cb,
                )
                if ok_p:
                    report.installed["pwas"] += 1
                    if opts.restore_pwa_profiles and pslug:
                        prof_dest = get_pwa_data_dir() / "profiles" / pback / pslug
                        n_pf = _safe_extract_prefix(tf, f"pwa_profiles/{pback}/{pslug}", prof_dest)
                        if n_pf:
                            report.installed["pwa_profiles"] += 1
                else:
                    report.failed.append(f"PWA {pname}: {msg_p}")

        # 4. Nix sources & packages
        if opts.restore_nix and (manifest.get("nix_packages") or manifest.get("nix_sources")):
            if pct_cb:
                pct_cb(66)
            from .nix_backend import detect_nix_status, install_nix_package
            from .repo_catalog import sync_nix_sources_to_registry

            if manifest.get("nix_sources"):
                try:
                    sync_nix_sources_to_registry(set(manifest["nix_sources"]), log_cb=log_cb)
                except Exception:
                    pass
            if manifest.get("nix_packages"):
                if detect_nix_status().get("installed"):
                    for npkg in manifest["nix_packages"]:
                        ref = str(npkg.get("install_ref") or npkg.get("name") or "")
                        if not ref:
                            continue
                        _log(f"[*] Restoring Nix package: {ref}…")
                        ok_n, msg_n = install_nix_package(ref, log_cb=log_cb)
                        if ok_n:
                            report.installed["nix"] += 1
                        else:
                            report.failed.append(f"Nix {ref}: {msg_n}")
                else:
                    report.skipped.append("Nix packages skipped: Nix is not installed yet (use Settings → Set Up Nix first).")

        # 5. Snap packages
        if opts.restore_snaps and manifest.get("snaps"):
            if pct_cb:
                pct_cb(74)
            from .snap_backend import detect_snap_status, install_snap_package
            from .backends import _run_privileged

            if detect_snap_status().get("installed"):
                for sn in manifest["snaps"]:
                    sname = str(sn.get("name") or "")
                    if not sname:
                        continue
                    _log(f"[*] Restoring Snap: {sname}…")
                    ok_s, msg_s = install_snap_package(
                        sname,
                        classic=bool(sn.get("classic", False)),
                        log_cb=log_cb,
                        run_priv_cb=_run_privileged,
                    )
                    if ok_s:
                        report.installed["snaps"] += 1
                    else:
                        report.failed.append(f"Snap {sname}: {msg_s}")
            else:
                report.skipped.append("Snap packages skipped: snapd is not installed on this machine.")

        # 6. Native packages (with automatic cross-distro name mapping & hardware filtering)
        if opts.restore_native and manifest.get("native_packages"):
            if pct_cb:
                pct_cb(82)
            from .backends import execute_app_action

            dst_native_type = get_distro_info()["native_type"]
            for pkg in manifest["native_packages"]:
                mapped = map_native_package_for_target(str(pkg), src_family, dst_family)
                if not mapped:
                    continue
                _log(f"[*] Restoring native package: {mapped} (from {pkg})…")
                item = AppItem(
                    id=f"{dst_native_type}:{mapped}",
                    name=mapped,
                    source_type=dst_native_type,
                    install_ref=mapped,
                )
                ok_nat, msg_nat, need_rb = execute_app_action("install", item, log_cb=log_cb)
                if ok_nat:
                    report.installed["native"] += 1
                    if need_rb or target_immutable:
                        report.reboot_recommended = True
                else:
                    if src_family != dst_family:
                        report.unmapped_native.append(str(pkg))
                    else:
                        report.failed.append(f"Native {mapped}: {msg_nat}")

        # 7. User App Configs (~/.config/<app>) with automatic pre-import backup
        if opts.restore_app_configs and manifest.get("app_configs"):
            if pct_cb:
                pct_cb(92)
            for cf in manifest["app_configs"]:
                cname = str(cf.get("name") or "")
                if not cname or cname in SENSITIVE_CONFIG_DIRS:
                    continue
                n_cf = _safe_extract_prefix(tf, f"app_configs/{cname}", home / ".config" / cname)
                if n_cf:
                    report.installed["app_configs"] += 1

        # 8. Chameleon settings
        if opts.restore_chameleon_settings:
            cfg_dir.mkdir(parents=True, exist_ok=True)
            for fname in ("config.json", "nix_sources.json"):
                arc = f"chameleon_state/{fname}"
                if arc in tf.getnames():
                    src_fh = tf.extractfile(arc)
                    if src_fh is not None:
                        dest_f = cfg_dir / fname
                        if dest_f.is_file():
                            try:
                                shutil.copy2(dest_f, cfg_dir / f"{fname}.pre-import.bak")
                            except OSError:
                                pass
                        dest_f.write_bytes(src_fh.read())

    if pct_cb:
        pct_cb(100)
    tot = sum(report.installed.values())
    rb_note = " Reboot recommended on this immutable OS to activate native system package overlays." if report.reboot_recommended else ""
    report.summary = (
        f"Import complete: {tot} item(s) restored "
        f"(Flatpaks: {report.installed['flatpaks']}, AppImages: {report.installed['appimages']}, "
        f"PWAs: {report.installed['pwas']}, Nix: {report.installed['nix']}, Snaps: {report.installed['snaps']}, "
        f"Native: {report.installed['native']}, Configs: {report.installed['app_configs']})."
        f"{rb_note}"
    )
    report.ok = len(report.failed) == 0 or tot > 0
    _log(f"[+] {report.summary}")
    return report
