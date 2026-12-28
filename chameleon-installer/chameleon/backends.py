"""Unified multi-distro package backends for Chameleon Installer:
- openSUSE / ImagineOS: zypper / transactional-update RPMs + OPI (OBS Community)
- Arch / CachyOS / Manjaro / EndeavourOS: pacman + yay/paru (AUR Community)
- Universal: Flatpak (all configured remotes) + AppImage (AppImageHub + AM + GitHub + Local Tracker)
"""
from __future__ import annotations

import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from .appimage_engine import (
    USER_AGENT,
    check_appimage_updates,
    cleanup_duplicate_appimages,
    find_duplicate_appimages,
    format_bytes,
    install_appimage,
    list_installed_appimages,
    load_am_catalog,
    load_appimagehub_catalog,
    load_registry,
    remove_appimage,
    search_appimages,
    update_appimage,
)
from .auth_session import AUTH_SESSION
from .nix_backend import (
    build_nix_storefront_shelf,
    check_nix_updates,
    detect_nix_status,
    ensure_nix_xdg_profile_script,
    install_nix_package,
    list_installed_nix,
    remove_nix_package,
    search_nix,
    search_third_party_nix_sources,
    upgrade_nix_packages,
)
from .snap_backend import (
    build_snap_setup_command,
    build_snap_storefront_shelf,
    check_snap_updates,
    detect_snap_status,
    install_snap_package,
    list_installed_snaps,
    remove_snap_package,
    search_snaps,
    should_show_snaps,
    upgrade_snap_packages,
)
from .pwa_backend import (
    build_pwa_storefront_shelf,
    install_pwa,
    launch_installed_pwa,
    list_installed_pwas,
    remove_pwa,
    search_pwas,
)
from .self_update import (
    check_chameleon_self_update,
    perform_chameleon_self_update,
)
from .shortcut_labels import (
    cleanup_removed_flatpak_label,
    label_installed_flatpak,
    prune_orphaned_flatpak_overrides,
)
from .dep_resolver import (
    DependencyResolutionOption,
    build_conflict_resolution_result,
    preflight_check_install,
)
from .distro_backends import (
    check_apt_updates,
    check_dnf_updates,
    check_pacstall_updates,
    check_portage_updates,
    get_apt_dependencies,
    get_dnf_dependencies,
    list_apt_repos,
    list_dnf_repos,
    list_installed_apt,
    list_installed_portage,
    list_installed_slackpkg,
    search_apt,
    search_copr,
    search_dnf,
    search_guru,
    search_pacstall,
    search_portage,
    search_sbo,
    search_slackpkg,
)
from .metadata import (
    fetch_app_screenshots,
    fetch_flathub_app_detail,
    fetch_flathub_collection,
    format_compact_number,
    is_generic_fallback_icon,
    rating_from_aur_votes,
    rating_from_monthly_installs,
    resolve_origin_icon_url,
    search_flathub_metadata,
)
from .models import (
    CACHE_DIR,
    AppItem,
    UpdateItem,
    detect_aur_helper,
    detect_distro_family,
    get_distro_info,
    get_system_arch,
    is_immutable_system,
    load_config,
    save_config,
)
from .security_cve import (
    assess_package_ownership,
    extract_upstream_owner_from_url,
    fetch_current_distro_news,
    fetch_security_for_item,
    fetch_security_report,
    format_last_updated,
)

PKG_HELPER_PATHS = [
    Path("/usr/lib/chameleon-installer/chameleon-pkg-helper"),
    Path("/usr/sbin/chameleon-pkg-helper"),
    Path(__file__).resolve().parent.parent / "bin" / "chameleon-pkg-helper",
]

ASKPASS_PATHS = [
    Path("/usr/bin/chameleon-askpass"),
    Path(__file__).resolve().parent.parent / "bin" / "chameleon-askpass",
]

OPI_KNOWN_PLUGINS: list[tuple[str, str]] = [
    ("codecs", "Packman multimedia codecs (H.264/HEVC/AAC) via OPI"),
    ("vscode", "Microsoft Visual Studio Code (official Microsoft repo via OPI)"),
    ("vscodium", "VSCodium open-source VS Code build via OPI"),
    ("chrome", "Google Chrome browser via OPI"),
    ("brave", "Brave Privacy Browser via OPI"),
    ("msedge", "Microsoft Edge browser via OPI"),
    ("vivaldi", "Vivaldi Browser via OPI"),
    ("slack", "Slack desktop messaging via OPI"),
    ("zoom", "Zoom Workplace video conferencing via OPI"),
    ("teams-for-linux", "Microsoft Teams for Linux community client via OPI"),
    ("sublime", "Sublime Text editor via OPI"),
    ("plex", "Plex Media Server via OPI"),
    ("megasync", "MEGA Cloud Sync desktop client via OPI"),
    ("dotnet", "Microsoft .NET SDK via OPI"),
    ("anydesk", "AnyDesk remote desktop via OPI"),
    ("teamviewer", "TeamViewer remote desktop via OPI"),
    ("mullvad", "Mullvad VPN client via OPI"),
    ("yandex-browser", "Yandex Browser via OPI"),
    ("yandex-disk", "Yandex Disk client via OPI"),
]


def find_pkg_helper() -> str:
    for p in PKG_HELPER_PATHS:
        if p.is_file():
            return str(p)
    return "/usr/sbin/chameleon-pkg-helper"


def find_askpass_helper() -> str:
    for p in ASKPASS_PATHS:
        if p.is_file():
            return str(p)
    return "/usr/bin/chameleon-askpass"


# ==============================================================================
# 1A. openSUSE RPM / Zypper Backend
# ==============================================================================
def list_zypper_repos() -> list[dict]:
    if not shutil.which("zypper"):
        return []
    try:
        res = subprocess.run(
            ["zypper", "--non-interactive", "--xmlout", "lr", "-d"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        idx = res.stdout.find("<stream>")
        if idx < 0:
            return []
        root = ET.fromstring(res.stdout[idx:])
        repos = []
        for node in root.findall(".//repo"):
            repos.append(
                {
                    "alias": node.attrib.get("alias", ""),
                    "name": node.attrib.get("name", ""),
                    "enabled": node.attrib.get("enabled", "0") == "1",
                    "priority": node.attrib.get("priority", "99"),
                    "url": (node.findtext("url") or "").strip(),
                }
            )
        return repos
    except Exception:
        return []


def search_rpms(query: str, limit: int = 40) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("zypper"):
        return []
    try:
        res = subprocess.run(
            ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "search", "-s", q],
            capture_output=True,
            text=True,
            timeout=35,
        )
        idx = res.stdout.find("<stream>")
        if idx < 0:
            return []
        root = ET.fromstring(res.stdout[idx:])
        best_by_name: dict[str, AppItem] = {}
        arch = get_system_arch()
        qlow = q.lower()
        for node in root.findall(".//solvable"):
            if node.attrib.get("kind", "package") != "package":
                continue
            name = node.attrib.get("name", "").strip()
            if not name:
                continue
            nlow = name.lower()
            if ("-debuginfo" in nlow or "-debugsource" in nlow) and "debug" not in qlow:
                continue
            status = node.attrib.get("status", "")
            installed = status in ("installed", "other-version")
            edition = node.attrib.get("edition", "")
            pkg_arch = node.attrib.get("arch", arch)
            repo = node.attrib.get("repository", "") or "openSUSE Repo"
            summary = node.attrib.get("summary", "").strip()
            existing = best_by_name.get(name)
            if existing is None or (installed and not existing.installed):
                best_by_name[name] = AppItem(
                    id=f"rpm:{name}",
                    name=name,
                    summary=summary or f"RPM package from {repo}",
                    version=edition,
                    source_type="rpm",
                    source_label=f"openSUSE · {repo}",
                    repo_or_remote=repo,
                    install_ref=name,
                    installed=installed,
                    icon_name=name,
                    downloads_label=f"Official · {repo}",
                    arch=pkg_arch,
                )
        items = list(best_by_name.values())
        items.sort(
            key=lambda it: (
                0 if it.name.lower() == qlow else (1 if it.name.lower().startswith(qlow) else 2),
                0 if it.installed else 1,
                len(it.name),
                it.name.lower(),
            )
        )
        return items[:limit]
    except Exception:
        return []


def list_installed_rpms(filter_text: str = "", limit: int = 200) -> list[AppItem]:
    if not shutil.which("rpm"):
        return []
    try:
        res = subprocess.run(
            ["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\t%{ARCH}\t%{SUMMARY}\n"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        ft = filter_text.strip().lower()
        items = []
        for line in res.stdout.splitlines():
            cols = line.split("\t")
            if len(cols) < 4:
                continue
            name, ver, arch, summ = cols[0], cols[1], cols[2], cols[3]
            if ft and ft not in name.lower() and ft not in summ.lower():
                continue
            items.append(
                AppItem(
                    id=f"rpm:{name}",
                    name=name,
                    summary=summ,
                    version=ver,
                    source_type="rpm",
                    source_label="openSUSE RPM (Installed)",
                    repo_or_remote="Installed RPM",
                    install_ref=name,
                    installed=True,
                    arch=arch,
                )
            )
        items.sort(key=lambda x: x.name.lower())
        return items[:limit]
    except Exception:
        return []


def check_rpm_updates() -> list[UpdateItem]:
    if not shutil.which("zypper"):
        return []
    try:
        res = subprocess.run(
            ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "list-updates"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        idx = res.stdout.find("<stream>")
        if idx < 0:
            return []
        root = ET.fromstring(res.stdout[idx:])
        updates = []
        seen = set()
        for node in root.findall(".//update"):
            if node.attrib.get("kind", "package") != "package":
                continue
            name = node.attrib.get("name", "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            updates.append(
                UpdateItem(
                    id=f"rpm:{name}",
                    name=name,
                    source_type="rpm",
                    source_label="openSUSE RPM",
                    current_version=node.attrib.get("edition-old", ""),
                    new_version=node.attrib.get("edition", ""),
                    install_ref=name,
                )
            )
        updates.sort(key=lambda u: u.name.lower())
        return updates
    except Exception:
        return []


# ==============================================================================
# 1B. Arch / CachyOS Pacman Backend
# ==============================================================================
def list_pacman_repos() -> list[dict]:
    if not shutil.which("pacman"):
        return []
    repos = []
    if shutil.which("pacman-conf"):
        try:
            r = subprocess.run(["pacman-conf", "--repo-list"], capture_output=True, text=True, timeout=10)
            for repo_name in [x.strip() for x in r.stdout.splitlines() if x.strip()]:
                sr = subprocess.run(["pacman-conf", f"--repo={repo_name}", "Server"], capture_output=True, text=True, timeout=10)
                first_url = next((x.strip() for x in sr.stdout.splitlines() if x.strip()), "mirrorlist")
                repos.append(
                    {
                        "alias": repo_name,
                        "name": repo_name,
                        "enabled": True,
                        "priority": "official",
                        "url": first_url,
                    }
                )
            return repos
        except Exception:
            pass
    # Fallback parse /etc/pacman.conf
    try:
        for line in Path("/etc/pacman.conf").read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
            if m and m.group(1) != "options":
                repos.append({"alias": m.group(1), "name": m.group(1), "enabled": True, "priority": "official", "url": "/etc/pacman.conf"})
    except Exception:
        pass
    return repos


def search_pacman(query: str, limit: int = 40) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("pacman"):
        return []
    try:
        res = subprocess.run(["pacman", "-Ss", q], capture_output=True, text=True, timeout=20)
        lines = res.stdout.splitlines()
        best: dict[str, AppItem] = {}
        arch = get_system_arch()
        qlow = q.lower()
        i = 0
        while i < len(lines):
            hdr = lines[i]
            if not hdr or hdr.startswith(" "):
                i += 1
                continue
            desc = lines[i + 1].strip() if (i + 1 < len(lines) and lines[i + 1].startswith(" ")) else ""
            i += 2 if desc else 1
            # Format: repo/pkgname version [groups] [installed(: ver)]
            m = re.match(r"^([^/\s]+)/(\S+)\s+(\S+)(.*)$", hdr.strip())
            if not m:
                continue
            repo, name, ver, tail = m.group(1), m.group(2), m.group(3), m.group(4)
            installed = "[installed" in tail.lower()
            if name not in best or (installed and not best[name].installed):
                best[name] = AppItem(
                    id=f"pacman:{name}",
                    name=name,
                    summary=desc or f"Official {repo} package",
                    version=ver,
                    source_type="pacman",
                    source_label=f"Pacman · {repo}",
                    repo_or_remote=repo,
                    install_ref=name,
                    installed=installed,
                    icon_name=name,
                    downloads_label=f"Official · {repo}",
                    arch=arch,
                )
        items = list(best.values())
        items.sort(
            key=lambda it: (
                0 if it.name.lower() == qlow else (1 if it.name.lower().startswith(qlow) else 2),
                0 if it.installed else 1,
                len(it.name),
                it.name.lower(),
            )
        )
        return items[:limit]
    except Exception:
        return []


def list_installed_pacman(filter_text: str = "", limit: int = 250) -> list[AppItem]:
    if not shutil.which("pacman"):
        return []
    ft = filter_text.strip().lower()
    aur_names: set[str] = set()
    try:
        r_m = subprocess.run(["pacman", "-Qqm"], capture_output=True, text=True, timeout=10)
        aur_names = {x.strip() for x in r_m.stdout.splitlines() if x.strip()}
    except Exception:
        pass
    try:
        # Prefer explicitly installed packages (-Qe) so the list is user-relevant & snappy
        res = subprocess.run(["pacman", "-Qe"], capture_output=True, text=True, timeout=15)
        items = []
        arch = get_system_arch()
        aur_h = detect_aur_helper()
        for line in res.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            name, ver = parts[0], parts[1]
            if ft and ft not in name.lower():
                continue
            is_aur = name in aur_names
            items.append(
                AppItem(
                    id=f"{'aur' if is_aur else 'pacman'}:{name}",
                    name=name,
                    summary="Installed AUR community package" if is_aur else "Explicitly installed official repository package",
                    version=ver,
                    source_type="aur" if is_aur else "pacman",
                    source_label=f"AUR · {aur_h} (Installed)" if is_aur else "Pacman (Installed)",
                    repo_or_remote="AUR" if is_aur else "Official Repo",
                    install_ref=name,
                    installed=True,
                    arch=arch,
                )
            )
        items.sort(key=lambda x: x.name.lower())
        return items[:limit]
    except Exception:
        return []


def detect_corrupted_pacman_sync_dbs(
    sync_dir: Path | None = None,
    max_skew_seconds: int = 300,
) -> list[str]:
    """Non-root pre-check for pacman sync DB / .db.sig timestamp skew (half-synced mirror detection)."""
    sdir = sync_dir or Path("/var/lib/pacman/sync")
    if not sdir.is_dir():
        return []
    bad: list[str] = []
    try:
        for db in sorted(sdir.glob("*.db")):
            sig = Path(f"{db}.sig")
            if not sig.is_file():
                continue
            try:
                if abs(db.stat().st_mtime - sig.stat().st_mtime) > max_skew_seconds:
                    bad.append(db.stem)
            except OSError:
                continue
    except OSError:
        pass
    return bad


def check_pacman_updates() -> list[UpdateItem]:
    if not shutil.which("pacman"):
        return []
    updates = []
    # Prefer checkupdates (from pacman-contrib) — safe non-root check without touching sync DB!
    cmd = ["checkupdates"] if shutil.which("checkupdates") else ["pacman", "-Qu"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        for line in res.stdout.splitlines():
            # Format: pkgname oldver -> newver
            m = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)", line.strip())
            if not m:
                continue
            name, cur, new = m.group(1), m.group(2), m.group(3)
            updates.append(
                UpdateItem(
                    id=f"pacman:{name}",
                    name=name,
                    source_type="pacman",
                    source_label="Arch / CachyOS (pacman)",
                    current_version=cur,
                    new_version=new,
                    install_ref=name,
                )
            )
    except Exception:
        pass
    updates.sort(key=lambda u: u.name.lower())
    return updates


# ==============================================================================
# 1C. Arch AUR (yay / paru) Community Backend
# ==============================================================================
def _installed_foreign_pacman() -> set[str]:
    if not shutil.which("pacman"):
        return set()
    try:
        r = subprocess.run(["pacman", "-Qqm"], capture_output=True, text=True, timeout=8)
        return {x.strip() for x in r.stdout.splitlines() if x.strip()}
    except Exception:
        return set()


def search_aur(query: str, limit: int = 25) -> list[AppItem]:
    """Search Arch User Repository via official AUR RPC v5 API (with local installed status)."""
    q = query.strip()
    if not q:
        return []
    installed_aur = _installed_foreign_pacman()
    aur_helper = detect_aur_helper()
    items: list[AppItem] = []

    try:
        url = f"https://aur.archlinux.org/rpc/v5/search/{urllib.parse.quote(q)}?by=name-desc"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        raw = data.get("results") or [] if isinstance(data, dict) else []
        qlow = q.lower()
        raw.sort(
            key=lambda r: (
                0 if str(r.get("Name", "")).lower() == qlow else (1 if str(r.get("Name", "")).lower().startswith(qlow) else 2),
                -float(r.get("Popularity") or 0.0),
                -int(r.get("NumVotes") or 0),
            )
        )
        for r in raw[:limit]:
            name = str(r.get("Name") or "").strip()
            if not name:
                continue
            ver = str(r.get("Version") or "")
            desc = str(r.get("Description") or "").strip()
            votes = int(r.get("NumVotes") or 0)
            pop = float(r.get("Popularity") or 0.0)
            ood = " [Out-of-date]" if r.get("OutOfDate") else ""
            raw_maint = str(r.get("Maintainer") or "").strip()
            maint = raw_maint or "Orphaned (None)"
            up_url = str(r.get("URL") or "").strip()
            last_mod = int(r.get("LastModified") or 0)
            lu_str, _ = format_last_updated(last_mod) if last_mod > 0 else ("", -1)
            up_owner = extract_upstream_owner_from_url(up_url)
            _ost, own_mis, _onote, res_m, res_u, _of = assess_package_ownership(
                source_type="aur",
                repo_maintainer=raw_maint,
                upstream_author=up_owner,
                homepage_url=up_url,
                repo_or_remote="AUR",
                pkg_name=name,
            )
            items.append(
                AppItem(
                    id=f"aur:{name}",
                    name=name,
                    summary=f"{desc}{ood}" if desc else f"AUR community package{ood}",
                    version=ver,
                    source_type="aur",
                    source_label=f"AUR · {aur_helper}",
                    repo_or_remote="AUR",
                    install_ref=name,
                    installed=name in installed_aur,
                    homepage_url=up_url or f"https://aur.archlinux.org/packages/{name}",
                    icon_name=re.sub(r"-(git|bin|appimage)$", "", name),
                    developer=maint,
                    rating=rating_from_aur_votes(votes, pop),
                    downloads=votes,
                    downloads_label=f"▲ {format_compact_number(votes)} votes" if votes else "AUR",
                    last_updated=lu_str,
                    repo_maintainer=res_m or maint,
                    upstream_author=res_u or up_owner,
                    owner_mismatch=own_mis,
                    extra={
                        "votes": votes,
                        "popularity": pop,
                        "maintainer": raw_maint,
                        "last_updated_ts": last_mod,
                        "out_of_date": int(r.get("OutOfDate") or 0),
                    },
                )
            )
        return items
    except Exception:
        return []


def check_aur_updates() -> list[UpdateItem]:
    helper = detect_aur_helper()
    if not shutil.which(helper):
        return []
    updates = []
    try:
        res = subprocess.run([helper, "-Qua"], capture_output=True, text=True, timeout=35)
        for line in res.stdout.splitlines():
            m = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)", line.strip())
            if not m:
                continue
            name, cur, new = m.group(1), m.group(2), m.group(3)
            updates.append(
                UpdateItem(
                    id=f"aur:{name}",
                    name=name,
                    source_type="aur",
                    source_label=f"AUR ({helper})",
                    current_version=cur,
                    new_version=new,
                    install_ref=name,
                )
            )
    except Exception:
        pass
    updates.sort(key=lambda u: u.name.lower())
    return updates


# ==============================================================================
# Unified Native Helpers (Dispatches openSUSE vs Arch automatically)
# ==============================================================================
def get_native_pkg_details(item: AppItem) -> str:
    if item.source_type == "rpm" and shutil.which("zypper"):
        try:
            r = subprocess.run(["zypper", "--non-interactive", "--no-refresh", "info", item.install_ref], capture_output=True, text=True, timeout=15)
            return r.stdout.strip()
        except Exception:
            return item.summary
    if item.source_type == "pacman" and shutil.which("pacman"):
        for flag in ("-Si", "-Qi"):
            try:
                r = subprocess.run(["pacman", flag, item.install_ref], capture_output=True, text=True, timeout=12)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.strip()
            except Exception:
                pass
    if item.source_type == "aur":
        helper = detect_aur_helper()
        if shutil.which(helper):
            try:
                r = subprocess.run([helper, "-Si", item.install_ref], capture_output=True, text=True, timeout=15)
                if r.stdout.strip():
                    return r.stdout.strip()
            except Exception:
                pass
    return item.summary


def list_native_repos() -> list[dict]:
    fam = detect_distro_family()
    if fam == "arch":
        return list_pacman_repos()
    if fam == "debian":
        return list_apt_repos()
    if fam == "fedora":
        return list_dnf_repos()
    if fam == "gentoo":
        return [{"alias": "gentoo", "name": "Gentoo Portage Tree", "enabled": True, "priority": "Portage", "url": "/var/db/repos/gentoo"}]
    if fam == "slackware":
        return [{"alias": "slackpkg", "name": "Slackware Official Mirror", "enabled": True, "priority": "slackpkg", "url": "/etc/slackpkg/mirrors"}]
    if fam == "nixos":
        return [{"alias": "nixpkgs", "name": "NixOS / Nixpkgs Flake Registry", "enabled": True, "priority": "Nix", "url": "https://channels.nixos.org/nixos-unstable"}]
    repos = list_zypper_repos()
    if detect_nix_status()["installed"]:
        repos.append({"alias": "nixpkgs", "name": "Nixpkgs (Cross-Distro Nix)", "enabled": True, "priority": "Nix", "url": "https://search.nixos.org/"})
    return repos


def list_installed_native(filter_text: str = "", limit: int = 250) -> list[AppItem]:
    fam = detect_distro_family()
    if fam == "nixos":
        return list_installed_nix(filter_text, limit=limit)
    if fam == "arch":
        base = list_installed_pacman(filter_text, limit=limit)
    elif fam == "debian":
        base = list_installed_apt(filter_text, limit=limit)
    elif fam == "gentoo":
        base = list_installed_portage(filter_text, limit=limit)
    elif fam == "slackware":
        base = list_installed_slackpkg(filter_text, limit=limit)
    else:
        base = list_installed_rpms(filter_text, limit=limit)
    if detect_nix_status()["installed"]:
        base.extend(list_installed_nix(filter_text, limit=80))
    if should_show_snaps() and detect_snap_status()["installed"]:
        base.extend(list_installed_snaps(filter_text, limit=80))
    base.extend(list_installed_pwas(filter_text))
    return base[:limit]


# ==============================================================================
# 2. Flatpak Backend (All Configured System & User Remotes)
# ==============================================================================
def list_flatpak_remotes() -> list[dict]:
    if not shutil.which("flatpak"):
        return []
    remotes = []
    for scope in ("--system", "--user"):
        try:
            res = subprocess.run(
                ["flatpak", "remotes", scope, "--columns=name,title,url"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            for line in res.stdout.splitlines():
                cols = [c.strip() for c in line.split("\t")]
                if cols and cols[0]:
                    remotes.append(
                        {
                            "name": cols[0],
                            "title": cols[1] if len(cols) > 1 and cols[1] else cols[0],
                            "url": cols[2] if len(cols) > 2 else "",
                            "scope": scope.lstrip("-"),
                        }
                    )
        except Exception:
            pass
    return remotes


def _installed_flatpak_ids() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    if not shutil.which("flatpak"):
        return out
    for scope in ("--system", "--user"):
        try:
            res = subprocess.run(
                ["flatpak", "list", "--app", scope, "--columns=application,version"],
                capture_output=True,
                text=True,
                timeout=12,
            )
            for line in res.stdout.splitlines():
                cols = [c.strip() for c in line.split("\t")]
                if cols and cols[0]:
                    out[cols[0]] = (cols[1] if len(cols) > 1 else "", scope.lstrip("-"))
        except Exception:
            pass
    return out


def search_flatpaks(query: str, limit: int = 30) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("flatpak"):
        return []
    installed_map = _installed_flatpak_ids()
    try:
        res = subprocess.run(
            ["flatpak", "search", "--columns=name,description,application,version,branch,remotes", q],
            capture_output=True,
            text=True,
            timeout=25,
        )
        items = []
        seen = set()
        for line in res.stdout.splitlines():
            cols = [c.strip() for c in line.split("\t")]
            if len(cols) < 3:
                continue
            name, desc, app_id = cols[0], cols[1], cols[2]
            if not app_id or app_id in seen or app_id.lower() == "application id":
                continue
            if any(skip in app_id for skip in (".BaseApp", ".Plugin.", ".Locale", ".Debug", ".Extension.")):
                continue
            seen.add(app_id)
            ver = cols[3] if len(cols) > 3 else ""
            remotes = cols[5] if len(cols) > 5 and cols[5] else "flathub"
            remote_list = [r.strip() for r in remotes.split(",") if r.strip()]
            primary_remote = "flathub" if "flathub" in remote_list else (remote_list[0] if remote_list else "flathub")
            inst_info = installed_map.get(app_id)
            items.append(
                AppItem(
                    id=f"flatpak:{app_id}",
                    name=name or app_id,
                    summary=desc or f"Flatpak app ({app_id})",
                    version=ver or (inst_info[0] if inst_info else "Latest"),
                    source_type="flatpak",
                    source_label=f"Flatpak · {primary_remote}",
                    repo_or_remote=primary_remote,
                    install_ref=app_id,
                    installed=inst_info is not None,
                    homepage_url=f"https://flathub.org/apps/{app_id}" if "flathub" in remotes.lower() else "",
                    extra={"remotes": remotes, "scope": inst_info[1] if inst_info else "system"},
                )
            )
        return items[:limit]
    except Exception:
        return []


def list_installed_flatpaks() -> list[AppItem]:
    if not shutil.which("flatpak"):
        return []
    items = []
    seen = set()
    for scope in ("--system", "--user"):
        try:
            res = subprocess.run(
                ["flatpak", "list", "--app", scope, "--columns=name,application,version,origin,description"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            for line in res.stdout.splitlines():
                cols = [c.strip() for c in line.split("\t")]
                if len(cols) < 2 or not cols[1]:
                    continue
                name, app_id = cols[0], cols[1]
                key = (app_id, scope)
                if key in seen:
                    continue
                seen.add(key)
                ver = cols[2] if len(cols) > 2 else ""
                origin = cols[3] if len(cols) > 3 and cols[3] else "flathub"
                desc = cols[4] if len(cols) > 4 and cols[4] else f"Flatpak ({app_id})"
                sc_label = scope.lstrip("-")
                items.append(
                    AppItem(
                        id=f"flatpak:{sc_label}:{app_id}",
                        name=name or app_id,
                        summary=desc,
                        version=ver or "Installed",
                        source_type="flatpak",
                        source_label=f"Flatpak · {origin} ({sc_label})",
                        repo_or_remote=origin,
                        install_ref=app_id,
                        installed=True,
                        extra={"scope": sc_label},
                    )
                )
        except Exception:
            pass
    items.sort(key=lambda x: x.name.lower())
    return items


def check_flatpak_updates() -> list[UpdateItem]:
    if not shutil.which("flatpak"):
        return []
    updates = []
    seen = set()
    for scope in ("--system", "--user"):
        sc_label = scope.lstrip("-")
        try:
            res = subprocess.run(
                ["flatpak", "remote-ls", scope, "--updates", "--columns=name,application,version,origin"],
                capture_output=True,
                text=True,
                timeout=35,
            )
            for line in res.stdout.splitlines():
                cols = [c.strip() for c in line.split("\t")]
                if len(cols) < 2 or not cols[1]:
                    continue
                name, app_id = cols[0], cols[1]
                key = (app_id, sc_label)
                if key in seen:
                    continue
                seen.add(key)
                ver = cols[2] if len(cols) > 2 and cols[2] else "Latest"
                origin = cols[3] if len(cols) > 3 and cols[3] else "flathub"
                updates.append(
                    UpdateItem(
                        id=f"flatpak:{sc_label}:{app_id}",
                        name=name or app_id,
                        source_type="flatpak",
                        source_label=f"Flatpak · {origin} ({sc_label})",
                        current_version="Installed",
                        new_version=ver,
                        install_ref=app_id,
                        extra={"scope": sc_label},
                    )
                )
        except Exception:
            pass
    return updates


# ==============================================================================
# 3. OPI (openSUSE Build Service Community) Backend
# ==============================================================================
def search_opi(query: str, limit: int = 20) -> list[AppItem]:
    q = query.strip()
    if not q:
        return []
    qlow = q.lower()
    items: list[AppItem] = []
    seen: set[str] = set()

    for pname, pdesc in OPI_KNOWN_PLUGINS:
        if qlow in pname.lower() or qlow in pdesc.lower():
            seen.add(pname.lower())
            items.append(
                AppItem(
                    id=f"opi:plugin:{pname}",
                    name=pname,
                    summary=pdesc,
                    version="OPI Plugin",
                    source_type="opi",
                    source_label="OPI · 3rd-Party Plugin",
                    repo_or_remote="OPI Plugin",
                    install_ref=pname,
                    installed=False,
                    extra={"opi_kind": "plugin"},
                )
            )

    obs_found = False
    try:
        import opi as opi_mod  # type: ignore

        binaries = opi_mod.search_published_binary("openSUSE", q)
        if binaries:
            obs_found = True
            for b in binaries[:limit]:
                bname = str(b.get("name") or "")
                proj = str(b.get("project") or "")
                ver = str(b.get("version") or "")
                arch = str(b.get("arch") or "")
                if not bname or bname.lower() in seen:
                    continue
                seen.add(bname.lower())
                obs_user = proj.split(":")[1] if proj.startswith("home:") and ":" in proj else ""
                rmaint = f"{obs_user} (OBS {proj})" if obs_user else (f"OBS {proj}" if proj else "OBS Community")
                is_home = proj.startswith("home:")
                items.append(
                    AppItem(
                        id=f"opi:obs:{proj}:{bname}",
                        name=bname,
                        summary=f"Community OBS package from {proj} (unsupported third-party repository)",
                        version=ver,
                        source_type="opi",
                        source_label=f"OPI · {proj or 'OBS Community'}",
                        repo_or_remote=proj,
                        install_ref=bname,
                        installed=False,
                        arch=arch,
                        repo_maintainer=rmaint,
                        owner_mismatch=is_home or not proj.startswith(("openSUSE:Factory", "openSUSE:Tumbleweed", "ImagineOS")),
                        extra={"opi_kind": "obs", "obs_project": proj},
                    )
                )
    except Exception:
        pass

    if not obs_found:
        try:
            url = (
                "https://opi-proxy.opensuse.org/?obs_api_link=https://api.opensuse.org"
                f"&obs_instance=openSUSE&query={urllib.parse.quote(q)}"
            )
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                xml_data = resp.read().decode("utf-8", errors="replace")
            root = ET.fromstring(xml_data)
            sys_arch = get_system_arch()
            for node in root.findall(".//binary"):
                bname = node.attrib.get("name", "").strip()
                proj = node.attrib.get("project", "").strip()
                ver = node.attrib.get("version", "").strip()
                arch = node.attrib.get("arch", "").strip()
                if not bname or bname.lower() in seen:
                    continue
                if arch and arch not in (sys_arch, "noarch", "src"):
                    continue
                if "-debuginfo" in bname or "-debugsource" in bname:
                    continue
                seen.add(bname.lower())
                obs_user = proj.split(":")[1] if proj.startswith("home:") and ":" in proj else ""
                rmaint = f"{obs_user} (OBS {proj})" if obs_user else (f"OBS {proj}" if proj else "OBS Community")
                is_home = proj.startswith("home:")
                items.append(
                    AppItem(
                        id=f"opi:obs:{proj}:{bname}",
                        name=bname,
                        summary=f"Community OBS package from {proj} (unsupported third-party repository)",
                        version=ver,
                        source_type="opi",
                        source_label=f"OPI · {proj or 'OBS Community'}",
                        repo_or_remote=proj,
                        install_ref=bname,
                        installed=False,
                        arch=arch,
                        repo_maintainer=rmaint,
                        owner_mismatch=is_home or not proj.startswith(("openSUSE:Factory", "openSUSE:Tumbleweed", "ImagineOS")),
                        extra={"opi_kind": "obs", "obs_project": proj},
                    )
                )
                if len(items) >= limit:
                    break
        except Exception:
            pass

    return items[:limit]


# ==============================================================================
# 4. Bundled GitHub Apps Update Check (ImagineOS)
# ==============================================================================
def check_bundled_github_updates() -> list[UpdateItem]:
    helper = Path("/usr/sbin/imagineos-update-github-apps.sh")
    if not helper.is_file():
        return []
    try:
        res = subprocess.run([str(helper), "--check"], capture_output=True, text=True, timeout=30)
        updates = []
        for line in res.stdout.splitlines():
            if line.startswith("GITHUB_APP_UPDATE|"):
                parts = line.split("|")
                if len(parts) >= 4:
                    updates.append(
                        UpdateItem(
                            id=f"bundled:{parts[1]}",
                            name=parts[1],
                            source_type="github_bundled",
                            source_label="ImagineOS Bundled GitHub App",
                            current_version=parts[2],
                            new_version=parts[3],
                            install_ref=parts[1],
                        )
                    )
        return updates
    except Exception:
        return []


# ==============================================================================
# 5. Parallel Unified Search & Action Execution
# ==============================================================================
def _enrich_items_with_flathub(items: list[AppItem], fh_meta: dict[str, dict]) -> None:
    """Enrich Flatpak & cross-matched native/AppImage/AUR items with icons, ratings & monthly downloads."""
    if not fh_meta:
        return
    # Also index by normalized alphanumeric name for better cross-format matching
    norm_meta: dict[str, dict] = {}
    for k, v in fh_meta.items():
        nk = re.sub(r"[^a-z0-9]+", "", k.lower())
        if len(nk) >= 3 and nk not in norm_meta:
            norm_meta[nk] = v

    for it in items:
        clean_n = re.sub(r"([_-](?:git|bin|appimage|desktop|qt6|qt5|qt|unwrapped|wayland|gtk)|_[0-9]+)$", "", it.name.lower())
        hit = (
            fh_meta.get(it.install_ref.lower())
            or fh_meta.get(str(it.extra.get("flathub_app_id") or "").lower())
            or fh_meta.get(it.name.lower())
            or fh_meta.get(clean_n)
            or norm_meta.get(re.sub(r"[^a-z0-9]+", "", clean_n))
        )
        if not hit and "-" in it.name:
            hit = fh_meta.get(it.name.split("-")[0].lower())
        if not hit:
            continue
        inst_m = int(hit.get("installs_last_month") or 0)
        verif = bool(hit.get("verification_verified"))
        if hit.get("icon") and (not it.icon_url or is_generic_fallback_icon(it.icon_url) or "dl.flathub.org/repo/appstream/" in it.icon_url):
            it.icon_url = str(hit["icon"])
        if not it.developer and hit.get("developer_name"):
            it.developer = str(hit["developer_name"])
        if hit.get("app_id") and not it.extra.get("flathub_app_id"):
            it.extra["flathub_app_id"] = str(hit["app_id"])
        if it.source_type == "flatpak":
            it.verified = verif
            it.downloads = inst_m
            if inst_m > 0:
                it.downloads_label = f"{format_compact_number(inst_m)}/mo"
            it.rating = rating_from_monthly_installs(inst_m, verified=verif)
            if not it.description and hit.get("description"):
                it.description = str(hit["description"])
            cats = hit.get("main_categories") or []
            if isinstance(cats, list) and cats and not it.category:
                it.category = str(cats[0])
            upd_ts = int(hit.get("updated_at") or 0)
            if upd_ts > 0 and not it.last_updated:
                lu_s, _ = format_last_updated(upd_ts)
                if lu_s:
                    it.last_updated = lu_s
                    it.extra["last_updated_ts"] = upd_ts
            if not verif and it.developer:
                it.owner_mismatch = True
                if not it.repo_maintainer:
                    it.repo_maintainer = "Flathub Community (Unverified)"
                if not it.upstream_author:
                    it.upstream_author = it.developer
        elif it.source_type in ("rpm", "pacman", "nix") and it.rating <= 0 and inst_m > 0:
            it.rating = rating_from_monthly_installs(inst_m, verified=True)
            it.downloads = inst_m
            it.verified = True
        elif it.source_type == "appimage" and inst_m > 0:
            if it.downloads <= 0:
                it.downloads = inst_m
                it.rating = max(it.rating, rating_from_monthly_installs(inst_m, verified=verif))
            if not it.description and hit.get("description"):
                it.description = str(hit["description"])
        elif it.source_type in ("aur", "opi") and inst_m > 0:
            if not it.description and hit.get("description"):
                it.description = str(hit["description"])


def _attach_cross_source_alternates(items: list[AppItem]) -> None:
    """Link same-app entries across distinct formats so the Detail page has a clean format switcher."""
    by_norm: dict[str, list[AppItem]] = {}
    for it in items:
        norm = re.sub(r"[^a-z0-9]+", "", re.sub(r"-(git|bin|appimage|desktop|qt)$", "", it.name.lower()))
        if len(norm) >= 3:
            by_norm.setdefault(norm, []).append(it)
    for group in by_norm.values():
        if len(group) > 1:
            ranked = sorted(group, key=lambda x: (-x.downloads, -x.rating, 0 if x.installed else 1))
            for it in group:
                seen_types = {it.source_type}
                alts = []
                for other in ranked:
                    if other.id == it.id or other.source_type in seen_types:
                        continue
                    seen_types.add(other.source_type)
                    alts.append(other)
                it.alternates = alts


# ==============================================================================
# 5B. Multi-Source Storefront Indexers (Pacman/RPM + AppImage + AUR + Flatpak)
# ==============================================================================
_NATIVE_INDEX_CACHE: tuple[float, dict[str, tuple[str, str, bool]]] | None = None

# Map normalized app names -> native Arch/openSUSE package names & popular AUR names
KNOWN_NATIVE_PKG_ALIASES: dict[str, list[str]] = {
    "firefox": ["firefox"],
    "vlc": ["vlc"],
    "steam": ["steam"],
    "blender": ["blender"],
    "krita": ["krita"],
    "gimp": ["gimp"],
    "gnuimagemanipulationprogram": ["gimp"],
    "inkscape": ["inkscape"],
    "obsstudio": ["obs-studio"],
    "libreoffice": ["libreoffice-fresh", "libreoffice-still", "libreoffice"],
    "discord": ["discord"],
    "telegram": ["telegram-desktop"],
    "telegramdesktop": ["telegram-desktop"],
    "obsidian": ["obsidian"],
    "lutris": ["lutris"],
    "retroarch": ["retroarch"],
    "ppsspp": ["ppsspp"],
    "prismlauncher": ["prismlauncher"],
    "okular": ["okular"],
    "kate": ["kate"],
    "pinta": ["pinta"],
    "freecad": ["freecad"],
    "kdenlive": ["kdenlive"],
    "audacity": ["audacity"],
    "calibre": ["calibre"],
    "godotengine": ["godot"],
    "zed": ["zed"],
    "thunderbird": ["thunderbird"],
    "bitwarden": ["bitwarden"],
    "nextcloud": ["nextcloud-client"],
    "keepassxc": ["keepassxc"],
    "dbeavercommunity": ["dbeaver"],
    "foliate": ["foliate"],
    "pdfarranger": ["pdfarranger"],
    "brave": ["brave-bin", "brave"],
    "bottles": ["bottles"],
    "goverlay": ["goverlay"],
    "mangohud": ["mangohud"],
}

KNOWN_AUR_PKG_ALIASES: dict[str, str] = {
    "googlechrome": "google-chrome",
    "visualstudioCode": "visual-studio-code-bin",
    "visualstudiocode": "visual-studio-code-bin",
    "vscodium": "vscodium-bin",
    "spotify": "spotify",
    "brave": "brave-bin",
    "heroic": "heroic-games-launcher-bin",
    "heroicgameslauncher": "heroic-games-launcher-bin",
    "protonupqt": "protonup-qt",
    "bambustudio": "bambustudio-bin",
    "orcaslicer": "orca-slicer-bin",
    "onlyofficedesktopeditors": "onlyoffice-bin",
    "wpsoffice": "wps-office",
    "androidstudio": "android-studio",
    "arduinoidev2": "arduino-ide-bin",
    "podmandesktop": "podman-desktop-bin",
    "upscayl": "upscayl-bin",
    "balenaetcher": "balena-etcher",
    "zenbrowser": "zen-browser-bin",
    "cursor": "cursor-bin",
    "1password": "1password",
    "logseq": "logseq-desktop-bin",
    "vesktop": "vesktop-bin",
    "vencord": "vesktop-bin",
    "bottles": "bottles",
}

CURATED_AUR_POOL: list[str] = sorted(set(KNOWN_AUR_PKG_ALIASES.values()))

# Preferred primary source hints so storefront shelves naturally present a rich multi-source mix!
PREFER_NATIVE_KEYS = {
    "firefox", "vlc", "steam", "blender", "gimp", "gnuimagemanipulationprogram",
    "libreoffice", "inkscape", "kate", "okular", "lutris", "retroarch", "kdenlive",
    "audacity", "obsstudio", "zed", "godotengine", "calibre", "keepassxc", "thunderbird",
}
PREFER_APPIMAGE_KEYS = {
    "obsidian", "krita", "freecad", "orcaslicer", "bambustudio", "upscayl",
    "balenaetcher", "logseq", "coolretroterm", "freetube", "joplin", "standardnotes",
    "appflowy", "githubdesktop", "beeper", "arcademanager",
}
PREFER_AUR_KEYS = {
    "googlechrome", "visualstudiocode", "spotify", "brave", "vscodium",
    "onlyofficedesktopeditors", "wpsoffice", "androidstudio", "arduinoidev2",
    "podmandesktop", "cursor", "zenbrowser",
}


def _norm_store_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _get_native_package_index() -> dict[str, tuple[str, str, bool]]:
    """Fast local index of native repository packages -> {pkg_name_lower: (repo, version, installed)}."""
    global _NATIVE_INDEX_CACHE
    now = time.time()
    if _NATIVE_INDEX_CACHE is not None and (now - _NATIVE_INDEX_CACHE[0]) < 300:
        return _NATIVE_INDEX_CACHE[1]

    idx: dict[str, tuple[str, str, bool]] = {}
    fam = detect_distro_family()
    if fam == "arch" and shutil.which("pacman"):
        try:
            r = subprocess.run(["pacman", "-Sl"], capture_output=True, text=True, timeout=8)
            for line in r.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    repo, pkg, ver = parts[0], parts[1].lower(), parts[2]
                    inst = len(parts) >= 4 and "installed" in parts[3]
                    # Prefer cachyos/extra repo or installed status
                    prev = idx.get(pkg)
                    if prev is None or (inst and not prev[2]) or ("cachyos" in repo and "cachyos" not in prev[0]):
                        idx[pkg] = (repo, ver, inst)
        except Exception:
            pass
    elif fam == "opensuse" and shutil.which("rpm"):
        try:
            r = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}\n"], capture_output=True, text=True, timeout=8)
            for line in r.stdout.splitlines():
                if "\t" in line:
                    n, v = line.split("\t", 1)
                    idx[n.strip().lower()] = ("openSUSE", v.strip(), True)
        except Exception:
            pass

    _NATIVE_INDEX_CACHE = (now, idx)
    return idx


def _get_appimage_catalog_index() -> dict[str, dict]:
    """Build normalized index from cached AppImageHub + AM catalogs (~3,400 apps, ~20ms)."""
    idx: dict[str, dict] = {}
    try:
        for it in load_appimagehub_catalog(ttl_hours=24):
            nk = _norm_store_key(str(it.get("name") or ""))
            if len(nk) >= 3 and nk not in idx:
                idx[nk] = {
                    "kind": "hub",
                    "name": it["name"],
                    "repo": it["repo"],
                    "desc": it.get("description") or "",
                    "icon": it.get("icon") or "",
                    "homepage": it.get("homepage") or f"https://github.com/{it['repo']}",
                }
    except Exception:
        pass
    try:
        for it in load_am_catalog(ttl_hours=24):
            nk = _norm_store_key(str(it.get("name") or ""))
            if len(nk) >= 3 and nk not in idx:
                idx[nk] = {
                    "kind": "am",
                    "name": it["name"],
                    "am_name": it["name"],
                    "desc": it.get("description") or "",
                    "icon": "",
                    "homepage": "https://portable-linux-apps.github.io/",
                }
    except Exception:
        pass
    return idx


def _fetch_curated_aur_map() -> dict[str, AppItem]:
    """Fetch real AUR votes, versions & deps for curated popular AUR apps in ONE fast RPC call (cached 12h)."""
    if detect_distro_family() != "arch":
        return {}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / "aur_featured.json"
    raw_list: list[dict] = []
    if cache_file.is_file() and (time.time() - cache_file.stat().st_mtime) < 43200:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, list):
                raw_list = cached
        except Exception:
            pass
    if not raw_list:
        try:
            qs = "&".join(f"arg[]={urllib.parse.quote(p)}" for p in CURATED_AUR_POOL)
            url = f"https://aur.archlinux.org/rpc/v5/info?{qs}"
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            raw_list = data.get("results") or [] if isinstance(data, dict) else []
            if raw_list:
                cache_file.write_text(json.dumps(raw_list), encoding="utf-8")
        except Exception:
            raw_list = []

    installed_aur = _installed_foreign_pacman()
    aur_h = detect_aur_helper()
    out: dict[str, AppItem] = {}
    for r in raw_list:
        pname = str(r.get("Name") or "")
        if not pname:
            continue
        votes = int(r.get("NumVotes") or 0)
        pop = float(r.get("Popularity") or 0.0)
        ver = str(r.get("Version") or "")
        desc = str(r.get("Description") or f"AUR package ({pname})")
        url_hp = str(r.get("URL") or f"https://aur.archlinux.org/packages/{pname}")
        out[pname.lower()] = AppItem(
            id=f"aur:{pname}",
            name=pname,
            summary=desc,
            version=ver,
            source_type="aur",
            source_label=f"AUR · {aur_h}",
            repo_or_remote="AUR",
            install_ref=pname,
            installed=pname in installed_aur,
            homepage_url=url_hp,
            icon_name=re.sub(r"-(bin|git|appimage)$", "", pname.lower()),
            developer=str(r.get("Maintainer") or "AUR Community"),
            rating=rating_from_aur_votes(votes, pop),
            downloads=votes,
            downloads_label=f"▲ {format_compact_number(votes)} votes" if votes else "AUR",
            dependencies=list(r.get("Depends") or []),
            optional_dependencies=list(r.get("OptDepends") or []),
            license_name=", ".join(r.get("License") or []) if isinstance(r.get("License"), list) else "",
            arch=get_system_arch(),
            extra={"votes": votes, "popularity": pop},
        )
    return out


def _build_mixed_storefront_shelf(
    fp_items: list[AppItem],
    native_idx: dict[str, tuple[str, str, bool]],
    ai_idx: dict[str, dict],
    aur_map: dict[str, AppItem],
) -> list[AppItem]:
    """Attach Native/AppImage/AUR alternates to each shelf app & mix primary formats naturally."""
    d = get_distro_info()
    native_type = d["native_type"]
    native_label = d["native_label"]
    mixed: list[AppItem] = []

    for fp in fp_items:
        nk = _norm_store_key(fp.name)
        fp_tail = _norm_store_key(fp.install_ref.rsplit(".", 1)[-1]) if fp.install_ref else ""

        # 1) Find matching Native package (Pacman / CachyOS or openSUSE)
        native_item: AppItem | None = None
        cand_names = list(KNOWN_NATIVE_PKG_ALIASES.get(nk, []))
        if fp_tail and fp_tail not in cand_names:
            cand_names.append(fp_tail)
        if nk and nk not in cand_names:
            cand_names.append(nk)
        for cn in cand_names:
            hit = native_idx.get(cn.lower())
            if hit:
                repo, ver, inst = hit
                native_item = AppItem(
                    id=f"{native_type}:{cn}",
                    name=fp.name,
                    summary=fp.summary,
                    version=ver,
                    source_type=native_type,
                    source_label=f"{native_label} · {repo}",
                    repo_or_remote=repo,
                    install_ref=cn,
                    installed=inst,
                    homepage_url=fp.homepage_url,
                    icon_url=fp.icon_url,
                    icon_name=cn,
                    developer=fp.developer,
                    rating=max(fp.rating, 4.6),
                    downloads=fp.downloads,
                    downloads_label=fp.downloads_label or f"Official · {repo}",
                    verified=True,
                    category=fp.category,
                    license_name=fp.license_name,
                    description=fp.description,
                    arch=get_system_arch(),
                    extra={"flathub_app_id": fp.install_ref},
                )
                break

        # 2) Find matching AppImage (AppImageHub / AM)
        ai_item: AppItem | None = None
        ai_hit = ai_idx.get(nk) or ai_idx.get(fp_tail)
        if ai_hit:
            if ai_hit["kind"] == "hub":
                ai_item = AppItem(
                    id=f"appimage:hub:{ai_hit['repo'].lower()}",
                    name=fp.name,
                    summary=fp.summary or ai_hit["desc"],
                    version="Latest",
                    source_type="appimage",
                    source_label="AppImage · AppImageHub",
                    repo_or_remote="AppImageHub",
                    install_ref=ai_hit["repo"],
                    installed=False,
                    homepage_url=ai_hit["homepage"],
                    icon_url=fp.icon_url or ai_hit["icon"],
                    icon_name=fp.icon_name or nk,
                    developer=fp.developer or ai_hit["repo"].split("/")[0],
                    rating=fp.rating or 4.6,
                    downloads=fp.downloads,
                    downloads_label=fp.downloads_label or "AppImageHub",
                    verified=fp.verified,
                    category=fp.category,
                    license_name=fp.license_name,
                    description=fp.description,
                    arch=get_system_arch(),
                    extra={"flathub_app_id": fp.install_ref, "repo": ai_hit["repo"]},
                )
            else:
                am_n = ai_hit["am_name"]
                ai_item = AppItem(
                    id=f"appimage:am:{am_n.lower()}",
                    name=fp.name,
                    summary=fp.summary or ai_hit["desc"],
                    version="Latest",
                    source_type="appimage",
                    source_label="AppImage · Portable Apps",
                    repo_or_remote="Portable Apps",
                    install_ref=f"am:{am_n}",
                    installed=False,
                    homepage_url=fp.homepage_url or ai_hit["homepage"],
                    icon_url=fp.icon_url,
                    icon_name=fp.icon_name or am_n.lower(),
                    developer=fp.developer or "Portable Linux Apps",
                    rating=fp.rating or 4.5,
                    downloads=fp.downloads,
                    downloads_label=fp.downloads_label or "Portable Apps",
                    verified=fp.verified,
                    category=fp.category,
                    license_name=fp.license_name,
                    description=fp.description,
                    arch=get_system_arch(),
                    extra={"flathub_app_id": fp.install_ref, "am_name": am_n},
                )

        # 3) Find matching AUR package (on Arch/CachyOS)
        aur_item: AppItem | None = None
        aur_pkg = KNOWN_AUR_PKG_ALIASES.get(nk) or KNOWN_AUR_PKG_ALIASES.get(fp_tail)
        if aur_pkg and aur_pkg.lower() in aur_map:
            base_aur = aur_map[aur_pkg.lower()]
            aur_item = AppItem(
                id=base_aur.id,
                name=fp.name,
                summary=fp.summary or base_aur.summary,
                version=base_aur.version,
                source_type="aur",
                source_label=base_aur.source_label,
                repo_or_remote="AUR",
                install_ref=base_aur.install_ref,
                installed=base_aur.installed,
                homepage_url=base_aur.homepage_url,
                icon_url=fp.icon_url,
                icon_name=base_aur.icon_name,
                developer=fp.developer or base_aur.developer,
                rating=max(fp.rating, base_aur.rating),
                downloads=fp.downloads or base_aur.downloads,
                downloads_label=base_aur.downloads_label or fp.downloads_label,
                verified=False,
                category=fp.category,
                license_name=base_aur.license_name or fp.license_name,
                description=fp.description or base_aur.summary,
                dependencies=list(base_aur.dependencies),
                optional_dependencies=list(base_aur.optional_dependencies),
                arch=get_system_arch(),
                extra={**base_aur.extra, "flathub_app_id": fp.install_ref},
            )

        # Pick the best primary display format so shelves show a natural multi-source mix!
        variants = [v for v in (native_item, fp, ai_item, aur_item) if v is not None]
        primary = fp
        if nk in PREFER_APPIMAGE_KEYS and ai_item is not None:
            primary = ai_item
        elif nk in PREFER_AUR_KEYS and aur_item is not None:
            primary = aur_item
        elif native_item is not None and (nk in PREFER_NATIVE_KEYS or (native_item.installed and not fp.installed)):
            primary = native_item

        # Wire all sibling formats as alternates on EVERY variant so switching back & forth works!
        for v in variants:
            v.alternates = [o for o in variants if o.id != v.id]
        mixed.append(primary)
    return mixed


def _build_curated_appimage_shelf(ai_idx: dict[str, dict], native_idx: dict[str, tuple[str, str, bool]], aur_map: dict[str, AppItem]) -> list[AppItem]:
    """Build a dedicated curated AppImages shelf with reliable crisp icons from Flathub CDN & AppImageHub."""
    featured = [
        ("Obsidian", "obsidian", "Markdown knowledge base & second brain", 4.9, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/md.obsidian.Obsidian.png"),
        ("Upscayl", "upscayl", "Free and open-source AI image upscaler", 4.8, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/org.upscayl.Upscayl.png"),
        ("OrcaSlicer", "orcaslicer", "G-code generator for modern 3D printers", 4.8, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/io.github.softfever.OrcaSlicer.png"),
        ("FreeCAD", "freecad", "Open-source parametric 3D CAD modeler", 4.8, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/org.freecad.FreeCAD.png"),
        ("balenaEtcher", "etcher", "Flash OS images to SD cards & USB drives safely", 4.7, "AppImageHub", ""),
        ("Krita", "krita", "Professional digital painting & illustration studio", 4.8, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/org.kde.krita.png"),
        ("FreeTube", "freetube", "Private desktop YouTube client without tracking", 4.8, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/io.freetubeapp.FreeTube.png"),
        ("Cool Retro Term", "coolretroterm", "CRT terminal emulator with vintage effects", 4.7, "AppImageHub", ""),
        ("Joplin", "joplin", "Encrypted note-taking & to-do application", 4.7, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/net.cozic.joplin_desktop.png"),
        ("Logseq", "logseq", "Privacy-first outliner & knowledge graph", 4.7, "AppImageHub", "https://dl.flathub.org/media/icons/128x128/com.logseq.Logseq.png"),
    ]
    items: list[AppItem] = []
    for display, key, fallback_desc, rating, tag, fallback_icon in featured:
        hit = ai_idx.get(key) or ai_idx.get(_norm_store_key(display))
        if not hit:
            continue
        is_hub = hit["kind"] == "hub"
        it = AppItem(
            id=f"appimage:{'hub' if is_hub else 'am'}:{hit.get('repo', hit.get('am_name', key)).lower()}",
            name=display,
            summary=hit.get("desc") or fallback_desc,
            version="Latest",
            source_type="appimage",
            source_label="AppImage · AppImageHub" if is_hub else "AppImage · Portable Apps",
            repo_or_remote="AppImageHub" if is_hub else "Portable Apps",
            install_ref=hit["repo"] if is_hub else f"am:{hit['am_name']}",
            installed=False,
            homepage_url=hit.get("homepage") or "",
            icon_url=fallback_icon or hit.get("icon") or "",
            icon_name=key,
            developer=(hit.get("repo", "").split("/")[0] if is_hub else "Portable Linux Apps"),
            rating=rating,
            downloads_label=tag,
            arch=get_system_arch(),
            extra={"repo": hit.get("repo", ""), "am_name": hit.get("am_name", "")},
        )
        # Attach AUR/Native alternates if available
        alts: list[AppItem] = []
        nk = _norm_store_key(display)
        for cn in KNOWN_NATIVE_PKG_ALIASES.get(nk, [key]):
            nh = native_idx.get(cn.lower())
            if nh:
                d = get_distro_info()
                alts.append(
                    AppItem(
                        id=f"{d['native_type']}:{cn}",
                        name=display,
                        summary=it.summary,
                        version=nh[1],
                        source_type=d["native_type"],
                        source_label=f"{d['native_label']} · {nh[0]}",
                        repo_or_remote=nh[0],
                        install_ref=cn,
                        installed=nh[2],
                        icon_url=it.icon_url,
                        icon_name=cn,
                        rating=rating,
                        downloads_label=f"Official · {nh[0]}",
                        verified=True,
                    )
                )
                break
        aur_pkg = KNOWN_AUR_PKG_ALIASES.get(nk)
        if aur_pkg and aur_pkg.lower() in aur_map:
            alts.append(aur_map[aur_pkg.lower()])
        it.alternates = alts
        items.append(it)
    return items[:8]


def load_storefront_section(section: str) -> dict[str, list[AppItem]]:
    """Load rich multi-source macOS App Store shelves (Native + Flatpak + AppImage + AUR)."""
    installed_fp = _installed_flatpak_ids()
    native_idx = _get_native_package_index()
    ai_idx = _get_appimage_catalog_index()
    aur_map = _fetch_curated_aur_map()

    raw_shelves: dict[str, list[AppItem]] = {}
    if section == "discover":
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_pop = pool.submit(fetch_flathub_collection, "popular", 12, 12, installed_fp)
            f_tr = pool.submit(fetch_flathub_collection, "trending", 12, 12, installed_fp)
            f_game = pool.submit(fetch_flathub_collection, "category/Game", 8, 12, installed_fp)
            raw_shelves["Popular Right Now"] = f_pop.result()
            raw_shelves["Trending This Week"] = f_tr.result()
            raw_shelves["Top Gaming Picks"] = f_game.result()
    elif section == "create":
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_g = pool.submit(fetch_flathub_collection, "category/Graphics", 12, 12, installed_fp)
            f_av = pool.submit(fetch_flathub_collection, "category/AudioVideo", 12, 12, installed_fp)
            raw_shelves["Graphics & Design"] = f_g.result()
            raw_shelves["Audio, Video & Streaming"] = f_av.result()
    elif section == "play":
        raw_shelves["Games & Launchers"] = fetch_flathub_collection("category/Game", 20, 12, installed_fp)
    elif section == "work":
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_o = pool.submit(fetch_flathub_collection, "category/Office", 12, 12, installed_fp)
            f_n = pool.submit(fetch_flathub_collection, "category/Network", 12, 12, installed_fp)
            raw_shelves["Office & Productivity"] = f_o.result()
            raw_shelves["Browsers, Mail & Communication"] = f_n.result()
    elif section == "develop":
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_d = pool.submit(fetch_flathub_collection, "category/Development", 12, 12, installed_fp)
            f_u = pool.submit(fetch_flathub_collection, "category/Utility", 12, 12, installed_fp)
            raw_shelves["Developer Tools & IDEs"] = f_d.result()
            raw_shelves["System Utilities"] = f_u.result()

    shelves: dict[str, list[AppItem]] = {}
    fh_icon_map: dict[str, str] = {}
    for title, items in raw_shelves.items():
        for it in items:
            if it.icon_url:
                if it.install_ref:
                    fh_icon_map.setdefault(it.install_ref.lower(), it.icon_url)
                fh_icon_map.setdefault(it.name.lower(), it.icon_url)
        shelves[title] = _build_mixed_storefront_shelf(items, native_idx, ai_idx, aur_map)
    for k, ai_meta in ai_idx.items():
        if isinstance(ai_meta, dict) and ai_meta.get("icon"):
            fh_icon_map.setdefault(k.lower(), str(ai_meta["icon"]))

    if section == "discover":
        ai_shelf = _build_curated_appimage_shelf(ai_idx, native_idx, aur_map)
        nix_shelf = build_nix_storefront_shelf("discover", flathub_icon_map=fh_icon_map) if (load_config().get("include_nix_search", True) or detect_distro_family() == "nixos") else []
        snap_shelf = build_snap_storefront_shelf("discover", flathub_icon_map=fh_icon_map) if should_show_snaps() else []
        pwa_shelf = build_pwa_storefront_shelf("discover")
        ordered: dict[str, list[AppItem]] = {}
        for k, v in shelves.items():
            ordered[k] = v
            if k == "Popular Right Now":
                if ai_shelf:
                    ordered["Featured Portable AppImages"] = ai_shelf
                if pwa_shelf:
                    ordered["Featured Web Apps (PWA · Helium / LibreWolf)"] = pwa_shelf
                if nix_shelf:
                    ordered["Featured Nixpkgs Apps (Reproducible)"] = nix_shelf
                if snap_shelf:
                    ordered["Featured Snap Apps"] = snap_shelf
        shelves = ordered
    else:
        pwa_shelf = build_pwa_storefront_shelf(section)
        if pwa_shelf:
            shelves["Web Apps (PWA · Helium / LibreWolf)"] = pwa_shelf
        if load_config().get("include_nix_search", True) or detect_distro_family() == "nixos":
            nix_shelf = build_nix_storefront_shelf(section, flathub_icon_map=fh_icon_map)
            if nix_shelf:
                shelves["Featured Nixpkgs Picks"] = nix_shelf
        if should_show_snaps():
            snap_shelf = build_snap_storefront_shelf(section, flathub_icon_map=fh_icon_map)
            if snap_shelf:
                shelves["Featured Snap Picks"] = snap_shelf
    return shelves


def get_item_dependencies(item: AppItem) -> tuple[list[str], list[str], str]:
    """Fetch (required_deps, optional_deps, runtime_info) for Pacman, AUR, RPM, Flatpak, or AppImage."""
    req_deps: list[str] = list(item.dependencies)
    opt_deps: list[str] = list(item.optional_dependencies)
    runtime_info: str = item.runtime_info

    if item.source_type == "pacman" and shutil.which("pacman") and not req_deps:
        try:
            r = subprocess.run(["pacman", "-Si", item.install_ref], capture_output=True, text=True, timeout=8)
            cur_field = ""
            for line in r.stdout.splitlines():
                if ":" in line and not line.startswith(" "):
                    k, v = line.split(":", 1)
                    cur_field = k.strip()
                    val = v.strip()
                    if cur_field == "Depends On" and val and val != "None":
                        req_deps.extend(val.split())
                    elif cur_field == "Optional Deps" and val and val != "None":
                        opt_deps.append(val)
                elif line.startswith(" ") and cur_field == "Optional Deps":
                    val = line.strip()
                    if val:
                        opt_deps.append(val)
            runtime_info = f"Native Arch / CachyOS package ({item.repo_or_remote or 'official repo'})"
        except Exception:
            pass

    elif item.source_type == "aur" and not req_deps:
        try:
            url = f"https://aur.archlinux.org/rpc/v5/info?arg[]={urllib.parse.quote(item.install_ref)}"
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            res = (data.get("results") or [])
            if res and isinstance(res[0], dict):
                r0 = res[0]
                req_deps = list(r0.get("Depends") or [])
                opt_deps = list(r0.get("OptDepends") or [])
                mdeps = list(r0.get("MakeDepends") or [])
                if mdeps:
                    opt_deps.extend([f"{m} (build dependency)" for m in mdeps[:8]])
            runtime_info = f"AUR community build via {detect_aur_helper()} (built & installed as native package)"
        except Exception:
            pass

    elif item.source_type == "rpm" and shutil.which("zypper") and not req_deps:
        try:
            r = subprocess.run(
                ["zypper", "--non-interactive", "info", "--requires", item.install_ref],
                capture_output=True,
                text=True,
                timeout=10,
            )
            in_req = False
            for line in r.stdout.splitlines():
                if line.strip().startswith("Requires"):
                    in_req = True
                    continue
                if in_req:
                    s = line.strip()
                    if not s or ":" in s:
                        in_req = False
                        continue
                    if not s.startswith(("rpmlib(", "/")):
                        req_deps.append(s)
            runtime_info = f"Native openSUSE RPM ({item.repo_or_remote or 'openSUSE'})"
        except Exception:
            pass

    elif item.source_type == "flatpak" and shutil.which("flatpak") and not runtime_info:
        try:
            remote = item.repo_or_remote or "flathub"
            r = subprocess.run(
                ["flatpak", "remote-info", remote, item.install_ref],
                capture_output=True,
                text=True,
                timeout=10,
            )
            rt = ""
            dl_sz = ""
            inst_sz = ""
            for line in r.stdout.splitlines():
                s = line.strip()
                if s.startswith("Runtime:"):
                    rt = s.split(":", 1)[1].strip()
                elif s.startswith("Download:"):
                    dl_sz = s.split(":", 1)[1].strip()
                elif s.startswith("Installed:"):
                    inst_sz = s.split(":", 1)[1].strip()
            if rt:
                req_deps.append(f"Flatpak Runtime: {rt}")
            parts = [p for p in (f"Download: {dl_sz}" if dl_sz else "", f"Installed: {inst_sz}" if inst_sz else "") if p]
            runtime_info = "Sandboxed Flatpak container" + (f" ({', '.join(parts)})" if parts else "")
        except Exception:
            runtime_info = "Sandboxed Flatpak container (runtime managed automatically by Flatpak)"

    elif item.source_type == "apt" and not req_deps:
        req_deps, opt_deps, runtime_info = get_apt_dependencies(item.install_ref)

    elif item.source_type == "dnf" and not req_deps:
        req_deps, opt_deps, runtime_info = get_dnf_dependencies(item.install_ref)

    elif item.source_type == "pacstall" and not runtime_info:
        runtime_info = "Community Pacstall pacscript (built & installed as native .deb on Debian/Ubuntu)"

    elif item.source_type == "copr" and not runtime_info:
        runtime_info = f"Fedora COPR community repository ({item.repo_or_remote})"

    elif item.source_type in ("portage", "guru") and not runtime_info:
        runtime_info = f"Gentoo Portage ebuild ({item.install_ref}) — supports binary packages (--getbinpkg=y)"

    elif item.source_type in ("slackpkg", "sbo") and not runtime_info:
        runtime_info = "Slackware package / SlackBuilds.org script"

    elif item.source_type == "appimage":
        if not req_deps:
            req_deps = [
                "Self-contained bundle (libraries included inside the AppImage)",
                "fuse2 / libfuse2 (optional — Chameleon automatically falls back to extract-and-run)",
            ]
        if not runtime_info:
            origin = item.extra.get("repo") or item.repo_or_remote or "Portable AppImage"
            runtime_info = f"Portable single-file AppImage ({origin}) — no system library conflicts"

    return req_deps[:28], opt_deps[:20], runtime_info


def _populate_native_provenance(item: AppItem) -> None:
    """Extract last-updated build/release dates, repo packager & upstream URL from native/AppImage metadata."""
    stype = item.source_type
    if stype == "pwa":
        if action == "install":
            pwa_url = str(item.extra.get("pwa_url") or item.homepage_url or "")
            pwa_backend = str(item.extra.get("pwa_backend") or cfg.get("pwa_default_backend", "helium"))
            ok, msg = install_pwa(
                name=item.name,
                url=pwa_url,
                backend=pwa_backend,
                category=str(item.extra.get("pwa_category") or item.category or "work"),
                slug=str(item.extra.get("pwa_slug") or item.install_ref or ""),
                summary=item.summary,
                icon_url=item.icon_url,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                run_priv_cb=_run_privileged,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_pwa(str(item.extra.get("pwa_slug") or item.install_ref or item.name), log_cb=log_cb)
        return ok, msg, False

    if stype == "snap":
        if action == "install":
            classic = str(item.extra.get("confinement") or "").lower() == "classic"
            ok, msg = install_snap_package(
                item.install_ref or item.name,
                classic=classic,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                run_priv_cb=_run_privileged,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_snap_package(
            item.install_ref or item.name,
            log_cb=log_cb,
            proc_cb=proc_cb,
            run_priv_cb=_run_privileged,
        )
        return ok, msg, False

    if stype in ("nix", "nix_flake"):
        if action == "install":
            ok, msg = install_nix_package(
                item.install_ref or item.name,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_nix_package(
            item.install_ref or item.name,
            profile_key=str(item.extra.get("profile_key") or ""),
            log_cb=log_cb,
            proc_cb=proc_cb,
        )
        return ok, msg, False

    if stype == "appimage":
        repo = str(item.extra.get("repo") or "").strip()
        if repo and "/" in repo and not item.repo_maintainer:
            item.repo_maintainer = repo.split("/", 1)[0]
        pub = item.extra.get("published_at") or item.extra.get("last_updated_ts")
        if pub and not item.last_updated:
            lu, _ = format_last_updated(pub)
            if lu:
                item.last_updated = lu
        elif not item.last_updated and item.extra.get("file_path"):
            try:
                fp = Path(str(item.extra["file_path"]))
                if fp.is_file():
                    lu, _ = format_last_updated(int(fp.stat().st_mtime))
                    if lu:
                        item.last_updated = lu
            except Exception:
                pass
        return

    raw_info = ""
    if stype == "pacman" and shutil.which("pacman"):
        for flag in ("-Si", "-Qi"):
            try:
                r = subprocess.run(["pacman", flag, item.install_ref], capture_output=True, text=True, timeout=10)
                if r.returncode == 0 and r.stdout.strip():
                    raw_info = r.stdout
                    break
            except Exception:
                pass
    elif stype == "rpm":
        if shutil.which("rpm") and item.installed:
            try:
                r = subprocess.run(
                    ["rpm", "-qi", item.install_ref],
                    capture_output=True, text=True, timeout=8,
                )
                if r.returncode == 0 and r.stdout.strip():
                    raw_info = r.stdout
            except Exception:
                pass
        if not raw_info and shutil.which("zypper"):
            try:
                r = subprocess.run(
                    ["zypper", "--non-interactive", "--no-refresh", "info", item.install_ref],
                    capture_output=True, text=True, timeout=12,
                )
                if r.returncode == 0 and r.stdout.strip():
                    raw_info = r.stdout
            except Exception:
                pass
    elif stype == "apt" and shutil.which("apt-cache"):
        try:
            r = subprocess.run(["apt-cache", "show", item.install_ref], capture_output=True, text=True, timeout=8)
            if r.returncode == 0 and r.stdout.strip():
                raw_info = r.stdout.split("\n\n", 1)[0]
        except Exception:
            pass
    elif stype == "dnf" and shutil.which("dnf"):
        try:
            r = subprocess.run(["dnf", "info", item.install_ref], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                raw_info = r.stdout
        except Exception:
            pass

    if not raw_info:
        return
    if not item.description and stype in ("rpm", "pacman", "apt", "dnf"):
        item.description = raw_info.strip()

    for line in raw_info.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        kl = k.strip().lower()
        val = v.strip()
        if not val or val.lower() in ("none", "unknown", "unknown packager"):
            continue
        if kl in ("build date", "built", "date") and not item.last_updated:
            lu, _ = format_last_updated(val)
            if lu:
                item.last_updated = lu
                item.extra["build_date"] = val
        elif kl in ("packager", "maintainer", "vendor") and not item.repo_maintainer:
            item.repo_maintainer = val
        elif kl in ("url", "homepage"):
            if not item.homepage_url:
                item.homepage_url = val
            if not item.upstream_author:
                item.upstream_author = extract_upstream_owner_from_url(val)


def enrich_item_detail(item: AppItem) -> AppItem:
    """Populate full description, dependencies, total downloads, provenance, security & screenshots for Detail view."""
    fh_id = item.install_ref if item.source_type == "flatpak" else str(item.extra.get("flathub_app_id") or "")
    if not fh_id:
        for alt in item.alternates:
            if alt.source_type == "flatpak" and alt.install_ref:
                fh_id = alt.install_ref
                break
    if fh_id:
        det = fetch_flathub_app_detail(fh_id)
        if det:
            if det.get("description") and not item.description:
                item.description = det["description"]
            if det.get("icon") and (not item.icon_url or is_generic_fallback_icon(item.icon_url) or "dl.flathub.org/repo/appstream/" in item.icon_url):
                item.icon_url = str(det["icon"])
            if det.get("screenshots"):
                item.screenshots = det["screenshots"]
                item.extra["screenshots_source"] = "Flathub AppStream"
            if det.get("developer") and not item.developer:
                item.developer = det["developer"]
            if det.get("license") and not item.license_name:
                item.license_name = det["license"]
            if det.get("version") and item.version in ("", "Latest"):
                item.version = det["version"]
            if det.get("upstream_homepage"):
                item.extra["upstream_homepage"] = det["upstream_homepage"]
            if item.source_type == "flatpak":
                if "verified" in det:
                    item.verified = bool(det["verified"])
                if det.get("last_updated_ts"):
                    lu_s, _ = format_last_updated(det["last_updated_ts"])
                    if lu_s:
                        item.last_updated = lu_s
                        item.extra["last_updated_ts"] = det["last_updated_ts"]
                if det.get("developer") and not item.upstream_author:
                    item.upstream_author = det["developer"]
                if item.verified:
                    item.repo_maintainer = det.get("verification_login") or det.get("verification_website") or det.get("developer") or item.repo_maintainer
                    item.owner_mismatch = False
                elif item.upstream_author:
                    item.repo_maintainer = "Flathub Community (Unverified)"
                    item.owner_mismatch = True
            if det.get("installs_total"):
                item.extra["installs_total"] = det["installs_total"]
                if item.source_type == "flatpak" or not item.downloads_label:
                    item.downloads_label = f"{format_compact_number(det['installs_total'])} total"
            if det.get("installs_last_month"):
                item.downloads = det["installs_last_month"]
                if item.rating <= 0:
                    item.rating = rating_from_monthly_installs(det["installs_last_month"], verified=True)

    # Extract native/AppImage last-updated, packager & upstream URL BEFORE security/ownership audit!
    try:
        _populate_native_provenance(item)
    except Exception:
        pass
    if not item.icon_url and item.homepage_url:
        item.icon_url = resolve_origin_icon_url(homepage_url=item.homepage_url)

    # Always populate package dependencies & runtime info!
    req_d, opt_d, rt = get_item_dependencies(item)
    if req_d:
        item.dependencies = req_d
    if opt_d:
        item.optional_dependencies = opt_d
    if rt:
        item.runtime_info = rt

    # Populate live CVE security score + AUR/OPI/Pacstall audits + ownership + repo advisories & news!
    try:
        item.extra["security_report"] = fetch_security_for_item(item)
    except Exception:
        pass

    if not item.description and item.source_type in ("rpm", "pacman", "aur", "apt", "dnf"):
        item.description = get_native_pkg_details(item) or item.summary

    # Multi-tier screenshot sourcing for ALL apps (Flathub -> AppImageHub -> GitHub README
    # -> Snapcraft -> Official Homepage -> Web Preview fallback)
    if not item.screenshots:
        try:
            allow_web = bool(load_config().get("fetch_web_screenshots", True))
            shots, src_label = fetch_app_screenshots(item, allow_web_fallback=allow_web, max_shots=5)
            if shots:
                item.screenshots = shots
                if src_label:
                    item.extra["screenshots_source"] = src_label
        except Exception:
            pass
    item.extra["detail_enriched"] = True
    return item


def execute_dependency_resolution(
    option: DependencyResolutionOption,
    item: AppItem,
    cfg: dict,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
) -> tuple[bool, str, bool]:
    """Execute a user-selected YaST-style dependency resolution option safely."""
    kind = option.action_kind
    payload = option.action_payload or {}

    if kind == "cancel":
        return False, "Installation cancelled by user (system unchanged).", False

    if kind == "keep_existing":
        pkgs = ", ".join(payload.get("conflict_pkgs") or [])
        return False, f"Kept existing installed package ({pkgs}) — no changes made.", False

    if kind == "replace_conflict":
        target = payload.get("target_item") if isinstance(payload.get("target_item"), AppItem) else item
        conflict_pkgs = payload.get("conflict_pkgs") or []
        names_s = ", ".join(conflict_pkgs)
        if target.source_type == "aur":
            aur_helper = detect_aur_helper()
            if not shutil.which(aur_helper):
                return False, "Neither yay nor paru is installed for AUR builds.", False
            env = _yay_env()
            auth_ok, auth_err = _preauth_sudo_askpass(env, log_cb=log_cb)
            if not auth_ok:
                return False, f"AUR authentication failed: {auth_err}", False
            if log_cb:
                log_cb(f"[*] Building AUR package '{target.install_ref}' & atomically replacing '{names_s}'…")
            tail: list[str] = []
            cmd = _build_aur_cmd(aur_helper, [target.install_ref], allow_replace=True)
            rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, env=env, idle_timeout=300, output_tail=tail)
            if rc == 0:
                return True, f"Replaced '{names_s}' with {target.name} via {aur_helper}!", False

            # yay/paru's --useask does not forward --ask=4 to the final `pacman -U` step.
            # Extract the already-built .pkg.tar.* file(s) and complete the atomic swap via pacman -U --ask=4!
            built_pkgs = _extract_built_aur_pkg_paths(tail, target.install_ref)
            if built_pkgs:
                if log_cb:
                    log_cb(
                        f"[*] Built package ready ({', '.join(Path(p).name for p in built_pkgs)}). "
                        f"Completing atomic swap of '{names_s}' via pacman -U --ask=4…"
                    )
                helper = find_pkg_helper()
                rc_swap = _run_privileged(
                    [helper, "pacman-replace-local", *built_pkgs],
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                )
                if rc_swap == 0:
                    return True, f"Atomically replaced '{names_s}' with {target.name}!", False
                return False, f"Atomic pacman swap failed for {target.name} (exit {rc_swap}).", False
            return False, f"Atomic AUR swap failed for {target.name}: {_extract_aur_failure_hint(tail, rc)}", False
        # Native pacman atomic replacement (--ask=4)
        helper = find_pkg_helper()
        if log_cb:
            log_cb(f"[*] Atomically replacing '{names_s}' with '{target.install_ref}' via pacman…")
        rc = _run_privileged([helper, "pacman-replace-install", target.install_ref], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if rc == 0:
            return True, f"Replaced '{names_s}' with {target.name}!", False
        return False, f"Atomic package swap failed (exit {rc}).", False

    if kind == "switch_alternate":
        alt = payload.get("alternate")
        if isinstance(alt, AppItem):
            if log_cb:
                log_cb(f"[*] Switching to conflict-free {alt.badge_meta['label']} edition of {alt.name}...")
            return execute_app_action("install", alt, cfg, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        return False, "Alternate package reference missing.", False

    helper = find_pkg_helper()

    if kind == "enable_repo":
        repo_id = str(payload.get("repo_id") or "")
        if not repo_id:
            return False, "Missing repository ID.", False
        if log_cb:
            log_cb(f"[*] Enabling supplemental repository '{payload.get('repo_name', repo_id)}'...")
        rc = _run_privileged([helper, "enable-repo", repo_id], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if rc != 0:
            return False, f"Failed to enable repository '{repo_id}' (exit {rc}).", False
        if log_cb:
            log_cb(f"[+] Repository enabled! Retrying installation of {item.name}...")
        return execute_app_action("install", item, cfg, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)

    if kind == "community_dep":
        dep = str(payload.get("dep") or "")
        stype = str(payload.get("source_type") or "")
        dep_item = AppItem(
            id=f"{stype}:{dep}",
            name=dep,
            summary=f"Dependency for {item.name}",
            version="Latest",
            source_type=stype,
            source_label=stype.upper(),
            install_ref=dep,
        )
        ok, msg, reb = execute_app_action("install", dep_item, cfg, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if not ok:
            return False, f"Could not resolve community dependency '{dep}': {msg}", reb
        if dep == item.install_ref:
            return True, f"Resolved dependencies & installed {item.name}!", reb
        if log_cb:
            log_cb(f"[+] Dependency '{dep}' installed! Retrying installation of {item.name}...")
        return execute_app_action("install", item, cfg, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)

    if kind == "repair_flag":
        h_act = str(payload.get("helper_action") or "")
        pkg = str(payload.get("pkg") or item.install_ref)
        if not h_act:
            return False, "Missing repair action.", False
        reboot_flag = [False]
        rc = _run_privileged([helper, h_act, pkg], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
        if rc == 0:
            return True, f"Resolved conflicts & installed {item.name}!", reboot_flag[0] or is_immutable_system()
        return False, f"Repair install exited with code {rc}.", reboot_flag[0]

    return execute_app_action("install", item, cfg, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)


def unified_search(query: str, sources: set[str], cfg: dict) -> list[AppItem]:
    q = query.strip()
    if not q:
        return []

    futures = {}
    results: list[AppItem] = []
    fh_meta: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_fh_meta = pool.submit(search_flathub_metadata, q, 24)
        if "rpm" in sources:
            futures[pool.submit(search_rpms, q)] = "rpm"
        if "pacman" in sources:
            futures[pool.submit(search_pacman, q)] = "pacman"
        if "apt" in sources:
            futures[pool.submit(search_apt, q)] = "apt"
        if "dnf" in sources:
            futures[pool.submit(search_dnf, q)] = "dnf"
        if "portage" in sources:
            futures[pool.submit(search_portage, q)] = "portage"
        if "slackpkg" in sources:
            futures[pool.submit(search_slackpkg, q)] = "slackpkg"
        if "flatpak" in sources:
            futures[pool.submit(search_flatpaks, q)] = "flatpak"
        if "appimage" in sources:
            futures[
                pool.submit(
                    search_appimages,
                    q,
                    bool(cfg.get("include_appimagehub", True)),
                    bool(cfg.get("include_am_catalog", True)),
                    bool(cfg.get("include_github_search", True)),
                    int(cfg.get("cache_ttl_hours", 24)),
                )
            ] = "appimage"
        if "opi" in sources:
            futures[pool.submit(search_opi, q)] = "opi"
        if "aur" in sources:
            futures[pool.submit(search_aur, q)] = "aur"
        if "pacstall" in sources:
            futures[pool.submit(search_pacstall, q)] = "pacstall"
        if "copr" in sources:
            futures[pool.submit(search_copr, q)] = "copr"
        if "guru" in sources:
            futures[pool.submit(search_guru, q)] = "guru"
        if "sbo" in sources:
            futures[pool.submit(search_sbo, q)] = "sbo"
        if "nix" in sources or (
            bool(cfg.get("include_nix_search", True)) and detect_distro_family() == "nixos"
        ):
            futures[pool.submit(search_nix, q)] = "nix"
            futures[pool.submit(search_third_party_nix_sources, q)] = "nix_flake"
        if "snap" in sources and should_show_snaps(cfg=cfg):
            futures[pool.submit(search_snaps, q, 25, None, cfg)] = "snap"
        if "pwa" in sources and bool(cfg.get("include_pwa_search", True)):
            futures[pool.submit(search_pwas, q)] = "pwa"

        for fut in as_completed(futures):
            try:
                results.extend(fut.result())
            except Exception:
                pass
        try:
            fh_meta = f_fh_meta.result(timeout=8)
        except Exception:
            fh_meta = {}

    _enrich_items_with_flathub(results, fh_meta)
    # Cross-format icon sharing: let Nix / native / community results reuse verified Flatpak/AppImage icons
    # for the same app, and ensure any remaining item with an origin homepage gets its origin site/repo icon.
    best_icons: dict[str, str] = {}
    for it in results:
        if it.icon_url and not is_generic_fallback_icon(it.icon_url) and "dl.flathub.org/repo/appstream/" not in it.icon_url:
            nk = re.sub(r"[^a-z0-9]+", "", re.sub(r"([_-](?:git|bin|appimage|desktop|qt6|qt5|qt|unwrapped|wayland|gtk)|_[0-9]+)$", "", it.name.lower()))
            if len(nk) >= 3:
                best_icons.setdefault(nk, it.icon_url)
    for it in results:
        nk = re.sub(r"[^a-z0-9]+", "", re.sub(r"([_-](?:git|bin|appimage|desktop|qt6|qt5|qt|unwrapped|wayland|gtk)|_[0-9]+)$", "", it.name.lower()))
        if nk in best_icons and (not it.icon_url or is_generic_fallback_icon(it.icon_url) or "dl.flathub.org/repo/appstream/" in it.icon_url):
            it.icon_url = best_icons[nk]
        elif not it.icon_url and it.homepage_url:
            it.icon_url = resolve_origin_icon_url(homepage_url=it.homepage_url)
    _attach_cross_source_alternates(results)

    qlow = q.lower()
    type_order = {"rpm": 0, "pacman": 0, "apt": 0, "dnf": 0, "portage": 0, "slackpkg": 0, "nix": 1, "flatpak": 1, "snap": 2, "appimage": 2, "pwa": 2, "opi": 3, "aur": 3}

    def sort_key(it: AppItem):
        nlow = it.name.lower()
        exact = 0 if nlow == qlow else (1 if nlow.startswith(qlow) else (2 if qlow in nlow else 3))
        return (exact, -it.downloads, type_order.get(it.source_type, 9), 0 if it.installed else 1, nlow)

    results.sort(key=sort_key)
    return results


def terminate_process_tree(proc: subprocess.Popen | None) -> None:
    """Cleanly terminate a subprocess AND all of its child build/sudo processes."""
    if proc is None or proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(pgid, signal.SIGKILL)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass


def _stream_cmd(
    cmd: list[str],
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    env: dict[str, str] | None = None,
    reboot_flag: list[bool] | None = None,
    idle_timeout: int = 0,
    output_tail: list[str] | None = None,
    stdin_secret: str | None = None,
) -> int:
    if log_cb:
        log_cb(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if stdin_secret is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        start_new_session=True,
    )
    if stdin_secret is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_secret + "\n")
            proc.stdin.flush()
        except Exception:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
    if proc_cb:
        proc_cb(proc)
    assert proc.stdout is not None

    last_activity = time.monotonic()
    fd = proc.stdout.fileno()
    timed_out = False

    while True:
        if idle_timeout > 0:
            rdy, _, _ = select.select([fd], [], [], 1.0)
            if not rdy:
                if proc.poll() is not None:
                    break
                if (time.monotonic() - last_activity) >= idle_timeout:
                    timed_out = True
                    if log_cb:
                        log_cb(
                            f"[!] Operation produced no output for {idle_timeout}s — "
                            "aborting stalled process to prevent hanging."
                        )
                    terminate_process_tree(proc)
                    break
                continue
        raw = proc.stdout.readline()
        if not raw:
            if proc.poll() is not None:
                break
            continue
        last_activity = time.monotonic()
        line = raw.rstrip("\r\n")
        if output_tail is not None and line.strip():
            output_tail.append(line.strip())
            if len(output_tail) > 25:
                del output_tail[:-25]
        if line.startswith("PROGRESS:"):
            parts = line.split(":", 2)
            if len(parts) >= 2 and parts[1].isdigit() and pct_cb:
                pct_cb(int(parts[1]))
            if len(parts) == 3 and log_cb:
                log_cb(parts[2])
        elif line == "REBOOT_RECOMMENDED=1":
            if reboot_flag is not None:
                reboot_flag[0] = True
        elif line.strip() and log_cb:
            log_cb(line)

    try:
        proc.stdout.close()
    except Exception:
        pass
    rc = proc.wait()
    return 124 if timed_out else rc


def _yay_env() -> dict[str, str]:
    return AUTH_SESSION.build_env(find_askpass_helper())


def _run_privileged(
    cmd: list[str],
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    reboot_flag: list[bool] | None = None,
    idle_timeout: int = 0,
    output_tail: list[str] | None = None,
) -> int:
    """Run a privileged command using Chameleon's unified single-password sudo session.

    Prompts for the password ONCE per session and carries across System, AUR, Flatpak,
    and Repository management. Automatically falls back to pkexec if sudo is unavailable.
    """
    askpass = find_askpass_helper()
    if AUTH_SESSION.sudo_available():
        ok, err = AUTH_SESSION.ensure_authenticated(askpass, log_cb=log_cb)
        if ok:
            env = AUTH_SESSION.build_env(askpass)
            secret = AUTH_SESSION.get_secret_for_stdin()
            if secret:
                # Pipe cached RAM credential directly into `sudo -S -p ""` — 100% SELinux, AppArmor & env_reset proof!
                return _stream_cmd(
                    ["sudo", "-S", "-p", "", *cmd],
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                    env=env,
                    reboot_flag=reboot_flag,
                    idle_timeout=idle_timeout,
                    output_tail=output_tail,
                    stdin_secret=secret,
                )
            return _stream_cmd(
                ["sudo", "-n", *cmd] if secret == "" else ["sudo", "-A", *cmd],
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                env=env,
                reboot_flag=reboot_flag,
                idle_timeout=idle_timeout,
                output_tail=output_tail,
            )
        if AUTH_SESSION.sudo_available():
            # User cancelled or wrong password 3 times — do not spam a second pkexec prompt
            if log_cb:
                log_cb(f"[!] {err}")
            return 126

    pkexec = shutil.which("pkexec")
    if pkexec:
        return _stream_cmd(
            [pkexec, *cmd],
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            reboot_flag=reboot_flag,
            idle_timeout=idle_timeout,
            output_tail=output_tail,
        )
    if log_cb:
        log_cb("[!] Neither sudo nor pkexec is available for privileged operations.")
    return 127


def _build_aur_cmd(helper: str, pkgs: list[str] | None = None, allow_replace: bool = False) -> list[str]:
    """Build a strictly non-interactive yay/paru command that never deadlocks on stdin."""
    if helper == "yay":
        base = [
            "yay",
            "-S" if pkgs else "-Sua",
            "--noconfirm",
            "--noprogressbar",
            "--noremovemake",
            "--answerdiff=None",
            "--answerclean=None",
            "--answeredit=None",
            "--answerupgrade=None",
            "--sudoflags=-A",
        ]
        if allow_replace:
            base.append("--useask")
        if pkgs:
            base.insert(2, "--aur")
            base.insert(3, "--needed")
            base.extend(pkgs)
        return base
    # paru
    base = [
        "paru",
        "-S" if pkgs else "-Sua",
        "--noconfirm",
        "--noprogressbar",
        "--skipreview",
        "--nobatchinstall",
        "--nosudoloop",
        "--sudoflags=-A",
    ]
    if allow_replace:
        base.append("--useask")
    if pkgs:
        base.insert(2, "--aur")
        base.insert(3, "--needed")
        base.extend(pkgs)
    return base


def _preauth_sudo_askpass(env: dict[str, str], log_cb: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """Authenticate once via Chameleon's unified single-password session agent."""
    askpass = find_askpass_helper()
    ok, msg = AUTH_SESSION.ensure_authenticated(askpass, log_cb=log_cb)
    if ok:
        # Refresh env dict in place so callers receive CHAMELEON_AUTH_SOCK & TOKEN
        env.update(AUTH_SESSION.build_env(askpass, env))
        return True, ""
    return False, msg


def _extract_aur_failure_hint(tail: list[str], rc: int) -> str:
    if rc == 124:
        return "timed out (no output for 4 min)"
    for line in reversed(tail):
        low = line.lower()
        if any(
            k in low
            for k in (
                "quit ",
                "is running",
                "conflict",
                "failed to commit",
                "could not resolve",
                "validity check",
                "failed to verify",
                "error:",
                "aborting",
            )
        ):
            if not low.startswith("error: command failed") and not low.startswith("errors occurred"):
                return line[:110]
    return f"exit code {rc}"


_PKG_TAR_PATH_RE = re.compile(r"(/[^\s\"'`\[\]]+\.pkg\.tar(?:\.[a-z0-9]+)?)", re.IGNORECASE)


def _extract_built_aur_pkg_paths(
    tail: list[str],
    pkg_name: str,
    cache_roots: list[Path] | None = None,
) -> list[str]:
    """Locate built `.pkg.tar.*` file(s) after an AUR helper fails at the `pacman -U` conflict step.

    Only returns paths when `tail` confirms a package-install / conflict failure so a
    `makepkg` build or checksum error can never install a stale cached archive.
    """
    joined_low = "\n".join(tail).lower()
    is_install_conflict = any(
        k in joined_low
        for k in ("error installing:", "in conflict", "conflicting dependencies", "conflicting packages")
    )
    if not is_install_conflict:
        return []

    found: list[str] = []
    seen: set[str] = set()

    def _add_if_valid(p_str: str) -> None:
        if not p_str or p_str.endswith(".sig") or p_str in seen:
            return
        try:
            if Path(p_str).is_file():
                seen.add(p_str)
                found.append(p_str)
        except Exception:
            pass

    # 1. Exact yay output: `-> error installing: [/path/a.pkg.tar.zst /path/b.pkg.tar.zst] - exit status 1`
    for line in reversed(tail):
        m = re.search(r"error installing:\s*\[([^\]]+)\]", line, re.IGNORECASE)
        if m:
            for p_str in _PKG_TAR_PATH_RE.findall(m.group(1)):
                _add_if_valid(p_str)
            if found:
                return found

    # 2. Any built `.pkg.tar.*` path mentioned directly in helper output
    for line in reversed(tail):
        for p_str in _PKG_TAR_PATH_RE.findall(line):
            _add_if_valid(p_str)
    if found:
        return found

    # 3. Fallback: locate freshly built package in yay/paru cache dir or PKGDEST
    if not pkg_name:
        return []
    if cache_roots is None:
        xdg_cache = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
        cache_roots = [
            xdg_cache / "yay" / pkg_name,
            xdg_cache / "paru" / "clone" / pkg_name,
        ]
        pkgdest = os.environ.get("PKGDEST", "").strip()
        if pkgdest:
            cache_roots.append(Path(pkgdest))

    candidates: list[Path] = []
    for root in cache_roots:
        try:
            if not root.is_dir():
                continue
            for fp in root.iterdir():
                if not fp.is_file():
                    continue
                nm = fp.name
                if nm.endswith(".sig"):
                    continue
                if re.search(r"\.pkg\.tar(\.[a-z0-9]+)?$", nm, re.IGNORECASE):
                    candidates.append(fp)
        except Exception:
            continue

    if not candidates:
        return []

    # Prefer non-debug packages whose filename starts with `<pkg_name>-`
    non_debug = [p for p in candidates if f"{pkg_name}-debug-" not in p.name and "-debug-" not in p.name]
    pool = non_debug or candidates
    exact = [p for p in pool if p.name.startswith(f"{pkg_name}-")]
    if exact:
        pool = exact
    pool.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [str(pool[0])]


def _run_aur_updates(
    helper: str,
    target_pkgs: list[str],
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    pct_start: int = 10,
    pct_end: int = 98,
) -> tuple[int, list[tuple[str, str]]]:
    """Update AUR packages one-by-one with upfront auth, stall watchdog, and failure isolation."""
    env = _yay_env()
    auth_ok, auth_err = _preauth_sudo_askpass(env, log_cb=log_cb)
    if not auth_ok:
        if log_cb:
            log_cb(f"[!] AUR update cancelled: {auth_err}")
        return 0, [("authentication", auth_err)]

    updated = 0
    failed: list[tuple[str, str]] = []
    total = max(1, len(target_pkgs))

    for idx, pkg in enumerate(target_pkgs, 1):
        if pct_cb:
            pct_cb(int(pct_start + ((idx - 1) / total) * (pct_end - pct_start)))
        if log_cb:
            log_cb(f"\n[*] AUR [{idx}/{total}]: Building & installing '{pkg}' via {helper}…")
        # Refresh sudo timestamp silently between long builds if still cached
        try:
            subprocess.run(["sudo", "-n", "-v"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        except Exception:
            pass
        tail: list[str] = []
        cmd = _build_aur_cmd(helper, [pkg])
        rc = _stream_cmd(
            cmd,
            log_cb=log_cb,
            proc_cb=proc_cb,
            env=env,
            idle_timeout=240,
            output_tail=tail,
        )
        if rc == 0:
            updated += 1
            if log_cb:
                log_cb(f"[+] AUR [{idx}/{total}]: '{pkg}' updated successfully.")
        else:
            reason = _extract_aur_failure_hint(tail, rc)
            failed.append((pkg, reason))
            if log_cb:
                log_cb(f"[!] AUR [{idx}/{total}]: '{pkg}' failed ({reason}) — continuing with remaining packages.")
    if pct_cb:
        pct_cb(pct_end)
    return updated, failed


def execute_app_action(
    action: str,  # install | remove
    item: AppItem,
    cfg: dict,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
) -> tuple[bool, str, bool]:
    stype = item.source_type

    if stype == "pwa":
        if action == "install":
            pwa_url = str(item.extra.get("pwa_url") or item.homepage_url or "")
            pwa_backend = str(item.extra.get("pwa_backend") or cfg.get("pwa_default_backend", "helium"))
            ok, msg = install_pwa(
                name=item.name,
                url=pwa_url,
                backend=pwa_backend,
                category=str(item.extra.get("pwa_category") or item.category or "work"),
                slug=str(item.extra.get("pwa_slug") or item.install_ref or ""),
                summary=item.summary,
                icon_url=item.icon_url,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                run_priv_cb=_run_privileged,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_pwa(str(item.extra.get("pwa_slug") or item.install_ref or item.name), log_cb=log_cb)
        return ok, msg, False

    if stype == "snap":
        if action == "install":
            classic = str(item.extra.get("confinement") or "").lower() == "classic"
            ok, msg = install_snap_package(
                item.install_ref or item.name,
                classic=classic,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                run_priv_cb=_run_privileged,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_snap_package(
            item.install_ref or item.name,
            log_cb=log_cb,
            proc_cb=proc_cb,
            run_priv_cb=_run_privileged,
        )
        return ok, msg, False

    if stype in ("nix", "nix_flake"):
        if action == "install":
            ok, msg = install_nix_package(
                item.install_ref or item.name,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                cfg=cfg,
            )
            return ok, msg, False
        ok, msg = remove_nix_package(
            item.install_ref or item.name,
            profile_key=str(item.extra.get("profile_key") or ""),
            log_cb=log_cb,
            proc_cb=proc_cb,
        )
        return ok, msg, False

    if stype == "appimage":
        if action == "install":
            ok, msg = install_appimage(item.install_ref, display_name=item.name, log_cb=log_cb, pct_cb=pct_cb)
            return ok, msg, False
        slug = item.extra.get("appimage_slug") or item.install_ref
        ok, msg = remove_appimage(slug)
        if log_cb:
            log_cb(f"[{'+' if ok else '!'}] {msg}")
        return ok, msg, False

    if stype == "flatpak":
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed on this system.", False
        scope = item.extra.get("scope") or cfg.get("default_flatpak_scope", "system")
        scope_flag = "--user" if scope == "user" else "--system"
        if action == "install":
            remote = item.repo_or_remote or "flathub"
            cmd = ["flatpak", "install", scope_flag, "-y", "--noninteractive", remote, item.install_ref]
            if scope_flag == "--system" and AUTH_SESSION.sudo_available():
                rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
            else:
                rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
            if rc != 0 and rc != 126 and scope_flag == "--system":
                if log_cb:
                    log_cb("[*] Retrying Flatpak install in --user scope...")
                rc = _stream_cmd(
                    ["flatpak", "install", "--user", "-y", "--noninteractive", item.install_ref],
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                )
            if rc == 0:
                try:
                    label_installed_flatpak(item.install_ref, cfg=cfg, log_cb=log_cb)
                except Exception:
                    pass
            return rc == 0, (f"Installed Flatpak {item.name}" if rc == 0 else f"Flatpak install failed (exit {rc})"), False
        cmd = ["flatpak", "uninstall", scope_flag, "-y", "--noninteractive", item.install_ref]
        if scope_flag == "--system" and AUTH_SESSION.sudo_available():
            rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        else:
            rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if rc != 0 and rc != 126 and scope_flag == "--system":
            rc = _stream_cmd(
                ["flatpak", "uninstall", "--user", "-y", "--noninteractive", item.install_ref],
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
            )
        if rc == 0:
            try:
                cleanup_removed_flatpak_label(item.install_ref, log_cb=log_cb)
            except Exception:
                pass
        return rc == 0, (f"Removed Flatpak {item.name}" if rc == 0 else f"Flatpak removal failed (exit {rc})"), False

    if stype == "aur":
        if action == "remove":
            helper = find_pkg_helper()
            rc = _run_privileged([helper, "pacman-remove", item.install_ref], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
            return rc == 0, (f"Removed {item.name}" if rc == 0 else f"Removal failed (exit {rc})"), False
        aur_helper = detect_aur_helper()
        if not shutil.which(aur_helper):
            return False, "Neither yay nor paru is installed for AUR builds.", False
        env = _yay_env()
        auth_ok, auth_err = _preauth_sudo_askpass(env, log_cb=log_cb)
        if not auth_ok:
            return False, f"AUR authentication failed: {auth_err}", False
        item.extra.pop("runtime_conflicts", None)
        tail: list[str] = []
        cmd = _build_aur_cmd(aur_helper, [item.install_ref])
        rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, env=env, idle_timeout=300, output_tail=tail)
        if rc == 0:
            return True, f"Installed AUR package {item.name} via {aur_helper}", False
        # Reactive conflict extraction if a transitive/build-time conflict surfaced during install
        parsed_confs: list[dict[str, str]] = []
        seen_c: set[str] = set()
        for ln in tail:
            m_rm = re.search(r"Remove\s+([A-Za-z0-9@._+-]+)\?\s*\[", ln)
            m_cf = re.search(r"::\s*(\S+)\s+and\s+(\S+)\s+are in conflict", ln)
            cand_pkg = ""
            if m_rm:
                cand_pkg = m_rm.group(1).strip()
            elif m_cf:
                p2 = m_cf.group(2).strip()
                # Strip -version-rel suffix (e.g. code-1.138.0-2.1 -> code)
                cand_pkg = re.sub(r"-[^-]+-[^-]+$", "", p2)
            if cand_pkg and cand_pkg.lower() != item.install_ref.lower() and cand_pkg not in seen_c:
                seen_c.add(cand_pkg)
                parsed_confs.append(
                    {
                        "installed_pkg": cand_pkg,
                        "installed_version": "",
                        "installed_desc": "Conflicting installed package detected during transaction",
                        "reason": f"'{item.install_ref}' conflicts with installed '{cand_pkg}'",
                    }
                )
        if parsed_confs:
            item.extra["runtime_conflicts"] = parsed_confs
            item.extra["runtime_conflict_raw"] = "\n".join(tail)
        return False, f"AUR install failed for {item.name}: {_extract_aur_failure_hint(tail, rc)}", False

    if stype in ("rpm", "opi", "pacman", "apt", "pacstall", "dnf", "copr", "portage", "guru", "slackpkg", "sbo"):
        helper = find_pkg_helper()
        action_map = {
            ("pacman", "install"): "pacman-install",
            ("pacman", "remove"): "pacman-remove",
            ("rpm", "install"): "rpm-install",
            ("rpm", "remove"): "rpm-remove",
            ("opi", "install"): "opi-install",
            ("opi", "remove"): "rpm-remove",
            ("apt", "install"): "apt-install",
            ("apt", "remove"): "apt-remove",
            ("pacstall", "install"): "pacstall-install",
            ("pacstall", "remove"): "pacstall-remove",
            ("dnf", "install"): "dnf-install",
            ("dnf", "remove"): "dnf-remove",
            ("copr", "install"): "copr-install",
            ("copr", "remove"): "dnf-remove",
            ("portage", "install"): "portage-install",
            ("portage", "remove"): "portage-remove",
            ("guru", "install"): "guru-install",
            ("guru", "remove"): "portage-remove",
            ("slackpkg", "install"): "slackpkg-install",
            ("slackpkg", "remove"): "slackpkg-remove",
            ("sbo", "install"): "sbo-install",
            ("sbo", "remove"): "slackpkg-remove",
        }
        sub = action_map.get((stype, action), "rpm-install")
        cmd = [helper, sub, item.install_ref]
        if stype == "copr" and action == "install" and item.extra.get("copr_pkg"):
            cmd.append(str(item.extra["copr_pkg"]))
        reboot_flag = [False]
        rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
        if rc == 0:
            needs_reboot = reboot_flag[0] or ((stype in ("rpm", "opi", "dnf")) and is_immutable_system())
            suffix = " (staged in new atomic snapshot — reboot to activate)" if needs_reboot else ""
            verb = "Installed" if action == "install" else "Removed"
            return True, f"{verb} {item.name}{suffix}", needs_reboot
        return False, f"Package operation failed (exit {rc})", False

    return False, f"Unknown package source type: {stype}", False


def _check_chameleon_self_update_items(log_cb: Callable[[str], None] | None = None) -> list[UpdateItem]:
    info = check_chameleon_self_update(force=False, log_cb=log_cb)
    if not info.update_available:
        return []
    return [
        UpdateItem(
            id="chameleon:self",
            name="Chameleon Installer & TUI",
            source_type="chameleon_self",
            source_label=f"GitHub Release · {info.asset_kind_label}",
            current_version=info.current_version,
            new_version=info.latest_version,
            install_ref=info.latest_tag,
            extra={
                "asset_name": info.asset_name,
                "asset_url": info.asset_url,
                "release_url": info.release_url,
            },
        )
    ]


def check_all_updates(log_cb: Callable[[str], None] | None = None) -> list[UpdateItem]:
    """Check Chameleon self-update, AppImage, Flatpak, native system (zypper OR pacman+AUR), and bundled updates concurrently."""
    family = detect_distro_family()
    updates: list[UpdateItem] = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [
            pool.submit(_check_chameleon_self_update_items, log_cb),
            pool.submit(check_appimage_updates, log_cb),
            pool.submit(check_flatpak_updates),
        ]
        if family == "arch":
            bad_dbs = detect_corrupted_pacman_sync_dbs()
            if bad_dbs and log_cb:
                log_cb(
                    f"[!] Detected out-of-sync pacman mirror signature(s) for: {', '.join(bad_dbs)}. "
                    "Chameleon will automatically clear stale sync DBs & rotate mirrors on Update All."
                )
            futs.append(pool.submit(check_pacman_updates))
            futs.append(pool.submit(check_aur_updates))
        elif family == "debian":
            futs.append(pool.submit(check_apt_updates))
            futs.append(pool.submit(check_pacstall_updates))
        elif family == "fedora":
            futs.append(pool.submit(check_dnf_updates))
        elif family == "gentoo":
            futs.append(pool.submit(check_portage_updates))
        elif family == "nixos":
            futs.append(pool.submit(check_nix_updates))
        elif family == "opensuse":
            futs.append(pool.submit(check_rpm_updates))
            futs.append(pool.submit(check_bundled_github_updates))
        if family != "nixos" and detect_nix_status()["installed"]:
            futs.append(pool.submit(check_nix_updates))
        if should_show_snaps() and detect_snap_status()["installed"]:
            futs.append(pool.submit(check_snap_updates))

        for fut in as_completed(futs):
            try:
                updates.extend(fut.result())
            except Exception:
                pass
    order = {"chameleon_self": -1, "appimage": 0, "github_bundled": 1, "flatpak": 2, "nix": 2, "snap": 2, "pacman": 3, "rpm": 3, "apt": 3, "dnf": 3, "portage": 3, "slackpkg": 3, "aur": 4, "pacstall": 4}
    updates.sort(key=lambda u: (order.get(u.source_type, 9), u.name.lower()))

    # Enrich top pending updates with live CVE scores / urgency badges (fast cached OSV queries)
    def _tag_cve(u: UpdateItem):
        try:
            rep = fetch_security_report(u.name, u.current_version)
            if rep.max_cvss > 0:
                u.extra["cvss"] = rep.max_cvss
                u.extra["severity"] = rep.severity
                u.extra["urgency"] = rep.urgency_title
                u.extra["cve_ids"] = [c.id for c in rep.cves[:2]]
        except Exception:
            pass

    if updates:
        with ThreadPoolExecutor(max_workers=5) as cpool:
            list(cpool.map(_tag_cve, updates[:18]))
        # Bubble CRITICAL/HIGH security updates to the very top!
        updates.sort(key=lambda u: (-float(u.extra.get("cvss") or 0.0), order.get(u.source_type, 9), u.name.lower()))
    return updates


def apply_selected_updates(
    mode: str,  # appimages_only | flatpaks_only | single_appimage | single_aur | aur_only | all | all_no_appimages
    target_ref: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    include_appimages: bool = True,
    cleanup_old_appimages: bool = False,
    include_aur: bool = True,
) -> tuple[bool, str, bool]:
    family = detect_distro_family()
    reboot_flag = [False]

    if mode == "snap_setup":
        parts = (target_ref or "snapd_native").split("|", 1)
        method = parts[0] or "snapd_native"
        custom_url = parts[1].strip() if len(parts) > 1 else ""
        if log_cb:
            log_cb(f"[*] Setting up Snap backend ({method} on {family})…")
        cmd = build_snap_setup_command(method=method, distro_family=family, custom_store_url=custom_url)
        rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
        if rc == 0:
            cfg = load_config()
            cfg["hide_snaps"] = False
            cfg["snap_enabled"] = True
            cfg["snap_backend_mode"] = method
            if custom_url:
                cfg["snap_custom_store_url"] = custom_url
            save_config(cfg)
            return True, f"Snap backend ({method}) installed & activated! Snap apps are now enabled and labeled 'SNAP'.", reboot_flag[0]
        return False, f"Snap setup ({method}) failed (exit {rc}).", reboot_flag[0]

    if mode == "snap_only":
        ok_s, msg_s = upgrade_snap_packages(log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, run_priv_cb=_run_privileged)
        return ok_s, msg_s, False

    if mode == "nix_setup":
        method = target_ref if target_ref in ("determinate", "native_pkg", "official_daemon", "official_single", "official") else "determinate"
        if method == "official_single":
            if log_cb:
                log_cb("[*] Running official single-user Nix installer (--no-daemon, no root daemon)…")
            cmd_single = [
                "bash",
                "-c",
                "set -euo pipefail; "
                "TMP=$(mktemp -d /tmp/chameleon-nix-user.XXXXXX); trap 'rm -rf \"$TMP\"' EXIT; "
                "curl -fsSL --proto '=https' --tlsv1.2 https://nixos.org/nix/install -o \"$TMP/install-nix.sh\"; "
                "sh \"$TMP/install-nix.sh\" --no-daemon --yes; "
                "mkdir -p \"$HOME/.config/nix\"; "
                "grep -q 'experimental-features' \"$HOME/.config/nix/nix.conf\" 2>/dev/null || "
                "echo 'experimental-features = nix-command flakes' >> \"$HOME/.config/nix/nix.conf\"",
            ]
            rc = _stream_cmd(cmd_single, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        else:
            if log_cb:
                log_cb(f"[*] Setting up Nix package manager ({method} on {family})…")
            rc = _run_privileged(
                [find_pkg_helper(), "nix-setup", method, family, os.environ.get("USER", "")],
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                reboot_flag=reboot_flag,
            )
        if rc == 0:
            ensure_nix_xdg_profile_script()
            try:
                from .repo_catalog import load_enabled_nix_sources, sync_nix_sources_to_registry
                sync_nix_sources_to_registry(load_enabled_nix_sources(), log_cb=log_cb)
            except Exception:
                pass
            return (
                True,
                f"Nix package manager installed via {method}! Nixpkgs & enabled 3rd-party Nix flakes are ready, and installed Nix apps will be labeled 'NIX'.",
                reboot_flag[0],
            )
        return False, f"Nix setup ({method}) failed (exit {rc}).", reboot_flag[0]

    if mode == "nix_only":
        ok_n, msg_n = upgrade_nix_packages(target_ref="--all", log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        return ok_n, msg_n, False

    if mode == "single_nix":
        ok_n, msg_n = upgrade_nix_packages(target_ref=target_ref or "--all", log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        return ok_n, msg_n, False

    if mode == "snap_only":
        ok_s, msg_s = upgrade_snap_packages(log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, run_priv_cb=_run_privileged)
        return ok_s, msg_s, False

    if mode in ("self_update", "self_update_silent"):
        return perform_chameleon_self_update(
            force_reinstall=(target_ref == "force"),
            unattended=(mode == "self_update_silent" or target_ref == "silent"),
            prefer_system_pkg=(target_ref == "system"),
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            privileged_runner=_run_privileged,
            pkg_helper_path=find_pkg_helper(),
        )

    if mode == "single_appimage":
        upd, fail = update_appimage(target_ref, log_cb=log_cb, pct_cb=pct_cb)
        return fail == 0, f"AppImage update complete ({upd} updated, {fail} failed).", False

    if mode == "appimages_only":
        upd, fail = update_appimage("", log_cb=log_cb, pct_cb=pct_cb)
        return fail == 0, f"Updated {upd} AppImage(s) ({fail} failed).", False

    if mode == "flatpaks_only":
        ok = True
        if shutil.which("flatpak"):
            rc_u = _stream_cmd(["flatpak", "update", "--user", "-y", "--noninteractive"], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
            if rc_u != 0:
                ok = False
            if AUTH_SESSION.sudo_available():
                _run_privileged(["flatpak", "update", "--system", "-y", "--noninteractive"], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
            else:
                _stream_cmd(["flatpak", "update", "--system", "-y", "--noninteractive"], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        return ok, "Flatpak updates finished.", False

    if mode == "single_aur" and family == "arch" and target_ref:
        helper = detect_aur_helper()
        if not shutil.which(helper):
            return False, "Neither yay nor paru is installed.", False
        upd, failed = _run_aur_updates(helper, [target_ref], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if not failed:
            return True, f"Updated AUR package '{target_ref}' via {helper}!", False
        return False, f"AUR update failed for '{target_ref}': {failed[0][1]}", False

    if mode == "aur_only" and family == "arch":
        helper = detect_aur_helper()
        if not shutil.which(helper):
            return False, "Neither yay nor paru is installed.", False
        aur_pending = check_aur_updates()
        if not aur_pending:
            return True, "All AUR packages are already up to date!", False
        pkgs = [u.install_ref or u.name for u in aur_pending]
        upd, failed = _run_aur_updates(helper, pkgs, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if not failed:
            return True, f"Updated {upd} AUR package(s) via {helper}!", False
        fail_str = "; ".join(f"{p} ({r})" for p, r in failed[:3])
        return False, f"AUR updates: {upd} updated, {len(failed)} failed — {fail_str}", False

    # --- Full unified update (mode == "all" | "all_no_appimages") ---
    # Authenticate ONCE upfront so System, Flatpak --system, and AUR all share one session!
    if AUTH_SESSION.sudo_available():
        auth_ok, auth_err = AUTH_SESSION.ensure_authenticated(find_askpass_helper(), log_cb=log_cb)
        if not auth_ok and AUTH_SESSION.sudo_available():
            return False, f"Update cancelled: {auth_err}", False

    run_appimages = include_appimages and mode != "all_no_appimages"
    upd_ai, fail_ai = 0, 0
    if run_appimages:
        if log_cb:
            log_cb("[*] Step 1: Checking & updating tracked AppImages...")
        upd_ai, fail_ai = update_appimage("", log_cb=log_cb, pct_cb=lambda p: pct_cb(int(p * 0.2)) if pct_cb else None)
        if cleanup_old_appimages:
            try:
                groups = find_duplicate_appimages()
                dup_paths = [d["path"] for g in groups for d in g.get("duplicates", [])]
                if dup_paths:
                    if log_cb:
                        log_cb(f"[*] Moving {len(dup_paths)} superseded/duplicate AppImage(s) safely to Trash...")
                    cres = cleanup_duplicate_appimages(dup_paths, consolidate_kept=False, permanent_delete=False, log_cb=log_cb)
                    if log_cb:
                        log_cb(
                            f"[+] Cleanup complete: moved {cres['removed']} old AppImage(s) to Trash "
                            f"({format_bytes(cres['bytes_freed'])} reclaimed)."
                        )
            except Exception as exc:
                if log_cb:
                    log_cb(f"[!] Post-update AppImage cleanup skipped: {exc}")
    else:
        if log_cb:
            log_cb("[*] Step 1: Skipping AppImage updates (unchecked in Update All options).")
    ai_summary = f"{upd_ai} AppImage(s) updated" if run_appimages else "AppImages skipped"

    if shutil.which("flatpak"):
        if log_cb:
            log_cb("[*] Step 2: Updating Flatpak applications (user & system)...")
        _stream_cmd(["flatpak", "update", "--user", "-y", "--noninteractive"], log_cb=log_cb, proc_cb=proc_cb)
        if family in ("arch", "debian", "fedora", "gentoo", "slackware"):
            if AUTH_SESSION.sudo_available():
                _run_privileged(["flatpak", "update", "--system", "-y", "--noninteractive"], log_cb=log_cb, proc_cb=proc_cb)
            else:
                _stream_cmd(["flatpak", "update", "--system", "-y", "--noninteractive"], log_cb=log_cb, proc_cb=proc_cb)

    if family == "arch":
        if log_cb:
            log_cb("[*] Step 3: Running Arch/CachyOS system upgrade (pacman -Syu)...")
        rc = _run_privileged(
            [find_pkg_helper(), "pacman-upgrade"],
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            reboot_flag=reboot_flag,
        )
        if rc != 0:
            return False, f"pacman -Syu finished with exit code {rc} ({ai_summary}).", reboot_flag[0]
        helper = detect_aur_helper()
        aur_failed: list[tuple[str, str]] = []
        aur_upd = 0
        if include_aur and shutil.which(helper):
            aur_pending = check_aur_updates()
            if aur_pending:
                if log_cb:
                    log_cb(f"[*] Step 4: Updating {len(aur_pending)} AUR package(s) one-by-one via {helper}…")
                pkgs = [u.install_ref or u.name for u in aur_pending]
                aur_upd, aur_failed = _run_aur_updates(
                    helper,
                    pkgs,
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                    pct_start=65,
                    pct_end=98,
                )
        elif not include_aur and log_cb:
            log_cb("[*] Step 4: Skipping AUR updates (unchecked in Update All options).")
        if aur_failed:
            fail_str = "; ".join(f"{p} ({r})" for p, r in aur_failed[:3])
            return (
                False,
                f"System & Flatpaks synced ({ai_summary}); AUR: {aur_upd} updated, {len(aur_failed)} failed — {fail_str}",
                reboot_flag[0],
            )
        aur_note = f"{aur_upd} AUR" if include_aur else "AUR skipped"
        nix_note = ""
        if detect_nix_status()["installed"]:
            if log_cb:
                log_cb("[*] Step 4b: Upgrading cross-distro Nix profile packages & syncing NIX labels...")
            ok_nx, msg_nx = upgrade_nix_packages(log_cb=log_cb, proc_cb=proc_cb)
            nix_note = " · Nix synced" if ok_nx else f" · Nix warning: {msg_nx}"
        if should_show_snaps() and detect_snap_status()["installed"]:
            if log_cb:
                log_cb("[*] Step 4c: Refreshing Snap packages & syncing SNAP labels...")
            upgrade_snap_packages(log_cb=log_cb, proc_cb=proc_cb, run_priv_cb=_run_privileged)
        self_note = ""
        try:
            su_info = check_chameleon_self_update(force=False)
            if su_info.update_available:
                if log_cb:
                    log_cb(f"[*] Step 5: Self-updating Chameleon Installer & TUI to v{su_info.latest_version}…")
                su_ok, su_msg, _ = perform_chameleon_self_update(
                    info=su_info,
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                    privileged_runner=_run_privileged,
                    pkg_helper_path=find_pkg_helper(),
                )
                self_note = f" · Chameleon -> v{su_info.latest_version}" if su_ok else f" · Chameleon self-update note: {su_msg}"
        except Exception:
            pass
        return True, f"All Arch/CachyOS updates complete! ({ai_summary} + pacman/Flatpak synced · {aur_note}{nix_note}{self_note}).", reboot_flag[0]

    if family in ("debian", "fedora", "gentoo", "slackware"):
        upg_action = {
            "debian": "apt-upgrade",
            "fedora": "dnf-upgrade",
            "gentoo": "portage-upgrade",
            "slackware": "slackpkg-upgrade",
        }[family]
        if log_cb:
            log_cb(f"[*] Step 3: Running {family.title()} system upgrade ({upg_action})...")
        rc = _run_privileged(
            [find_pkg_helper(), upg_action],
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            reboot_flag=reboot_flag,
        )
        if rc != 0:
            return False, f"System upgrade finished with exit code {rc} ({ai_summary}).", reboot_flag[0]
        if family == "debian" and shutil.which("pacstall"):
            if log_cb:
                log_cb("[*] Step 4: Updating Pacstall community packages...")
            _run_privileged([find_pkg_helper(), "pacstall-upgrade"], log_cb=log_cb, proc_cb=proc_cb)
        if detect_nix_status()["installed"]:
            if log_cb:
                log_cb("[*] Step 4b: Upgrading cross-distro Nix profile packages & syncing NIX labels...")
            ok_nx, msg_nx = upgrade_nix_packages(log_cb=log_cb, proc_cb=proc_cb)
            if not ok_nx and log_cb:
                log_cb(f"[!] Nix upgrade note: {msg_nx}")
        if should_show_snaps() and detect_snap_status()["installed"]:
            if log_cb:
                log_cb("[*] Step 4c: Refreshing Snap packages & syncing SNAP labels...")
            upgrade_snap_packages(log_cb=log_cb, proc_cb=proc_cb, run_priv_cb=_run_privileged)
        self_note = ""
        try:
            su_info = check_chameleon_self_update(force=False)
            if su_info.update_available:
                if log_cb:
                    log_cb(f"[*] Step 5: Self-updating Chameleon Installer & TUI to v{su_info.latest_version}…")
                su_ok, su_msg, _ = perform_chameleon_self_update(
                    info=su_info,
                    log_cb=log_cb,
                    pct_cb=pct_cb,
                    proc_cb=proc_cb,
                    privileged_runner=_run_privileged,
                    pkg_helper_path=find_pkg_helper(),
                )
                self_note = f" · Chameleon -> v{su_info.latest_version}" if su_ok else f" · Chameleon self-update note: {su_msg}"
        except Exception:
            pass
        return True, f"All {family.title()} updates complete! ({ai_summary} + System & Flatpaks synced{self_note}).", reboot_flag[0]

    if family == "nixos":
        if log_cb:
            log_cb("[*] Step 3: Upgrading Nix profile packages & NixOS system configuration...")
        upgrade_nix_packages(log_cb=log_cb, proc_cb=proc_cb)
        rc = _run_privileged(
            [find_pkg_helper(), "nixos-upgrade"],
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            reboot_flag=reboot_flag,
        )
        if rc != 0:
            return False, f"NixOS rebuild finished with exit code {rc} ({ai_summary}).", reboot_flag[0]
        return True, f"All NixOS updates complete! ({ai_summary} + Nixpkgs & Flatpaks synced).", reboot_flag[0]

    # openSUSE / ImagineOS path
    if detect_nix_status()["installed"]:
        if log_cb:
            log_cb("[*] Step 2b: Upgrading cross-distro Nix profile packages & syncing NIX labels...")
        ok_nx, msg_nx = upgrade_nix_packages(log_cb=log_cb, proc_cb=proc_cb)
        if not ok_nx and log_cb:
            log_cb(f"[!] Nix upgrade note: {msg_nx}")
    if should_show_snaps() and detect_snap_status()["installed"]:
        if log_cb:
            log_cb("[*] Step 2c: Refreshing Snap packages & syncing SNAP labels...")
        upgrade_snap_packages(log_cb=log_cb, proc_cb=proc_cb, run_priv_cb=_run_privileged)
    apply_script = Path("/usr/sbin/imagineos-apply-updates.sh")
    if apply_script.is_file():
        if log_cb:
            log_cb("[*] Step 3: Running ImagineOS system update helper (RPMs, System Flatpaks & Bundled GitHub Apps)...")
        rc = _run_privileged(
            [str(apply_script), "--with-refresh"],
            log_cb=log_cb,
            pct_cb=pct_cb,
            proc_cb=proc_cb,
            reboot_flag=reboot_flag,
        )
        needs_reboot = reboot_flag[0] or is_immutable_system()
        if rc != 0:
            return False, f"System update finished with warnings (exit {rc}); {ai_summary}.", needs_reboot
        return True, f"All updates complete! ({ai_summary} + System RPMs & Flatpaks synced).", needs_reboot
    rc = _run_privileged([find_pkg_helper(), "rpm-upgrade"], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
    return rc == 0, f"openSUSE upgrade complete ({ai_summary}).", reboot_flag[0]


# ==============================================================================
# Cross-Distro Repository & Flatpak Remote Add / Remove Management
# ==============================================================================
CORE_PROTECTED_REPOS = {
    "core",
    "extra",
    "cachyos",
    "cachyos-v3",
    "cachyos-v4",
    "cachyos-core-v3",
    "cachyos-core-v4",
    "cachyos-extra-v3",
    "cachyos-extra-v4",
    "repo-oss",
    "repo-update",
    "download.opensuse.org-oss",
    "fedora",
    "updates",
}


def add_repository(
    repo_type: str,  # "flatpak" | "native"
    name: str,
    url_or_spec: str,
    scope: str = "system",
    gpg_key: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
) -> tuple[bool, str, bool]:
    """Add a Flatpak remote or native distro repository using the unified single-auth session."""
    clean_name = name.strip()
    clean_url = url_or_spec.strip()
    clean_gpg = gpg_key.strip()
    if not clean_name:
        return False, "Repository name / alias is required.", False

    if repo_type == "flatpak":
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed on this system.", False
        if not clean_url:
            return False, "Flatpak remote URL (.flatpakrepo) is required.", False
        scope_flag = "--user" if scope == "user" else "--system"
        cmd = ["flatpak", "remote-add", scope_flag, "--if-not-exists", clean_name, clean_url]
        if scope_flag == "--system" and AUTH_SESSION.sudo_available():
            rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        else:
            rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if rc == 0:
            return True, f"Added Flatpak remote '{clean_name}' ({scope}).", False
        return False, f"Failed to add Flatpak remote '{clean_name}' (exit {rc}).", False

    # Native distro repository
    fam = detect_distro_family()
    helper = find_pkg_helper()
    reboot_flag = [False]
    cmd = [helper, "add-repo", fam, clean_name, clean_url]
    if clean_gpg:
        cmd.append(clean_gpg)
    rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
    if rc == 0:
        return True, f"Added {fam} repository '{clean_name}' and refreshed metadata.", reboot_flag[0]
    return False, f"Failed to add repository '{clean_name}' (exit {rc}).", reboot_flag[0]


def remove_repository(
    repo_type: str,  # "flatpak" | "native"
    name: str,
    scope: str = "system",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
) -> tuple[bool, str, bool]:
    """Remove a Flatpak remote or native distro repository using the unified single-auth session."""
    clean_name = name.strip()
    if not clean_name:
        return False, "Repository name is required.", False

    if repo_type == "flatpak":
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed on this system.", False
        scope_flag = "--user" if scope == "user" else "--system"
        cmd = ["flatpak", "remote-delete", scope_flag, "--force", clean_name]
        if scope_flag == "--system" and AUTH_SESSION.sudo_available():
            rc = _run_privileged(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        else:
            rc = _stream_cmd(cmd, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb)
        if rc == 0:
            return True, f"Removed Flatpak remote '{clean_name}' ({scope}).", False
        return False, f"Failed to remove Flatpak remote '{clean_name}' (exit {rc}).", False

    fam = detect_distro_family()
    helper = find_pkg_helper()
    reboot_flag = [False]
    rc = _run_privileged([helper, "remove-repo", fam, clean_name], log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, reboot_flag=reboot_flag)
    if rc == 0:
        return True, f"Removed {fam} repository '{clean_name}'.", reboot_flag[0]
    return False, f"Failed to remove repository '{clean_name}' (exit {rc}).", reboot_flag[0]

    return fail_ai == 0, f"Updates finished ({ai_summary} + user Flatpaks).", False


# ==============================================================================
# Universal Installed Application Launcher (AppImage, Flatpak & Native/Community)
# ==============================================================================
def _find_desktop_file_for_item(item: AppItem) -> Path | None:
    """Locate the best matching .desktop launcher for an installed app."""
    search_dirs = [
        Path.home() / ".local" / "share" / "applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
        Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
        Path("/var/lib/flatpak/exports/share/applications"),
    ]
    raw_candidates = [
        str(item.install_ref or "").strip(),
        str(item.icon_name or "").strip(),
        str(item.name or "").strip(),
    ]
    tokens: set[str] = set()
    for c in raw_candidates:
        if not c or "/" in c:
            continue
        low = c.lower()
        tokens.add(low)
        stripped = re.sub(r"[-_](?:bin|git|appimage|flatpak|desktop|linux|stable)$", "", low)
        if stripped:
            tokens.add(stripped)
        compact = re.sub(r"[^a-z0-9]+", "", stripped)
        if compact:
            tokens.add(compact)
    if not tokens:
        return None

    best_score = 0
    best_path: Path | None = None

    for d in search_dirs:
        if not d.is_dir():
            continue
        try:
            entries = list(d.glob("*.desktop"))
        except Exception:
            continue
        for df in entries:
            stem = df.stem.lower()
            stem_tail = stem.rsplit(".", 1)[-1]
            stem_compact = re.sub(r"[^a-z0-9]+", "", stem_tail)
            score = 0
            if stem in tokens or stem_tail in tokens:
                score = 90
            elif stem_compact and stem_compact in tokens:
                score = 75
            else:
                # Light parse only if filename didn't match directly
                try:
                    txt = df.read_text(encoding="utf-8", errors="ignore")[:4096]
                except Exception:
                    continue
                if re.search(r"(?mi)^NoDisplay\s*=\s*true\s*$", txt):
                    continue
                name_m = re.search(r"(?mi)^Name\s*=\s*(.+)$", txt)
                exec_m = re.search(r"(?mi)^Exec\s*=\s*(.+)$", txt)
                wm_m = re.search(r"(?mi)^StartupWMClass\s*=\s*(.+)$", txt)
                d_name = (name_m.group(1).strip().lower() if name_m else "")
                d_name_c = re.sub(r"[^a-z0-9]+", "", d_name)
                d_wm = (wm_m.group(1).strip().lower() if wm_m else "")
                d_exec_bin = ""
                if exec_m:
                    try:
                        parts = shlex.split(exec_m.group(1).strip())
                        for p in parts:
                            if "=" in p and not p.startswith("/"):
                                continue
                            if p in ("env", "/usr/bin/env"):
                                continue
                            d_exec_bin = Path(p).name.lower()
                            break
                    except Exception:
                        pass
                if d_name in tokens or (d_name_c and d_name_c in tokens):
                    score = 80
                elif d_exec_bin and d_exec_bin in tokens:
                    score = 72
                elif d_wm and d_wm in tokens:
                    score = 68
                if score > 0 and re.search(r"(?mi)^Terminal\s*=\s*true\s*$", txt):
                    score -= 10
            if score > best_score:
                try:
                    txt_chk = df.read_text(encoding="utf-8", errors="ignore")[:4096]
                    if re.search(r"(?mi)^NoDisplay\s*=\s*true\s*$", txt_chk):
                        continue
                except Exception:
                    continue
                best_score = score
                best_path = df
                if best_score >= 90:
                    return best_path
    return best_path


def _resolve_installed_appimage_path(item: AppItem) -> Path | None:
    """Resolve local executable path for an installed AppImage (including right after install)."""
    p_str = str(item.extra.get("local_path") or "").strip()
    if p_str and Path(p_str).is_file():
        return Path(p_str)
    reg = load_registry().get("apps") or {}
    slug = str(item.extra.get("appimage_slug") or "").strip().lower()
    repo = str(item.extra.get("repo") or item.install_ref or "").strip().lower()
    name_low = re.sub(r"[^a-z0-9]+", "", str(item.name or "").lower())
    for k, rec in reg.items():
        if not isinstance(rec, dict):
            continue
        cand_path = Path(str(rec.get("path") or ""))
        if not cand_path.is_file():
            continue
        rec_repo = str(rec.get("source_val") or "").strip().lower()
        rec_name = re.sub(r"[^a-z0-9]+", "", str(rec.get("name") or k).lower())
        if (slug and k.lower() == slug) or (repo and repo == rec_repo) or (name_low and name_low == rec_name):
            item.extra["local_path"] = str(cand_path)
            item.extra["appimage_slug"] = k
            return cand_path
    return None


def launch_installed_app(item: AppItem) -> tuple[bool, str]:
    """Launch any installed application (AppImage, Flatpak, or native/community package)."""
    # 0. Standalone Progressive Web App (PWA)
    if item.source_type == "pwa":
        return launch_installed_pwa(str(item.extra.get("pwa_slug") or item.install_ref or item.name))

    # 1. AppImage
    if item.source_type == "appimage":
        app_path = _resolve_installed_appimage_path(item)
        if app_path and app_path.is_file():
            try:
                subprocess.Popen([str(app_path)], start_new_session=True)
                return True, f"Launched {item.name}."
            except Exception as exc:
                return False, f"Failed to launch {item.name}: {exc}"
        return False, f"AppImage binary not found for {item.name}."

    # 2. Flatpak
    if item.source_type == "flatpak" and item.install_ref:
        if shutil.which("flatpak"):
            try:
                subprocess.Popen(["flatpak", "run", item.install_ref], start_new_session=True)
                return True, f"Launched {item.name} (Flatpak)."
            except Exception as exc:
                return False, f"Failed to launch Flatpak {item.name}: {exc}"
        return False, "flatpak command not found on this system."

    # 3. Native / Community package -> Desktop Entry first
    df = _find_desktop_file_for_item(item)
    if df is not None:
        if shutil.which("gio"):
            try:
                subprocess.Popen(["gio", "launch", str(df)], start_new_session=True)
                return True, f"Launched {item.name}."
            except Exception:
                pass
        if shutil.which("gtk-launch"):
            try:
                subprocess.Popen(["gtk-launch", df.name], start_new_session=True)
                return True, f"Launched {item.name}."
            except Exception:
                pass
        # Fallback: parse Exec= directly from the .desktop file
        try:
            txt = df.read_text(encoding="utf-8", errors="ignore")
            is_term = bool(re.search(r"(?mi)^Terminal\s*=\s*true\s*$", txt))
            exec_m = re.search(r"(?mi)^Exec\s*=\s*(.+)$", txt)
            if exec_m:
                raw_cmd = re.sub(r"\s+%[fFuUdDnNickvm]\b", "", exec_m.group(1).strip())
                argv = shlex.split(raw_cmd)
                if argv:
                    if is_term:
                        for term, flag in (
                            ("konsole", "-e"),
                            ("rttx", "-e"),
                            ("kitty", "-e"),
                            ("alacritty", "-e"),
                            ("foot", "-e"),
                            ("gnome-terminal", "--"),
                            ("xfce4-terminal", "-e"),
                            ("xterm", "-e"),
                        ):
                            if shutil.which(term):
                                subprocess.Popen([term, flag, *argv], start_new_session=True)
                                return True, f"Launched {item.name} in {term}."
                    subprocess.Popen(argv, start_new_session=True)
                    return True, f"Launched {item.name}."
        except Exception:
            pass

    # 4. Direct binary fallback in PATH
    for cand in (item.install_ref, item.icon_name, item.name.lower().replace(" ", "-")):
        c = str(cand or "").strip()
        if not c or "/" in c:
            continue
        exe = shutil.which(c)
        if exe:
            try:
                subprocess.Popen([exe], start_new_session=True)
                return True, f"Launched {item.name}."
            except Exception as exc:
                return False, f"Failed to launch {item.name}: {exc}"

    return (
        False,
        f"No graphical launcher was found for '{item.name}'. It may be a library or command-line tool.",
    )
