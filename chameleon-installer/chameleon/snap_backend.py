"""Snap / snapd & 3rd-Party Snap Backend Support for Chameleon Installer.

Features:
  - Enabled automatically by default on Ubuntu-based distros (Ubuntu, Kubuntu, Mint,
    Pop!_OS, Zorin, KDE neon, Elementary, etc.) OR whenever `snapd` is already present.
  - Complete `hide_snaps` toggle lets any user completely hide Snap/snapd from Discover,
    Search, Updates, and My Apps.
  - Multi-method Snap setup (Native distro `snapd`, Desktop-integrated `snapd` + `snapd-glib` /
    desktop plugins, Custom/3rd-Party Snap Store URL via `UBUNTU_STORE_URL` such as OpenStore
    or self-hosted `snapstore-server`, and Storeless Direct `.snap` Sideload / `unsquashfs`).
  - Official Snapcraft v2 search with real app icons, screenshots, publisher verification &
    origin-site icon fallback.
  - Automatic `ProgramName SNAP` desktop shortcut labeling (reversible via XDG user overrides).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .metadata import resolve_origin_icon_url
from .models import (
    AppItem,
    UpdateItem,
    detect_distro_family,
    get_distro_info,
    get_system_arch,
    is_ubuntu_based,
    load_config,
)

SNAPCRAFT_FIND_API = "https://api.snapcraft.io/v2/snaps/find"
SNAP_USER_AGENT = "ChameleonInstaller/0.9 (+https://imagineos.net)"
SNAP_DESKTOP_DIR = Path("/var/lib/snapd/desktop/applications")

_SNAP_EXTRA_BIN_DIRS = [
    Path("/snap/bin"),
    Path("/usr/bin"),
    Path("/usr/sbin"),
]


def find_snap_binary() -> str:
    found = shutil.which("snap")
    if found:
        return found
    for d in _SNAP_EXTRA_BIN_DIRS:
        cand = d / "snap"
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return ""


def detect_snap_status() -> dict[str, Any]:
    snap_bin = find_snap_binary()
    installed = bool(snap_bin)
    version = ""
    daemon_active = False
    if snap_bin:
        try:
            r = subprocess.run([snap_bin, "version"], capture_output=True, text=True, timeout=4)
            if r.returncode == 0:
                for ln in r.stdout.splitlines():
                    if ln.lower().startswith("snap "):
                        version = ln.split()[-1]
                        break
        except Exception:
            pass
    if Path("/run/snapd.socket").exists():
        daemon_active = True
    elif shutil.which("systemctl"):
        try:
            rc = subprocess.run(
                ["systemctl", "is-active", "--quiet", "snapd.socket"],
                timeout=3,
            ).returncode
            daemon_active = rc == 0
        except Exception:
            pass
    cfg = load_config()
    return {
        "installed": installed,
        "snap_bin": snap_bin,
        "version": version,
        "daemon_active": daemon_active,
        "is_ubuntu_based": is_ubuntu_based(),
        "hide_snaps": bool(cfg.get("hide_snaps", False)),
        "custom_store_url": str(cfg.get("snap_custom_store_url") or ""),
        "backend_mode": str(cfg.get("snap_backend_mode") or "snapd"),
    }


def should_show_snaps(
    cfg: dict[str, Any] | None = None,
    ubuntu_override: bool | None = None,
    snap_installed_override: bool | None = None,
) -> bool:
    """Return True if Snap integration should be visible in Storefront, Search, Updates & My Apps.

    - Always False when `hide_snaps` is True (complete opt-out).
    - Otherwise uses explicit `snap_enabled` bool if user chose one.
    - Otherwise defaults to True on Ubuntu-based distros OR whenever `snapd` is installed.
    """
    c = cfg if cfg is not None else load_config()
    if bool(c.get("hide_snaps", False)):
        return False
    explicit = c.get("snap_enabled", None)
    if explicit is not None:
        return bool(explicit)
    ub = ubuntu_override if ubuntu_override is not None else is_ubuntu_based()
    has_snap = snap_installed_override if snap_installed_override is not None else bool(find_snap_binary())
    return bool(ub or has_snap)


def get_snap_install_options(distro_family: str | None = None) -> list[dict[str, Any]]:
    """Return official `snapd` + 3rd-party / alternative Snap backend setup options."""
    fam = (distro_family or detect_distro_family()).lower()
    native_hints = {
        "debian": "apt install snapd (official Ubuntu / Debian package)",
        "opensuse": "zypper addrepo system:snappy + zypper install snapd (+ snapd.apparmor)",
        "arch": "yay/paru -S snapd (AUR) + systemctl enable --now snapd.socket + /snap symlink",
        "fedora": "dnf install snapd + systemctl enable --now snapd.socket + /snap symlink",
        "gentoo": "emerge app-containers/snapd (GURU/community overlay) + snapd.socket",
    }
    pm_hint = native_hints.get(fam, "Install snapd via your distro package manager & enable snapd.socket")
    return [
        {
            "id": "snapd_native",
            "title": "Official snapd Daemon (Recommended — Standard Snapcraft Store)",
            "subtitle": f"Installs & activates snapd ({pm_hint}), enables classic confinement (/snap), and labels Snap shortcuts 'ProgramName SNAP'.",
            "requires_root": True,
            "recommended": True,
        },
        {
            "id": "snapd_desktop_glib",
            "title": "3rd-Party / Desktop Snap Backend (snapd + snapd-glib / Desktop Plugins)",
            "subtitle": "Installs snapd alongside open-source snapd-glib & desktop integration libraries (KDE Discover / GNOME Software Snap bindings) for full portal & theme integration.",
            "requires_root": True,
            "recommended": False,
        },
        {
            "id": "custom_store",
            "title": "3rd-Party / Custom Snap Store Backend (UBUNTU_STORE_URL / Self-Hosted / OpenStore)",
            "subtitle": "Installs snapd and configures a custom 3rd-party Snap Store backend URL (e.g. self-hosted snapstore-server, OpenStore, or Brand Store) via systemd drop-in.",
            "requires_root": True,
            "recommended": False,
            "needs_url": True,
        },
        {
            "id": "sideload_squashfs",
            "title": "Storeless Direct .snap Sideload Backend (snapd --dangerous / squashfs-tools)",
            "subtitle": "Installs squashfs-tools (and snapd if available) so you can download & sideload .snap packages directly from CDN or local files without a Snap Store account.",
            "requires_root": True,
            "recommended": False,
        },
    ]


def build_snap_setup_command(
    method: str = "snapd_native",
    distro_family: str | None = None,
    custom_store_url: str = "",
) -> list[str]:
    """Build the shell command to install snapd or a 3rd-party Snap backend on the active distro."""
    fam = (distro_family or detect_distro_family()).lower()

    if method == "sideload_squashfs":
        pkg_cmds = {
            "debian": "apt-get update && apt-get install -y squashfs-tools snapd",
            "opensuse": "zypper --non-interactive install squashfs",
            "arch": "pacman -Sy --noconfirm squashfs-tools",
            "fedora": "dnf install -y squashfs-tools snapd",
            "gentoo": "emerge --noreplace sys-fs/squashfs-tools",
        }
        body = pkg_cmds.get(fam, "echo 'Install squashfs-tools via your package manager'")
        return ["bash", "-c", f"set -euo pipefail; {body}; (systemctl enable --now snapd.socket 2>/dev/null || true); [ -e /snap ] || ln -s /var/lib/snapd/snap /snap 2>/dev/null || true"]

    install_core = {
        "debian": "apt-get update && apt-get install -y snapd",
        "opensuse": (
            "zypper --non-interactive ar --refresh --check "
            "https://download.opensuse.org/repositories/system:/snappy/openSUSE_Tumbleweed snappy 2>/dev/null || true; "
            "zypper --gpg-auto-import-keys refresh snappy && zypper --non-interactive install snapd"
        ),
        "fedora": "dnf install -y snapd",
        "arch": (
            "if command -v yay >/dev/null 2>&1; then su - \"${SUDO_USER:-$USER}\" -c 'yay -S --noconfirm snapd'; "
            "elif command -v paru >/dev/null 2>&1; then su - \"${SUDO_USER:-$USER}\" -c 'paru -S --noconfirm snapd'; "
            "else pacman -Sy --noconfirm snapd; fi"
        ),
        "gentoo": "emerge --noreplace app-containers/snapd",
    }
    base_cmd = install_core.get(fam, "echo 'Unsupported distro for automatic snapd install' && exit 1")

    extra_pkgs = ""
    if method == "snapd_desktop_glib":
        desktop_map = {
            "debian": " && (apt-get install -y libsnapd-glib-2-1 gnome-software-plugin-snap plasma-discover-backend-snap 2>/dev/null || true)",
            "fedora": " && (dnf install -y snapd-glib 2>/dev/null || true)",
            "opensuse": " && (zypper --non-interactive install libsnapd-glib1 2>/dev/null || true)",
            "arch": " && (pacman -S --noconfirm --needed snapd-glib 2>/dev/null || true)",
        }
        extra_pkgs = desktop_map.get(fam, "")

    custom_dropin = ""
    clean_url = (custom_store_url or "").strip()
    if method == "custom_store" and clean_url.startswith(("http://", "https://")):
        safe_url = clean_url.replace('"', "").replace("'", "").replace("\n", "")
        custom_dropin = (
            "; mkdir -p /etc/systemd/system/snapd.service.d; "
            f"printf '[Service]\\nEnvironment=\"SNAPPY_FORCE_CPI_URL={safe_url}\"\\nEnvironment=\"UBUNTU_STORE_URL={safe_url}\"\\n' "
            "> /etc/systemd/system/snapd.service.d/chameleon-store.conf; "
            "systemctl daemon-reload"
        )

    enable_post = (
        "; systemctl enable --now snapd.socket"
        "; (systemctl enable --now snapd.apparmor.service 2>/dev/null || true)"
        "; [ -e /snap ] || ln -s /var/lib/snapd/snap /snap 2>/dev/null || true"
    )
    return ["bash", "-c", f"set -euo pipefail; {base_cmd}{extra_pkgs}{custom_dropin}{enable_post}"]


def _installed_snaps_map() -> dict[str, dict[str, str]]:
    snap_bin = find_snap_binary()
    if not snap_bin:
        return {}
    out: dict[str, dict[str, str]] = {}
    try:
        r = subprocess.run([snap_bin, "list"], capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return {}
        for ln in r.stdout.splitlines()[1:]:
            parts = ln.split()
            if len(parts) < 4:
                continue
            name, ver, rev, tracking = parts[0], parts[1], parts[2], parts[3]
            pub = parts[4] if len(parts) >= 5 else ""
            out[name.lower()] = {
                "name": name,
                "version": ver,
                "rev": rev,
                "tracking": tracking,
                "publisher": pub,
            }
    except Exception:
        pass
    return out


def _find_local_snap_desktop_icon(snap_name: str) -> str:
    if not SNAP_DESKTOP_DIR.is_dir():
        return snap_name.lower()
    low = snap_name.lower()
    try:
        for fp in sorted(SNAP_DESKTOP_DIR.glob(f"{low}*.desktop")):
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^\s*Icon\s*=\s*(.+?)\s*$", txt, re.M)
            if m and m.group(1).strip():
                return m.group(1).strip()
    except OSError:
        pass
    return low


def list_installed_snaps(filter_q: str = "", limit: int = 250) -> list[AppItem]:
    if not should_show_snaps():
        return []
    installed = _installed_snaps_map()
    qlow = filter_q.lower().strip()
    items: list[AppItem] = []
    for key, info in installed.items():
        nm = info["name"]
        # Skip low-level core/base runtimes unless explicitly searched
        if not qlow and (nm.startswith(("core", "bare", "snapd", "gnome-", "gtk-common-", "kf5-", "kf6-", "mesa-", "icon-theme"))):
            continue
        if qlow and qlow not in nm.lower():
            continue
        curated = _curated_snap_meta(nm)
        hp = curated["homepage"] if curated else f"https://snapcraft.io/{nm}"
        fh_id = curated["flathub_id"] if curated else ""
        icon_url = resolve_origin_icon_url(homepage_url=hp, flathub_id=fh_id) if (curated or fh_id) else ""
        items.append(
            AppItem(
                id=f"snap:{nm}",
                name=curated["name"] if curated else nm,
                summary=curated["summary"] if curated else f"Installed Snap package ({info['tracking']})",
                version=info["version"],
                source_type="snap",
                source_label="Snap · Snapcraft",
                repo_or_remote=info["tracking"] or "snapcraft",
                install_ref=nm,
                installed=True,
                homepage_url=hp,
                icon_url=icon_url,
                icon_name=_find_local_snap_desktop_icon(nm),
                developer=info.get("publisher", ""),
                verified=info.get("publisher", "").endswith("**") or info.get("publisher", "").endswith("✓"),
                arch=get_system_arch(),
                extra={"flathub_app_id": fh_id} if fh_id else {},
            )
        )
    items.sort(key=lambda x: x.name.lower())
    return items[:limit]


def _search_snaps_online(query: str, limit: int = 25) -> list[dict[str, Any]]:
    """Query Snapcraft Store API v2 (returns official media icons, screenshots & metadata)."""
    arch_map = {"x86_64": "amd64", "aarch64": "arm64"}
    snap_arch = arch_map.get(get_system_arch(), "amd64")
    fields = "title,summary,description,version,publisher,website,media,license,confinement,channel"
    url = (
        f"{SNAPCRAFT_FIND_API}?q={urllib.parse.quote(query)}"
        f"&fields={fields}&architecture={snap_arch}"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={
                "Snap-Device-Series": "16",
                "Snap-Device-Architecture": snap_arch,
                "User-Agent": SNAP_USER_AGENT,
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        res = data.get("results") or []
        return [r for r in res if isinstance(r, dict)][:limit]
    except Exception:
        return []


def search_snaps(
    query: str,
    limit: int = 25,
    online_override: list[dict[str, Any]] | None = None,
    cfg: dict[str, Any] | None = None,
) -> list[AppItem]:
    """Search Snapcraft Store (respects `hide_snaps` and returns official Snap media icons + screenshots)."""
    q = query.strip()
    if not q:
        return []
    if online_override is None and not should_show_snaps(cfg=cfg):
        return []
    installed = _installed_snaps_map()
    raw_hits = online_override if online_override is not None else _search_snaps_online(q, limit=limit)
    items: list[AppItem] = []
    seen: set[str] = set()

    for hit in raw_hits[:limit]:
        snap_name = str(hit.get("name") or "").strip()
        if not snap_name or snap_name.lower() in seen:
            continue
        seen.add(snap_name.lower())
        snap_obj = hit.get("snap") if isinstance(hit.get("snap"), dict) else hit
        rev_obj = hit.get("revision") if isinstance(hit.get("revision"), dict) else {}

        title = str(snap_obj.get("title") or snap_name).strip()
        summary = str(snap_obj.get("summary") or f"Snap package ({snap_name})").strip()
        desc = str(snap_obj.get("description") or "").strip()
        ver = str(rev_obj.get("version") or snap_obj.get("version") or "latest/stable").strip()
        confinement = str(rev_obj.get("confinement") or snap_obj.get("confinement") or "strict").strip()
        lic = str(snap_obj.get("license") or "").strip()
        website = str(snap_obj.get("website") or f"https://snapcraft.io/{snap_name}").strip()

        pub_obj = snap_obj.get("publisher") or {}
        pub_name = ""
        verified = False
        if isinstance(pub_obj, dict):
            pub_name = str(pub_obj.get("display-name") or pub_obj.get("username") or "").strip()
            verified = str(pub_obj.get("validation") or "").lower() in ("verified", "starred")

        # Extract official Snapcraft icon & screenshots directly from `media`!
        icon_url = ""
        screenshots: list[str] = []
        for m in snap_obj.get("media") or []:
            if not isinstance(m, dict):
                continue
            mtype = str(m.get("type") or "").lower()
            murl = str(m.get("url") or "").strip()
            if not murl.startswith(("http://", "https://")):
                continue
            if mtype == "icon" and not icon_url:
                icon_url = murl
            elif mtype == "screenshot" and len(screenshots) < 5:
                screenshots.append(murl)

        if not icon_url:
            icon_url = resolve_origin_icon_url(homepage_url=website)

        is_inst = snap_name.lower() in installed
        items.append(
            AppItem(
                id=f"snap:{snap_name}",
                name=title,
                summary=summary,
                description=desc,
                version=installed.get(snap_name.lower(), {}).get("version") or ver,
                source_type="snap",
                source_label="Snap · Snapcraft",
                repo_or_remote="snapcraft.io",
                install_ref=snap_name,
                installed=is_inst,
                homepage_url=website,
                icon_url=icon_url,
                icon_name=snap_name.lower(),
                developer=pub_name,
                rating=4.5 if verified else 4.1,
                downloads_label="Snap · Verified" if verified else "Snapcraft",
                verified=verified,
                license_name=lic,
                repo_maintainer=pub_name or "Snapcraft Publisher",
                screenshots=screenshots,
                arch=get_system_arch(),
                extra={"confinement": confinement, "screenshots_source": "Snapcraft Store" if screenshots else ""},
            )
        )
    return items


CURATED_SNAP_STOREFRONT: dict[str, list[tuple[str, str, str, str, str, str]]] = {
    # section: [(snap_name, display_name, summary, flathub_id_for_icon, category, origin_homepage)]
    "discover": [
        ("firefox", "Firefox", "Fast, private open-source browser by Mozilla", "org.mozilla.firefox", "Network", "https://www.mozilla.org/firefox/"),
        ("code", "Visual Studio Code", "Code editing. Redefined. (Official Snap)", "com.visualstudio.code", "Development", "https://code.visualstudio.com"),
        ("spotify", "Spotify", "Music & podcasts for everyone", "com.spotify.Client", "AudioVideo", "https://www.spotify.com"),
        ("discord", "Discord", "Voice, video & text chat for communities", "com.discordapp.Discord", "Network", "https://discord.com"),
        ("vlc", "VLC Media Player", "Universal open-source media player", "org.videolan.VLC", "AudioVideo", "https://www.videolan.org/vlc/"),
        ("blender", "Blender", "Free & open-source 3D creation suite", "org.blender.Blender", "Graphics", "https://www.blender.org"),
    ],
    "create": [
        ("blender", "Blender", "3D modeling, animation & VFX suite", "org.blender.Blender", "Graphics", "https://www.blender.org"),
        ("gimp", "GIMP", "GNU Image Manipulation Program", "org.gimp.GIMP", "Graphics", "https://www.gimp.org"),
        ("inkscape", "Inkscape", "Vector graphics editor", "org.inkscape.Inkscape", "Graphics", "https://inkscape.org"),
        ("obs-studio", "OBS Studio", "Streaming & screen recording", "com.obsproject.Studio", "AudioVideo", "https://obsproject.com"),
        ("audacity", "Audacity", "Audio editor & recorder", "org.audacityteam.Audacity", "AudioVideo", "https://www.audacityteam.org"),
        ("kdenlive", "Kdenlive", "Non-linear video editor", "org.kde.kdenlive", "AudioVideo", "https://kdenlive.org"),
    ],
    "play": [
        ("steam", "Steam", "PC gaming platform by Valve", "com.valvesoftware.Steam", "Game", "https://store.steampowered.com"),
        ("retroarch", "RetroArch", "Multi-system retro emulator frontend", "org.libretro.RetroArch", "Game", "https://www.retroarch.com"),
        ("discord", "Discord", "Gaming chat & streaming", "com.discordapp.Discord", "Network", "https://discord.com"),
        ("dosbox-x", "DOSBox-X", "Cross-platform DOS & retro PC emulator", "", "Game", "https://dosbox-x.com"),
    ],
    "work": [
        ("libreoffice", "LibreOffice", "Complete open-source office suite", "org.libreoffice.LibreOffice", "Office", "https://www.libreoffice.org"),
        ("thunderbird", "Thunderbird", "Open-source email & calendar client", "org.mozilla.Thunderbird", "Network", "https://www.thunderbird.net"),
        ("slack", "Slack", "Team messaging & collaboration", "com.slack.Slack", "Network", "https://slack.com"),
        ("bitwarden", "Bitwarden", "Open-source password manager", "com.bitwarden.desktop", "Utility", "https://bitwarden.com"),
    ],
    "develop": [
        ("code", "Visual Studio Code", "Official Microsoft VS Code Snap", "com.visualstudio.code", "Development", "https://code.visualstudio.com"),
        ("postman", "Postman", "API design & testing platform", "com.getpostman.Postman", "Development", "https://www.postman.com"),
        ("docker", "Docker", "Container runtime & CLI", "", "Development", "https://www.docker.com"),
        ("kubectl", "kubectl", "Kubernetes cluster command-line tool", "", "Development", "https://kubernetes.io"),
    ],
}


def _curated_snap_meta(snap_name: str) -> dict[str, str] | None:
    low = (snap_name or "").strip().lower()
    for rows in CURATED_SNAP_STOREFRONT.values():
        for sn, name, summary, fh_id, cat, hp in rows:
            if low in (sn.lower(), name.lower()):
                return {"snap": sn, "name": name, "summary": summary, "flathub_id": fh_id, "category": cat, "homepage": hp}
    return None


def build_snap_storefront_shelf(
    section: str = "discover",
    flathub_icon_map: dict[str, str] | None = None,
    cfg: dict[str, Any] | None = None,
) -> list[AppItem]:
    if not should_show_snaps(cfg=cfg):
        return []
    installed = _installed_snaps_map()
    fmap = flathub_icon_map or {}
    rows = CURATED_SNAP_STOREFRONT.get(section, CURATED_SNAP_STOREFRONT["discover"])
    out: list[AppItem] = []
    for sn, name, summary, fh_id, cat, hp in rows:
        is_inst = sn.lower() in installed
        ver = installed.get(sn.lower(), {}).get("version") or "stable"
        icon_url = (
            (fmap.get(fh_id.lower()) if fh_id else "")
            or fmap.get(name.lower())
            or fmap.get(sn.lower())
            or resolve_origin_icon_url(homepage_url=hp, flathub_id=fh_id)
        )
        out.append(
            AppItem(
                id=f"snap:{sn}",
                name=name,
                summary=summary,
                version=ver,
                source_type="snap",
                source_label="Snap · Snapcraft",
                repo_or_remote="snapcraft.io",
                install_ref=sn,
                installed=is_inst,
                homepage_url=hp,
                icon_url=icon_url,
                icon_name=sn.lower(),
                rating=4.6,
                downloads_label="Snap · Official",
                verified=True,
                category=cat,
                arch=get_system_arch(),
                extra={"flathub_app_id": fh_id} if fh_id else {},
            )
        )
    return out


def check_snap_updates(cfg: dict[str, Any] | None = None) -> list[UpdateItem]:
    if not should_show_snaps(cfg=cfg):
        return []
    snap_bin = find_snap_binary()
    if not snap_bin:
        return []
    updates: list[UpdateItem] = []
    try:
        r = subprocess.run([snap_bin, "refresh", "--list"], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            return []
        for ln in r.stdout.splitlines()[1:]:
            parts = ln.split()
            if len(parts) < 2:
                continue
            nm, new_v = parts[0], parts[1]
            updates.append(
                UpdateItem(
                    id=f"snap:{nm}",
                    name=nm,
                    source_type="snap",
                    source_label="Snap · Snapcraft",
                    current_version="installed",
                    new_version=new_v,
                    install_ref=nm,
                )
            )
    except Exception:
        pass
    return updates


def install_snap_package(
    snap_name: str,
    classic: bool = False,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    run_priv_cb: Callable[..., int] | None = None,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    clean = re.sub(r"[^A-Za-z0-9._+-]", "", (snap_name or "").strip())
    if not clean:
        return False, "Invalid Snap package name."
    snap_bin = find_snap_binary()
    if not snap_bin:
        return False, "snapd is not installed yet. Use 'Set Up Snap / snapd' in Sources & Settings first."
    if pct_cb:
        pct_cb(15)
    cmd = [snap_bin, "install", clean] + (["--classic"] if classic else [])
    if run_priv_cb is not None:
        rc = run_priv_cb(cmd, log_cb=log_cb, proc_cb=proc_cb)
    else:
        if log_cb:
            log_cb(f"$ {' '.join(cmd)}")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        if proc_cb:
            proc_cb(proc)
        assert proc.stdout is not None
        for raw in proc.stdout:
            if log_cb and raw.strip():
                log_cb(raw.rstrip())
        rc = proc.wait()
    if rc != 0:
        return False, f"Snap install failed for '{clean}' (exit {rc})."
    if pct_cb:
        pct_cb(90)
    try:
        from .shortcut_labels import label_installed_snap_apps
        n_lbl = label_installed_snap_apps(snap_name=clean, cfg=cfg, log_cb=log_cb)
        if n_lbl and log_cb:
            log_cb(f"[+] Labeled {n_lbl} Snap shortcut(s) with 'SNAP' in Application Menu!")
    except Exception:
        pass
    if pct_cb:
        pct_cb(100)
    return True, f"Installed Snap '{clean}'!"


def remove_snap_package(
    snap_name: str,
    log_cb: Callable[[str], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    run_priv_cb: Callable[..., int] | None = None,
) -> tuple[bool, str]:
    clean = re.sub(r"[^A-Za-z0-9._+-]", "", (snap_name or "").strip())
    snap_bin = find_snap_binary()
    if not clean or not snap_bin:
        return False, "Snap package or snapd binary unavailable."
    cmd = [snap_bin, "remove", clean]
    if run_priv_cb is not None:
        rc = run_priv_cb(cmd, log_cb=log_cb, proc_cb=proc_cb)
    else:
        if log_cb:
            log_cb(f"$ {' '.join(cmd)}")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        if proc_cb:
            proc_cb(proc)
        assert proc.stdout is not None
        for raw in proc.stdout:
            if log_cb and raw.strip():
                log_cb(raw.rstrip())
        rc = proc.wait()
    if rc == 0:
        try:
            from .shortcut_labels import prune_orphaned_shortcut_overrides
            prune_orphaned_shortcut_overrides()
        except Exception:
            pass
    return rc == 0, (f"Removed Snap '{clean}'." if rc == 0 else f"Snap remove failed (exit {rc}).")


def upgrade_snap_packages(
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    run_priv_cb: Callable[..., int] | None = None,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    if not should_show_snaps(cfg=cfg):
        return True, "Snap updates hidden/disabled."
    snap_bin = find_snap_binary()
    if not snap_bin:
        return True, "snapd not installed (skipped)."
    cmd = [snap_bin, "refresh"]
    if run_priv_cb is not None:
        rc = run_priv_cb(cmd, log_cb=log_cb, proc_cb=proc_cb)
    else:
        if log_cb:
            log_cb(f"$ {' '.join(cmd)}")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        if proc_cb:
            proc_cb(proc)
        assert proc.stdout is not None
        for raw in proc.stdout:
            if log_cb and raw.strip():
                log_cb(raw.rstrip())
        rc = proc.wait()
    if rc == 0:
        try:
            from .shortcut_labels import label_installed_snap_apps, prune_orphaned_shortcut_overrides
            prune_orphaned_shortcut_overrides()
            label_installed_snap_apps(cfg=cfg, log_cb=log_cb)
        except Exception:
            pass
    if pct_cb:
        pct_cb(100 if rc == 0 else 0)
    return rc == 0, ("Snap packages updated!" if rc == 0 else f"snap refresh exited with code {rc}.")
