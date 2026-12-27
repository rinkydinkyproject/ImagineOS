"""Core data models, multi-distro detection (openSUSE & Arch/CachyOS), and preferences."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(os.path.expanduser("~/.config/imagineos"))
CHAMELEON_CONFIG = CONFIG_DIR / "chameleon.json"
APPIMAGE_REGISTRY = CONFIG_DIR / "appimages.json"
CACHE_DIR = Path(os.path.expanduser("~/.cache/imagineos/chameleon"))
IMAGE_CACHE_DIR = CACHE_DIR / "images"
CHAMELEON_LOG_FILE = Path(os.path.expanduser("~/.local/share/imagineos/chameleon.log"))
APPIMAGE_DIR = Path(os.path.expanduser("~/Applications"))
USER_DESKTOP_DIR = Path(os.path.expanduser("~/.local/share/applications"))
USER_ICON_DIR = Path(os.path.expanduser("~/.local/share/icons/hicolor/128x128/apps"))


def append_log_file(line: str) -> None:
    """Append a timestamped line to ~/.local/share/imagineos/chameleon.log (auto-rotating at 512 KB)."""
    try:
        CHAMELEON_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if CHAMELEON_LOG_FILE.is_file() and CHAMELEON_LOG_FILE.stat().st_size > 524288:
            bak = CHAMELEON_LOG_FILE.with_suffix(".log.1")
            CHAMELEON_LOG_FILE.replace(bak)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(CHAMELEON_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {line.rstrip()}\n")
    except Exception:
        pass

SOURCE_BADGE_META = {
    "rpm": {
        "short": "RPM",
        "label": "openSUSE",
        "bg": "#172d4a",
        "border": "#38bdf8",
        "fg": "#bae6fd",
    },
    "pacman": {
        "short": "Pacman",
        "label": "Arch",
        "bg": "#172d4a",
        "border": "#38bdf8",
        "fg": "#bae6fd",
    },
    "apt": {
        "short": "APT",
        "label": "Debian / Ubuntu",
        "bg": "#172d4a",
        "border": "#38bdf8",
        "fg": "#bae6fd",
    },
    "dnf": {
        "short": "DNF",
        "label": "Fedora",
        "bg": "#172d4a",
        "border": "#38bdf8",
        "fg": "#bae6fd",
    },
    "portage": {
        "short": "Portage",
        "label": "Gentoo",
        "bg": "#2b194d",
        "border": "#a78bfa",
        "fg": "#ede9fe",
    },
    "slackpkg": {
        "short": "Slackpkg",
        "label": "Slackware",
        "bg": "#172d4a",
        "border": "#38bdf8",
        "fg": "#bae6fd",
    },
    "flatpak": {
        "short": "Flatpak",
        "label": "Flatpak",
        "bg": "#113e3b",
        "border": "#2dd4bf",
        "fg": "#99f6e4",
    },
    "appimage": {
        "short": "AppImage",
        "label": "AppImage",
        "bg": "#3b1764",
        "border": "#c084fc",
        "fg": "#f3e8ff",
    },
    "opi": {
        "short": "OPI",
        "label": "OPI · Community",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "aur": {
        "short": "AUR",
        "label": "AUR · Community",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "pacstall": {
        "short": "Pacstall",
        "label": "Pacstall · Community",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "copr": {
        "short": "COPR",
        "label": "COPR · Community",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "guru": {
        "short": "GURU",
        "label": "GURU · Overlay",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "sbo": {
        "short": "SBo",
        "label": "SlackBuilds · SBo",
        "bg": "#59260a",
        "border": "#f59e0b",
        "fg": "#fde68a",
    },
    "nix": {
        "short": "Nix",
        "label": "Nix · Nixpkgs",
        "bg": "#172554",
        "border": "#60a5fa",
        "fg": "#dbeafe",
    },
    "nix_flake": {
        "short": "Flake",
        "label": "Nix · Flakes / NUR",
        "bg": "#312e81",
        "border": "#818cf8",
        "fg": "#e0e7ff",
    },
    "snap": {
        "short": "Snap",
        "label": "Snap · Snapcraft",
        "bg": "#3b1d0c",
        "border": "#fb923c",
        "fg": "#fed7aa",
    },
    "pwa": {
        "short": "PWA",
        "label": "Web App · PWA",
        "bg": "#0f2e3a",
        "border": "#22d3ee",
        "fg": "#cffafe",
    },
    "github_bundled": {
        "short": "GitHub",
        "label": "Bundled App",
        "bg": "#3b0764",
        "border": "#a855f7",
        "fg": "#e9d5ff",
    },
    "chameleon_self": {
        "short": "Chameleon",
        "label": "App Self-Update",
        "bg": "#4c1d95",
        "border": "#c084fc",
        "fg": "#ffffff",
    },
}


def read_os_release() -> dict[str, str]:
    info: dict[str, str] = {}
    p = Path("/etc/os-release")
    if p.is_file():
        try:
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                info[k.strip()] = v.strip().strip('"').strip("'")
        except Exception:
            pass
    return info


def get_system_arch() -> str:
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("aarch64", "arm64"):
        return "aarch64"
    return m


def detect_distro_family() -> str:
    """Detect Linux distro family: opensuse | arch | debian | fedora | gentoo | slackware | nixos."""
    osr = read_os_release()
    combined = f"{osr.get('ID', '')} {osr.get('ID_LIKE', '')} {osr.get('NAME', '')}".lower()
    if Path("/etc/NIXOS").is_file() or "nixos" in combined:
        return "nixos"
    if any(tok in combined for tok in ("suse", "opensuse", "imagineos")):
        return "opensuse"
    if any(tok in combined for tok in ("arch", "cachyos", "manjaro", "endeavouros", "garuda", "artix")):
        return "arch"
    if any(tok in combined for tok in ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "mx", "kali", "neon")):
        return "debian"
    if any(tok in combined for tok in ("fedora", "nobara", "bazzite", "silverblue", "kinoite", "rhel", "centos", "rocky", "alma")):
        return "fedora"
    if any(tok in combined for tok in ("gentoo", "funtoo", "calculate")):
        return "gentoo"
    if any(tok in combined for tok in ("slackware", "salix", "slax")):
        return "slackware"

    # Binary fallbacks if /etc/os-release is minimal
    if shutil.which("nixos-rebuild"):
        return "nixos"
    if shutil.which("zypper"):
        return "opensuse"
    if shutil.which("pacman"):
        return "arch"
    if shutil.which("apt-get") or shutil.which("apt"):
        return "debian"
    if shutil.which("dnf") or shutil.which("rpm-ostree"):
        return "fedora"
    if shutil.which("emerge"):
        return "gentoo"
    if shutil.which("slackpkg") or shutil.which("installpkg"):
        return "slackware"
    return "opensuse"


def is_imagineos() -> bool:
    osr = read_os_release()
    combined = f"{osr.get('ID', '')} {osr.get('NAME', '')} {osr.get('PRETTY_NAME', '')}".lower()
    return "imagineos" in combined or Path("/etc/imagineos-release").is_file()


def is_ubuntu_based(os_release: dict[str, str] | None = None) -> bool:
    """Return True for Ubuntu and Ubuntu-derived distros (Kubuntu, Mint, Pop!_OS, Zorin, KDE neon, Elementary, etc.)."""
    osr = os_release if os_release is not None else read_os_release()
    did = osr.get("ID", "").lower().strip()
    like = osr.get("ID_LIKE", "").lower()
    name = osr.get("NAME", "").lower()
    ubuntu_ids = {
        "ubuntu", "kubuntu", "xubuntu", "lubuntu", "ubuntu-mate", "ubuntu-budgie",
        "ubuntu-unity", "edubuntu", "ubuntustudio", "pop", "linuxmint", "elementary",
        "zorin", "neon", "tuxedo", "bodhi", "kdeneon",
    }
    if did in ubuntu_ids:
        return True
    if did != "debian" and ("ubuntu" in like.split() or "ubuntu" in name):
        return True
    return False


def detect_aur_helper() -> str:
    for helper in ("yay", "paru"):
        if shutil.which(helper):
            return helper
    return "yay"


def detect_sbo_helper() -> str:
    for helper in ("sboinstall", "sbopkg", "sqg"):
        if shutil.which(helper):
            return helper
    return "sbopkg"


def _mount_is_readonly(target_mount: str, proc_mounts_text: str | None = None) -> bool:
    """Fast /proc/mounts check for read-only mount options (with findmnt fallback)."""
    try:
        text = proc_mounts_text if proc_mounts_text is not None else Path("/proc/mounts").read_text(encoding="utf-8", errors="ignore")
        matched_ro: bool | None = None
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[1] == target_mount:
                opts = [o.strip() for o in parts[3].split(",")]
                matched_ro = "ro" in opts
        if matched_ro is not None:
            return matched_ro
    except Exception:
        pass
    if proc_mounts_text is not None:
        return False
    try:
        r = subprocess.run(
            ["findmnt", "-n", "-o", "OPTIONS", target_mount],
            capture_output=True,
            text=True,
            timeout=5,
        )
        opts = [x.strip() for x in r.stdout.strip().split(",")]
        return "ro" in opts
    except Exception:
        return False


def detect_immutable_environment(
    osr: dict[str, str] | None = None,
    proc_mounts_text: str | None = None,
) -> dict[str, Any]:
    """Detect immutable / atomic Linux environments across all supported distro families.

    Covers: ImagineOS Immutable, openSUSE MicroOS/Aeon/Kalpa, Fedora Silverblue/Kinoite/
    Bazzite/Aurora/Bluefin/Universal Blue (rpm-ostree), NixOS, SteamOS, Vanilla OS (ABRoot),
    BlendOS (Akshara), Endless OS, and generic read-only `/` or `/usr` systems.
    """
    info = osr if osr is not None else read_os_release()
    did = info.get("ID", "").lower()
    variant = info.get("VARIANT_ID", "").lower()
    pretty = info.get("PRETTY_NAME") or info.get("NAME") or "Immutable Linux"

    if Path("/etc/imagineos-immutable").is_file():
        return {"is_immutable": True, "kind": "transactional-update", "label": "ImagineOS Immutable (transactional-update)"}
    if Path("/etc/NIXOS").is_file() or did == "nixos":
        return {"is_immutable": True, "kind": "nixos", "label": "NixOS (declarative immutable)"}
    if Path("/run/ostree-booted").exists() or (shutil.which("rpm-ostree") and did in ("bazzite", "silverblue", "kinoite", "aurora", "bluefin")):
        return {"is_immutable": True, "kind": "rpm-ostree", "label": f"{pretty} (OSTree / rpm-ostree)"}
    if Path("/etc/steamos-release").is_file() or did == "steamos":
        if _mount_is_readonly("/", proc_mounts_text) or _mount_is_readonly("/usr", proc_mounts_text) or shutil.which("steamos-readonly"):
            return {"is_immutable": True, "kind": "steamos", "label": "SteamOS (read-only root)"}
    if shutil.which("abroot") or Path("/etc/abroot").exists() or did == "vanilla":
        return {"is_immutable": True, "kind": "abroot", "label": f"{pretty} (ABRoot immutable)"}
    if shutil.which("akshara") or Path("/etc/blendos-release").is_file() or did == "blendos":
        return {"is_immutable": True, "kind": "blendos", "label": "BlendOS (immutable)"}
    if did == "endless":
        return {"is_immutable": True, "kind": "ostree", "label": "Endless OS (OSTree immutable)"}
    if shutil.which("transactional-update") and (
        _mount_is_readonly("/", proc_mounts_text)
        or _mount_is_readonly("/usr", proc_mounts_text)
        or any(k in (did + " " + variant + " " + pretty.lower()) for k in ("microos", "aeon", "kalpa"))
    ):
        return {"is_immutable": True, "kind": "transactional-update", "label": f"{pretty} (transactional-update)"}
    if _mount_is_readonly("/", proc_mounts_text) or _mount_is_readonly("/usr", proc_mounts_text):
        return {"is_immutable": True, "kind": "readonly-root", "label": f"{pretty} (read-only system)"}
    return {"is_immutable": False, "kind": "mutable", "label": ""}


def is_immutable_system() -> bool:
    return bool(detect_immutable_environment()["is_immutable"])


def get_distro_info() -> dict[str, Any]:
    osr = read_os_release()
    family = detect_distro_family()
    arch = get_system_arch()
    pretty = osr.get("PRETTY_NAME") or osr.get("NAME") or family.title()
    distro_id = osr.get("ID", "").lower()
    aur_helper = detect_aur_helper() if family == "arch" else ""
    sbo_helper = detect_sbo_helper() if family == "slackware" else ""

    family_map = {
        "opensuse": ("rpm", "openSUSE RPM" if not is_imagineos() else "ImagineOS RPM", "opi", "OPI · Community"),
        "arch": ("pacman", "CachyOS" if distro_id == "cachyos" else "Arch Repo", "aur", f"AUR · {aur_helper}"),
        "debian": ("apt", "Ubuntu" if "ubuntu" in distro_id else ("Mint" if "mint" in distro_id else "Debian / APT"), "pacstall", "Pacstall"),
        "fedora": ("dnf", "Nobara" if "nobara" in distro_id else ("Bazzite" if "bazzite" in distro_id else "Fedora"), "copr", "COPR · Community"),
        "gentoo": ("portage", "Gentoo Portage", "guru", "GURU · Overlay"),
        "slackware": ("slackpkg", "Slackware", "sbo", f"SlackBuilds · SBo"),
        "nixos": ("nix", "NixOS · Nixpkgs", "nix_flake", "Nix Flakes / NUR"),
    }
    native_type, native_label, community_type, community_label = family_map.get(
        family, family_map["opensuse"]
    )

    base_map = {
        "opensuse": "openSUSE Tumbleweed" if is_imagineos() else "openSUSE",
        "arch": "Arch Linux",
        "debian": "Ubuntu / Debian" if any(x in distro_id for x in ("ubuntu", "mint", "pop", "zorin", "elementary", "neon")) else "Debian",
        "fedora": "Fedora / Red Hat",
        "gentoo": "Gentoo Linux",
        "slackware": "Slackware Linux",
        "nixos": "NixOS",
    }
    base_distro = base_map.get(family, family.title())

    imm_env = detect_immutable_environment(osr)
    return {
        "id": distro_id,
        "pretty_name": pretty,
        "base_distro": base_distro,
        "family": family,
        "is_imagineos": is_imagineos(),
        "is_ubuntu_based": is_ubuntu_based(osr),
        "arch": arch,
        "immutable": bool(imm_env["is_immutable"]),
        "immutable_kind": str(imm_env["kind"]),
        "immutable_label": str(imm_env["label"]),
        "aur_helper": aur_helper,
        "sbo_helper": sbo_helper,
        "native_type": native_type,
        "native_label": native_label,
        "community_type": community_type,
        "community_label": community_label,
    }


def get_edition_summary() -> str:
    d = get_distro_info()
    fam = d["family"]
    if fam == "arch":
        return f"{d['pretty_name']} · pacman + {d['aur_helper']} ({d['arch']})"
    if fam == "debian":
        return f"{d['pretty_name']} · APT + Pacstall ({d['arch']})"
    if fam == "fedora":
        pm = "rpm-ostree" if d["immutable"] else "DNF"
        return f"{d['pretty_name']} · {pm} + COPR ({d['arch']})"
    if fam == "gentoo":
        return f"{d['pretty_name']} · Portage + GURU ({d['arch']})"
    if fam == "slackware":
        return f"{d['pretty_name']} · slackpkg + SlackBuilds ({d['arch']})"
    if fam == "nixos":
        return f"{d['pretty_name']} · Nixpkgs + Flakes ({d['arch']})"
    if d["immutable"]:
        return f"ImagineOS Immutable · Atomic Btrfs ({d['arch']})"
    return f"{d['pretty_name']} · Zypper + OPI ({d['arch']})"


def get_source_badge(source_type: str) -> dict[str, str]:
    base = dict(SOURCE_BADGE_META.get(source_type, SOURCE_BADGE_META["rpm"]))
    d = get_distro_info()
    if source_type == d["native_type"]:
        base["label"] = d["native_label"].replace(" RPM", "").replace(" / APT", "")
    elif source_type == "aur":
        base["label"] = f"AUR · {d['aur_helper'] or 'yay'}"
    elif source_type == "pacstall":
        base["label"] = "Pacstall"
    elif source_type == "copr":
        base["label"] = "COPR"
    elif source_type == "guru":
        base["label"] = "GURU"
    elif source_type == "sbo":
        base["label"] = "SlackBuilds"
    return base


@dataclass
class AppItem:
    id: str
    name: str
    summary: str
    version: str
    source_type: str  # rpm | pacman | flatpak | appimage | opi | aur
    source_label: str
    repo_or_remote: str = ""
    install_ref: str = ""
    installed: bool = False
    update_available: str = ""
    homepage_url: str = ""
    icon_url: str = ""
    icon_name: str = ""  # Freedesktop/KDE local icon theme name fallback
    arch: str = ""
    developer: str = ""
    rating: float = 0.0  # 0.0..5.0 popularity/community score
    downloads: int = 0
    downloads_label: str = ""  # e.g. "216K/mo", "12.9M", "★ 18.4k", "▲ 95 votes"
    verified: bool = False
    category: str = ""
    license_name: str = ""
    description: str = ""
    dependencies: list[str] = field(default_factory=list)
    optional_dependencies: list[str] = field(default_factory=list)
    runtime_info: str = ""
    last_updated: str = ""  # Human-readable last update date (e.g. "2026-12-22 (3d ago)")
    repo_maintainer: str = ""  # Packager / maintainer inside the publishing repo
    upstream_author: str = ""  # Official upstream author / org / domain
    owner_mismatch: bool = False  # True when repo publisher differs from upstream author
    screenshots: list[str] = field(default_factory=list)
    alternates: list["AppItem"] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def badge_meta(self) -> dict[str, str]:
        return get_source_badge(self.source_type)


@dataclass
class UpdateItem:
    id: str
    name: str
    source_type: str  # rpm | pacman | aur | flatpak | appimage | github_bundled
    source_label: str
    current_version: str
    new_version: str
    install_ref: str
    icon_url: str = ""
    icon_name: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


DEFAULT_CONFIG: dict[str, Any] = {
    "opi_disclaimer_dismissed": False,
    "aur_disclaimer_dismissed": False,
    "pacstall_disclaimer_dismissed": False,
    "copr_disclaimer_dismissed": False,
    "guru_disclaimer_dismissed": False,
    "sbo_disclaimer_dismissed": False,
    "opi_search_enabled": False,
    "aur_search_enabled": False,
    "pacstall_search_enabled": False,
    "copr_search_enabled": False,
    "guru_search_enabled": False,
    "sbo_search_enabled": False,
    "theme_mode": "imagineos_purple",  # imagineos_purple | system | midnight_slate | clean_light
    "theme_prompt_shown": False,
    "ui_scale": "auto",  # auto | 0.80 | 0.90 | 1.00 | 1.15
    "default_flatpak_scope": "system",
    "include_github_search": True,
    "include_am_catalog": True,
    "include_appimagehub": True,
    "fetch_web_screenshots": True,
    "update_all_include_appimages": True,
    "update_all_cleanup_old_appimages": False,
    "update_all_include_aur": True,
    "auto_self_update_force": True,
    "hide_snaps": False,
    "snap_enabled": None,  # None = auto (enabled on Ubuntu-based distros or when snapd is installed)
    "snap_custom_store_url": "",
    "snap_backend_mode": "snapd",  # snapd | snapd_desktop | custom_store | sideload
    "shortcut_label_snap": "SNAP",
    "shortcut_label_pwa": "PWA",
    "pwa_default_backend": "helium",  # helium | librewolf
    "include_pwa_search": True,
    "tray_enabled": False,
    "tray_check_interval_min": 60,
    "replace_native_updater": False,
    "default_package_manager": False,
    "cache_ttl_hours": 24,
    "github_token": "",
}


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CHAMELEON_CONFIG.is_file():
        try:
            raw = json.loads(CHAMELEON_CONFIG.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CHAMELEON_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    CHAMELEON_CONFIG.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
