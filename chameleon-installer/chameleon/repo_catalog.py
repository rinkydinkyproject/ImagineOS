"""Curated & Auto-Refreshable Checkbox Catalog for 3rd-Party Nix Sources, Distro Repos & Flatpak Remotes.

Provides a unified, one-click checkbox catalog across ALL 7 supported distro families:
  1. 3rd-Party Nix Sources & Flake Registries (NUR, nix-gaming, chaotic-nyx, nixpkgs-wayland,
     hyprland, home-manager, nix-alien, nixvim, nixpkgs-unstable / stable)
  2. Native Distro Supplemental Repositories (openSUSE, Arch/CachyOS, Debian/Ubuntu, Fedora,
     Gentoo, Slackware)
  3. Universal Flatpak Remotes (Flathub, Flathub Beta, GNOME Nightly, KDE Nightly, Fedora)

Automatically merges updates from `repo-catalog.json` on GitHub (24h local cache) so newly
published repositories and Nix flakes appear in the checkbox list without needing an app update.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .models import CACHE_DIR, CONFIG_DIR, detect_distro_family

REMOTE_CATALOG_URL = (
    "https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/"
    "chameleon-installer/repo-catalog.json"
)
REMOTE_CATALOG_CACHE = CACHE_DIR / "repo_catalog_remote.json"
REMOTE_CATALOG_TTL = 24 * 3600
NIX_SOURCES_CONFIG = CONFIG_DIR / "nix-sources.json"


@dataclass
class CatalogRepoEntry:
    id: str
    name: str
    kind: str  # "nix_source" | "native" | "flatpak"
    distro_family: str  # "all" | "opensuse" | "arch" | "debian" | "fedora" | "gentoo" | "slackware" | "nixos"
    url: str
    summary: str
    category: str = "Community"
    gpg_key: str = ""
    community: bool = False
    default_enabled: bool = False
    sample_packages: list[str] = field(default_factory=list)


BUILTIN_NIX_SOURCES: list[dict[str, Any]] = [
    {
        "id": "nixpkgs-unstable",
        "name": "Nixpkgs Unstable (Rolling)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:NixOS/nixpkgs/nixpkgs-unstable",
        "summary": "Official rolling Nixpkgs channel (~120,000+ latest packages & tools).",
        "category": "Official Nix",
        "community": False,
        "default_enabled": True,
        "sample_packages": ["blender", "obs-studio", "vscode", "neovim", "firefox", "gimp", "krita"],
    },
    {
        "id": "nixos-stable",
        "name": "Nixpkgs Stable (24.11)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:NixOS/nixpkgs/nixos-24.11",
        "summary": "Official stable Nixpkgs release branch with conservative tested updates.",
        "category": "Official Nix",
        "community": False,
        "default_enabled": False,
        "sample_packages": ["libreoffice", "vlc", "inkscape", "audacity"],
    },
    {
        "id": "nur",
        "name": "NUR — Nix User Repository",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:nix-community/NUR",
        "summary": "Community-maintained Nix packages, Firefox addons, themes & custom apps (AUR equivalent for Nix).",
        "category": "Community Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["firefox-addons", "spicetify-nix"],
    },
    {
        "id": "nix-gaming",
        "name": "Nix-Gaming Flake (fufexan)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:fufexan/nix-gaming",
        "summary": "Linux gaming packages for Nix: Wine-GE/TKG, Proton builds, osu-lazer, Star Citizen & Steam helpers.",
        "category": "Gaming · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["wine-ge", "osu-lazer-bin", "northstar-proton", "star-citizen"],
    },
    {
        "id": "chaotic",
        "name": "Chaotic-Nyx (CachyOS / Bleeding-Edge Nix)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:chaotic-cx/nyx",
        "summary": "CachyOS kernels, Mesa-git, Proton-CachyOS, scx schedulers & fresh Wayland/gaming builds for Nix.",
        "category": "Gaming & Perf · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["mesa_git", "gamescope_git", "mangohud_git", "proton-cachyos"],
    },
    {
        "id": "nixpkgs-wayland",
        "name": "Nixpkgs-Wayland (Automated Daily Builds)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:nix-community/nixpkgs-wayland",
        "summary": "Daily bleeding-edge builds of Wayland compositors, wlroots, foot, waybar, grim & slurp.",
        "category": "Wayland · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["sway-unwrapped", "waybar", "wl-clipboard", "grim", "slurp", "swww"],
    },
    {
        "id": "hyprland",
        "name": "Hyprland Upstream Flake",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:hyprwm/Hyprland",
        "summary": "Official upstream Hyprland dynamic tiling Wayland compositor & plugins.",
        "category": "Desktop · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["hyprland", "xdg-desktop-portal-hyprland"],
    },
    {
        "id": "home-manager",
        "name": "Home Manager (Declarative User Apps & Dotfiles)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:nix-community/home-manager",
        "summary": "Manage user packages, shell configs, and desktop dotfiles declaratively across any Linux distro.",
        "category": "System · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["home-manager"],
    },
    {
        "id": "nix-alien",
        "name": "nix-alien (Run Unpatched Binaries on Nix)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:thiagokokada/nix-alien",
        "summary": "Automatically runs unpatched dynamically-linked Linux binaries inside Nix environments.",
        "category": "Utilities · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["nix-alien"],
    },
    {
        "id": "nixvim",
        "name": "Nixvim (Declarative Neovim Distribution)",
        "kind": "nix_source",
        "distro_family": "all",
        "url": "github:nix-community/nixvim",
        "summary": "Configure and install Neovim + LSPs + Treesitter plugins cleanly through Nix.",
        "category": "Develop · Nix",
        "community": True,
        "default_enabled": False,
        "sample_packages": ["nixvim"],
    },
]

BUILTIN_NATIVE_REPOS: list[dict[str, Any]] = [
    # openSUSE / ImagineOS
    {
        "id": "packman-essentials",
        "name": "Packman Essentials (Codecs & Multimedia)",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/Essentials/",
        "gpg_key": "https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/repodata/repomd.xml.key",
        "summary": "Full FFmpeg, H.264/HEVC, AAC & VLC codecs for openSUSE Slowroll / ImagineOS.",
        "category": "Multimedia",
        "community": True,
    },
    {
        "id": "games-tools",
        "name": "openSUSE games:tools",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/",
        "summary": "Latest MangoHud, vkBasalt, GameMode, Steam helpers & controller tools.",
        "category": "Gaming",
        "community": False,
    },
    {
        "id": "emulators",
        "name": "openSUSE Emulators",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://download.opensuse.org/repositories/Emulators/openSUSE_Slowroll/",
        "summary": "RetroArch, Dolphin, PCSX2, RPCS3, Wine & console emulators.",
        "category": "Gaming",
        "community": False,
    },
    {
        "id": "devel-tools",
        "name": "openSUSE devel:tools (includes Nix & dev utilities)",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://download.opensuse.org/repositories/devel:/tools/openSUSE_Slowroll/",
        "summary": "Developer tools, compilers, CLI utilities & openSUSE Nix builds.",
        "category": "Develop",
        "community": False,
    },
    {
        "id": "brave",
        "name": "Brave Browser Official RPM",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://brave-browser-rpm-release.s3.brave.com/x86_64/",
        "gpg_key": "https://brave-browser-rpm-release.s3.brave.com/brave-core.asc",
        "summary": "Privacy-focused Chromium browser direct from Brave Software.",
        "category": "Browsers",
        "community": False,
    },
    {
        "id": "vscodium",
        "name": "VSCodium Official RPM",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://paulcarroty.gitlab.io/vscodium-deb-rpm-repo/rpms/",
        "gpg_key": "https://gitlab.com/paulcarroty/vscodium-deb-rpm-repo/raw/master/pub.gpg",
        "summary": "Telemetry-free open-source build of Visual Studio Code.",
        "category": "Develop",
        "community": False,
    },
    {
        "id": "tailscale",
        "name": "Tailscale Official RPM",
        "kind": "native",
        "distro_family": "opensuse",
        "url": "https://pkgs.tailscale.com/stable/opensuse/tumbleweed/x86_64/",
        "gpg_key": "https://pkgs.tailscale.com/stable/opensuse/tumbleweed/repo.gpg",
        "summary": "Zero-config WireGuard mesh VPN client.",
        "category": "Networking",
        "community": False,
    },
    # Arch / CachyOS
    {
        "id": "multilib",
        "name": "Arch [multilib] (32-bit Gaming & Wine Libs)",
        "kind": "native",
        "distro_family": "arch",
        "url": "/etc/pacman.d/mirrorlist",
        "summary": "Enables [multilib] in /etc/pacman.conf — required for Steam, Proton & 32-bit Vulkan/OpenGL games.",
        "category": "Gaming & Core",
        "community": False,
    },
    {
        "id": "chaotic-aur",
        "name": "Chaotic-AUR (Prebuilt Popular AUR Binaries)",
        "kind": "native",
        "distro_family": "arch",
        "url": "https://cdn-mirror.chaotic.cx/$repo/$arch",
        "gpg_key": "3056513887B78AEB",
        "summary": "Automated prebuilt binary repo for thousands of popular AUR packages (skips long local compiles).",
        "category": "Community Binaries",
        "community": True,
    },
    {
        "id": "archlinuxcn",
        "name": "ArchLinuxCN Community Repo",
        "kind": "native",
        "distro_family": "arch",
        "url": "https://repo.archlinuxcn.org/$arch",
        "gpg_key": "F9F9FA97A403F63E",
        "summary": "Large community binary repository with prebuilt AUR tools & desktop apps.",
        "category": "Community Binaries",
        "community": True,
    },
    # Debian / Ubuntu / Mint
    {
        "id": "kisak-mesa",
        "name": "Kisak Mesa Fresh PPA (Gaming Vulkan/OpenGL)",
        "kind": "native",
        "distro_family": "debian",
        "url": "ppa:kisak/kisak-mesa",
        "summary": "Up-to-date Mesa Vulkan/OpenGL graphics drivers for Ubuntu & derivatives.",
        "category": "Gaming & Drivers",
        "community": True,
    },
    {
        "id": "mozillateam",
        "name": "Mozilla Team PPA (Native Firefox & Thunderbird .deb)",
        "kind": "native",
        "distro_family": "debian",
        "url": "ppa:mozillateam/ppa",
        "summary": "Official Mozilla Team native .deb packages without Snap packaging.",
        "category": "Browsers",
        "community": False,
    },
    {
        "id": "brave-apt",
        "name": "Brave Browser Official APT Repo",
        "kind": "native",
        "distro_family": "debian",
        "url": "https://brave-browser-apt-release.s3.brave.com/",
        "gpg_key": "https://brave-browser-apt-release.s3.brave.com/brave-browser-archive-keyring.gpg",
        "summary": "Official Brave Browser Debian/Ubuntu repository.",
        "category": "Browsers",
        "community": False,
    },
    {
        "id": "vscodium-apt",
        "name": "VSCodium Official APT Repo",
        "kind": "native",
        "distro_family": "debian",
        "url": "https://download.vscodium.com/debs",
        "gpg_key": "https://gitlab.com/paulcarroty/vscodium-deb-rpm-repo/raw/master/pub.gpg",
        "summary": "Telemetry-free open-source build of Visual Studio Code.",
        "category": "Develop",
        "community": False,
    },
    # Fedora / Nobara / Bazzite
    {
        "id": "rpmfusion-free",
        "name": "RPM Fusion Free",
        "kind": "native",
        "distro_family": "fedora",
        "url": "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-rawhide.noarch.rpm",
        "summary": "Open-source multimedia codecs, FFmpeg, VLC & gaming tools for Fedora.",
        "category": "Multimedia",
        "community": True,
    },
    {
        "id": "copr-starship",
        "name": "COPR: atim/starship (Prompt & Modern CLI Tools)",
        "kind": "native",
        "distro_family": "fedora",
        "url": "copr:atim/starship",
        "summary": "Popular Fedora COPR for Starship shell prompt and Rust CLI tools.",
        "category": "Develop · COPR",
        "community": True,
    },
    {
        "id": "copr-lazygit",
        "name": "COPR: atim/lazygit",
        "kind": "native",
        "distro_family": "fedora",
        "url": "copr:atim/lazygit",
        "summary": "Latest Lazygit terminal UI builds via Fedora COPR.",
        "category": "Develop · COPR",
        "community": True,
    },
    {
        "id": "brave-fedora",
        "name": "Brave Browser Official Fedora Repo",
        "kind": "native",
        "distro_family": "fedora",
        "url": "https://brave-browser-rpm-release.s3.brave.com/brave-browser.repo",
        "summary": "Official Brave Browser DNF repository.",
        "category": "Browsers",
        "community": False,
    },
    # Gentoo
    {
        "id": "guru",
        "name": "Gentoo GURU Official Community Overlay",
        "kind": "native",
        "distro_family": "gentoo",
        "url": "",
        "summary": "Official Gentoo user-maintained overlay for newer desktop & gaming ebuilds.",
        "category": "Official Overlay",
        "community": True,
    },
    {
        "id": "steam-overlay",
        "name": "Gentoo steam-overlay (Steam & Proton)",
        "kind": "native",
        "distro_family": "gentoo",
        "url": "",
        "summary": "Maintained Steam launcher, Proton & gaming ebuilds for Gentoo.",
        "category": "Gaming Overlay",
        "community": True,
    },
    {
        "id": "brave-overlay",
        "name": "Gentoo brave-overlay",
        "kind": "native",
        "distro_family": "gentoo",
        "url": "",
        "summary": "Brave Browser ebuilds for Gentoo Portage.",
        "category": "Browsers",
        "community": True,
    },
    # Slackware
    {
        "id": "alienbob",
        "name": "AlienBOB Slackware Repository",
        "kind": "native",
        "distro_family": "slackware",
        "url": "https://slackware.nl/people/alien/sbrepos/15.0/x86_64/",
        "summary": "Trusted Slackware binary repository (VLC, LibreOffice, Chromium, OBS & more).",
        "category": "Community Binaries",
        "community": True,
    },
    {
        "id": "alienbob-restricted",
        "name": "AlienBOB Restricted (Multimedia Codecs)",
        "kind": "native",
        "distro_family": "slackware",
        "url": "https://slackware.nl/people/alien/restricted_sbrepos/15.0/x86_64/",
        "summary": "Patent-encumbered FFmpeg & VLC codec builds for Slackware.",
        "category": "Multimedia",
        "community": True,
    },
]

BUILTIN_FLATPAK_REMOTES: list[dict[str, Any]] = [
    {
        "id": "flathub",
        "name": "Flathub (Main Official Flatpak Store)",
        "kind": "flatpak",
        "distro_family": "all",
        "url": "https://dl.flathub.org/repo/flathub.flatpakrepo",
        "summary": "The primary Flatpak app store with thousands of verified Linux desktop apps.",
        "category": "Official Flatpak",
        "community": False,
        "default_enabled": True,
    },
    {
        "id": "flathub-beta",
        "name": "Flathub Beta (Early Access Builds)",
        "kind": "flatpak",
        "distro_family": "all",
        "url": "https://flathub.org/beta-repo/flathub-beta.flatpakrepo",
        "summary": "Pre-release beta builds of popular Flathub applications.",
        "category": "Beta Flatpak",
        "community": True,
    },
    {
        "id": "gnome-nightly",
        "name": "GNOME Nightly",
        "kind": "flatpak",
        "distro_family": "all",
        "url": "https://nightly.gnome.org/gnome-nightly.flatpakrepo",
        "summary": "Nightly development builds of GNOME core apps & GTK4 tools.",
        "category": "Nightly Flatpak",
        "community": True,
    },
    {
        "id": "kdeapps",
        "name": "KDE Apps Nightly",
        "kind": "flatpak",
        "distro_family": "all",
        "url": "https://cdn.kde.org/flatpak/kdeapps-nightly/kdeapps-nightly.flatpakrepo",
        "summary": "Nightly development builds of KDE Plasma & Gear applications.",
        "category": "Nightly Flatpak",
        "community": True,
    },
    {
        "id": "fedora",
        "name": "Fedora Flatpaks Registry",
        "kind": "flatpak",
        "distro_family": "all",
        "url": "oci+https://registry.fedoraproject.org",
        "summary": "Flatpaks built directly from Fedora RPM sources.",
        "category": "Distro Flatpak",
        "community": False,
    },
]


def _fetch_remote_catalog(force: bool = False) -> dict[str, Any]:
    """Fetch optional live repo-catalog.json from GitHub (24h cached) to discover new repos automatically."""
    if not force and REMOTE_CATALOG_CACHE.is_file():
        try:
            age = time.time() - REMOTE_CATALOG_CACHE.stat().st_mtime
            if age < REMOTE_CATALOG_TTL:
                return json.loads(REMOTE_CATALOG_CACHE.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        req = urllib.request.Request(REMOTE_CATALOG_URL, headers={"User-Agent": "ChameleonInstaller/0.9"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            REMOTE_CATALOG_CACHE.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return data
    except Exception:
        pass
    if REMOTE_CATALOG_CACHE.is_file():
        try:
            return json.loads(REMOTE_CATALOG_CACHE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _to_entry(d: dict[str, Any]) -> CatalogRepoEntry:
    return CatalogRepoEntry(
        id=str(d.get("id") or ""),
        name=str(d.get("name") or d.get("id") or ""),
        kind=str(d.get("kind") or "native"),
        distro_family=str(d.get("distro_family") or "all"),
        url=str(d.get("url") or ""),
        summary=str(d.get("summary") or ""),
        category=str(d.get("category") or "Community"),
        gpg_key=str(d.get("gpg_key") or ""),
        community=bool(d.get("community", False)),
        default_enabled=bool(d.get("default_enabled", False)),
        sample_packages=list(d.get("sample_packages") or []),
    )


def get_curated_repo_catalog(
    distro_family: str | None = None,
    allow_remote: bool = True,
    force_refresh: bool = False,
) -> dict[str, list[CatalogRepoEntry]]:
    """Return merged built-in + live-updated catalog grouped by nix_sources, native_repos, flatpak_remotes."""
    fam = (distro_family or detect_distro_family()).lower()
    remote = _fetch_remote_catalog(force=force_refresh) if allow_remote else {}

    def _merge(builtin_list: list[dict], remote_key: str, filter_family: bool = False) -> list[CatalogRepoEntry]:
        by_id: dict[str, CatalogRepoEntry] = {}
        for item in builtin_list:
            e = _to_entry(item)
            if not filter_family or e.distro_family in ("all", fam):
                by_id[e.id] = e
        for item in remote.get(remote_key) or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            e = _to_entry(item)
            if not filter_family or e.distro_family in ("all", fam):
                by_id[e.id] = e
        return list(by_id.values())

    return {
        "nix_sources": _merge(BUILTIN_NIX_SOURCES, "nix_sources", filter_family=False),
        "native_repos": _merge(BUILTIN_NATIVE_REPOS, "native_repos", filter_family=True),
        "flatpak_remotes": _merge(BUILTIN_FLATPAK_REMOTES, "flatpak_remotes", filter_family=False),
    }


def load_enabled_nix_sources() -> dict[str, str]:
    """Return {alias: flake_url} for user-enabled Nix 3rd-party sources & channels."""
    defaults = {"nixpkgs-unstable": "github:NixOS/nixpkgs/nixpkgs-unstable"}
    if not NIX_SOURCES_CONFIG.is_file():
        return defaults
    try:
        data = json.loads(NIX_SOURCES_CONFIG.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data:
            return {str(k): str(v) for k, v in data.items() if k and v}
    except Exception:
        pass
    return defaults


def save_enabled_nix_sources(sources: dict[str, str]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    NIX_SOURCES_CONFIG.write_text(json.dumps(sources, indent=2) + "\n", encoding="utf-8")


def sync_nix_sources_to_registry(
    selected_sources: dict[str, str],
    log_cb: Callable[[str], None] | None = None,
) -> tuple[int, int]:
    """Persist selected Nix sources and sync them into `nix registry` when Nix is installed."""
    previous = load_enabled_nix_sources()
    save_enabled_nix_sources(selected_sources)

    from .nix_backend import find_nix_binary
    nix_bin = find_nix_binary("nix")
    added, removed = 0, 0
    for alias, flake_url in selected_sources.items():
        if alias not in previous or previous[alias] != flake_url:
            added += 1
            if nix_bin:
                try:
                    subprocess.run(
                        [nix_bin, "--extra-experimental-features", "nix-command flakes", "registry", "add", alias, flake_url],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    if log_cb:
                        log_cb(f"[+] Registered Nix flake source '{alias}' -> {flake_url}")
                except Exception:
                    pass
            elif log_cb:
                log_cb(f"[+] Saved Nix source '{alias}' -> {flake_url} (will register automatically once Nix is installed)")
    for alias in list(previous.keys()):
        if alias not in selected_sources:
            removed += 1
            if nix_bin:
                try:
                    subprocess.run(
                        [nix_bin, "--extra-experimental-features", "nix-command flakes", "registry", "remove", alias],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                except Exception:
                    pass
            if log_cb:
                log_cb(f"[-] Removed Nix source '{alias}'")
    return added, removed
