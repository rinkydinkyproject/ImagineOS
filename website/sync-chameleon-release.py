#!/usr/bin/env python3
"""Sync website/chameleon-latest.json from chameleon-installer metadata & dist packages.

Called automatically by publish-release.sh (and whenever Chameleon releases are updated)
so https://imagineos.net/ always reflects the current Chameleon Installer & TUI version,
download URLs, file sizes, and recent release highlights without manual HTML edits.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHAM_DIR = ROOT / "chameleon-installer"
WEB_DIR = ROOT / "website"
OUT_JSON = WEB_DIR / "chameleon-latest.json"
REPO = "rinkydinkyproject/ImagineOS"


def _read_version() -> str:
    init_py = CHAM_DIR / "chameleon" / "__init__.py"
    txt = init_py.read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', txt)
    if not m:
        raise RuntimeError("Could not parse __version__ from chameleon/__init__.py")
    return m.group(1).strip()


def _fmt_kb(path: Path) -> str:
    if not path.is_file():
        return ""
    kb = max(1, round(path.stat().st_size / 1024))
    return f"{kb} KB"


def _collect_dist_assets(tag: str, ver_full: str) -> dict[str, dict[str, str]]:
    dist = CHAM_DIR / "dist"
    base_url = f"https://github.com/{REPO}/releases/download/{tag}"

    # Extract numeric stem e.g. 0.9.9 and date 20261226
    m = re.match(r"^(\d+\.\d+\.\d+)(?:-[A-Za-z]+)?(?:-(\d{8}))?", ver_full)
    num = m.group(1) if m else ver_full
    dstamp = m.group(2) if (m and m.group(2)) else ""
    rpm_v = f"{num}.{dstamp}" if dstamp else num
    deb_v = f"{num}.beta.{dstamp}-1" if dstamp else f"{num}-1"  # GitHub converts ~ to . on upload
    under_v = f"{num}_beta{dstamp}" if dstamp else num

    def _pick(glob_pat: str, fallback_name: str, gh_name_override: str = "") -> dict[str, str]:
        matches = sorted(dist.glob(glob_pat)) if dist.is_dir() else []
        p = matches[-1] if matches else None
        fname = gh_name_override or (p.name.replace("~", ".") if p else fallback_name)
        return {
            "filename": fname,
            "url": f"{base_url}/{fname}",
            "size": _fmt_kb(p) if p else "",
        }

    return {
        "opensuse_rpm": _pick(f"imagineos-chameleon-{rpm_v}*.rpm", f"imagineos-chameleon-{rpm_v}-1.noarch.rpm"),
        "fedora_rpm": _pick(f"chameleon-installer-fedora-{rpm_v}*.rpm", f"chameleon-installer-fedora-{rpm_v}-1.noarch.rpm"),
        "arch_pkg": _pick(f"chameleon-installer-{rpm_v}*.pkg.tar.*", f"chameleon-installer-{rpm_v}-1-any.pkg.tar.zst"),
        "debian_deb": _pick(f"chameleon-installer_{num}*.deb", f"chameleon-installer_{deb_v}_all.deb", gh_name_override=f"chameleon-installer_{deb_v}_all.deb"),
        "slackware_txz": _pick(f"chameleon-installer-{under_v}*.txz", f"chameleon-installer-{under_v}-noarch-1_imos.txz"),
        "gentoo_ebuild": _pick(f"chameleon-installer-{under_v}*.ebuild", f"chameleon-installer-{under_v}.ebuild"),
        "nixos_flake": _pick(f"chameleon-installer-nixos-flake-{ver_full}*.tar.gz", f"chameleon-installer-nixos-flake-{ver_full}.tar.gz"),
        "universal_tar": _pick(f"chameleon-installer-{under_v}.tar.gz", f"chameleon-installer-{under_v}.tar.gz"),
        "sha256sums": {"filename": "SHA256SUMS.txt", "url": f"{base_url}/SHA256SUMS.txt", "size": "1 KB"},
    }


def _load_existing_changelog() -> list[dict]:
    if OUT_JSON.is_file():
        try:
            d = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            if isinstance(d.get("changelog"), list) and d["changelog"]:
                return d["changelog"]
        except Exception:
            pass
    return [
        {
            "version": "0.9.9-BETA",
            "date": "2026-12-26",
            "items": [
                "Cross-Machine App & Data Backup, Migration & Import Wizard (GUI, TUI & imos CLI): Export portable SHA-256-verified .tar.gz bundles of Flatpaks (+ ~/.var/app data), AppImages (+ binaries or GitHub repos), PWAs (+ isolated Helium/LibreWolf profiles), Nixpkgs & 3rd-party flakes, Snaps, hardware-filtered Native/Community packages & opt-in configs — with selective non-destructive restore, cross-distro mapping, CPU arch-mismatch handling, and built-in caveats.",
                "PWA SponsorBlock Suppression: Automatically disables SponsorBlock in Helium (--disable-extensions) and LibreWolf (runOncePerModification.extensionsInstall) PWAs — including existing PWAs — keeping SponsorBlock strictly restricted to the main browser's first run.",
            ],
        },
        {
            "version": "0.9.8-BETA",
            "date": "2026-12-26",
            "items": [
                "True Single-Login Architecture (All Distros): Serialized prompt lock prevents overlapping dialogs, SELinux/AppArmor-proof sudo -S RAM piping, encrypted single-use tmpfs auth handoff across auto-restarts, and openSUSE !targetpw fix.",
                "Universal Cross-Distro Immutable Detection & Live User-Space Overlay Self-Updates: Detects ImagineOS Immutable, MicroOS/Aeon/Kalpa, Silverblue/Kinoite/Bazzite, SteamOS, Vanilla OS, BlendOS, Endless OS, NixOS & read-only /usr — updating Chameleon live into ~/.local/lib/chameleon-installer/overlay with zero root prompt while clearly reminding users that other OS updates still require a reboot.",
            ],
        },
        {
            "version": "0.9.7-BETA",
            "date": "2026-12-26",
            "items": [
                "Single-Instance Lock & IPC Window Activation: Enforces strictly one GUI and one Tray instance per user session via fcntl.flock + 0600 Unix domain socket, forwarding CLI args and focusing the running window.",
                "Clickable Desktop Toast Notifications in Tray: Native notify-send desktop popups with Review & Update, Update All Now, and Security Advisories action buttons (with Qt tray fallback and 4-hour pending update reminders), plus renamed the ImagineOS Cockpit sidebar shortcut to System Settings.",
            ],
        },
        {
            "version": "0.9.6-BETA",
            "date": "2026-12-26",
            "items": [
                "Unified Progressive Web Apps (PWA) Store & Engine (Helium + LibreWolf): 39 categorized PWAs + custom URL PWA creator with origin website icons, isolated profiles, ProgramName PWA launchers, and automatic Helium/LibreWolf backend installation.",
                "ImagineOS / openSUSE Panel & Taskbar Swapper + System Settings Shortcut: 1-click removal of Myrlyn & Bazaar shortcuts from the KDE Plasma panel/favorites (keeping both installed) with Chameleon pinned in their place.",
            ],
        },
        {
            "version": "0.9.5-BETA",
            "date": "2026-12-26",
            "items": [
                "Integrated System Updater, Cross-Distro imos CLI Wrapper & Terminal TUI Launcher: Merged ImagineOS's System Updater UI into Chameleon, bundled chameleon-tui and cross-distro imos CLI across all 9 packages, and shipped the ImagineOS cosmic lightbulb ASCII fastfetch banner across bash, zsh, fish & TTYs.",
            ],
        },
    ]


def _maybe_prepend_git_release_entry(changelog: list[dict], short_ver: str, date_iso: str) -> list[dict]:
    if any(c.get("version") == short_ver for c in changelog):
        return changelog
    # Auto-collect recent chameleon commit subjects for any brand-new version
    items: list[str] = []
    try:
        res = subprocess.run(
            ["git", "-C", str(ROOT), "log", "-n", "5", "--pretty=format:%s", "--", "chameleon-installer"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            items = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()][:4]
    except Exception:
        pass
    if not items:
        items = [f"Updated Chameleon Installer & Chameleon-TUI to {short_ver} across all 9 Linux distribution packages."]
    return [{"version": short_ver, "date": date_iso, "items": items}, *changelog[:9]]


def main() -> int:
    ver_full = _read_version()
    m_date = re.search(r"(\d{4})(\d{2})(\d{2})", ver_full)
    date_iso = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}" if m_date else "2026-12-26"
    short_ver = re.sub(r"-\d{8}$", "", ver_full)
    tag = f"chameleon-v{ver_full}"

    changelog = _maybe_prepend_git_release_entry(_load_existing_changelog(), short_ver, date_iso)
    payload = {
        "version": ver_full,
        "short_version": short_ver,
        "date": date_iso,
        "tag": tag,
        "release_url": f"https://github.com/{REPO}/releases/tag/{tag}",
        "assets": _collect_dist_assets(tag, ver_full),
        "changelog": changelog,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"[+] Synced {OUT_JSON} -> Chameleon {short_ver} ({tag})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
