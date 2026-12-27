"""NixOS Native Backend & Cross-Distro Nix Package Manager Support for Chameleon Installer.

Supports two complementary modes:
  1. Native NixOS (`distro_family == "nixos"`):
     - Treats Nix / Nixpkgs as the primary native package ecosystem alongside Flatpak & AppImages.
     - Supports `nix profile` / `nix-env` user packages and `nixos-rebuild` system updates.
  2. Cross-Distro Nix on ANY other Linux distro (ImagineOS, openSUSE, Arch/CachyOS,
     Debian/Ubuntu, Fedora, Gentoo, Slackware):
     - Guided 1-click Nix installation (Determinate Nix Installer with full SELinux/systemd
       support & clean `/nix/nix-installer uninstall`, or official upstream Nix daemon installer).
     - Unified Nixpkgs search, install, remove & updates alongside native packages.
     - Automatically labels installed Nix desktop shortcuts as `ProgramName NIX` on non-NixOS
       systems so they are never confused with parallel native/Flatpak/AppImage installs.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .models import AppItem, UpdateItem, detect_distro_family, get_distro_info, get_system_arch

NIX_SEARCH_API_URLS = [
    "https://search.nixos.org/backend/latest-43-nixos-unstable/_search",
    "https://search.nixos.org/backend/latest-42-nixos-unstable/_search",
    "https://search.nixos.org/backend/latest-43-nixos-24.11/_search",
]
# Public read-only Elasticsearch credentials published by search.nixos.org frontend JS
NIX_SEARCH_AUTH = "Basic YVdWU0FMWHBadjpYOGdQSG56TDUyd0ZFZWt1eHNmUTljU2g="
NIX_USER_AGENT = "ChameleonInstaller/0.9 (+https://imagineos.net)"

NIX_EXTRA_BIN_DIRS = [
    Path("/run/current-system/sw/bin"),
    Path("/nix/var/nix/profiles/default/bin"),
    Path(os.path.expanduser("~/.nix-profile/bin")),
    Path(os.path.expanduser("~/.local/state/nix/profiles/profile/bin")),
]

NIX_DESKTOP_EXPORT_DIRS = [
    Path(os.path.expanduser("~/.nix-profile/share/applications")),
    Path(os.path.expanduser("~/.local/state/nix/profiles/profile/share/applications")),
    Path("/nix/var/nix/profiles/default/share/applications"),
    Path("/run/current-system/sw/share/applications"),
]


def find_nix_binary(name: str = "nix") -> str:
    """Locate a Nix binary (`nix`, `nix-env`, `nixos-rebuild`) even before shell PATH reload."""
    found = shutil.which(name)
    if found:
        return found
    for d in NIX_EXTRA_BIN_DIRS:
        cand = d / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return ""


def is_nixos_host() -> bool:
    return detect_distro_family() == "nixos"


def detect_nix_status() -> dict[str, Any]:
    """Return full status of Nix availability on this host."""
    nix_bin = find_nix_binary("nix")
    nix_env_bin = find_nix_binary("nix-env")
    nixos_rebuild = find_nix_binary("nixos-rebuild")
    installed = bool(nix_bin or nix_env_bin)
    version = ""
    flakes_enabled = False
    daemon_active = False

    if nix_bin:
        try:
            r = subprocess.run([nix_bin, "--version"], capture_output=True, text=True, timeout=4)
            if r.returncode == 0:
                version = r.stdout.strip()
        except Exception:
            pass
        try:
            r = subprocess.run(
                [nix_bin, "show-config"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if r.returncode == 0 and "flakes" in r.stdout:
                flakes_enabled = True
        except Exception:
            pass

    if Path("/nix/var/nix/daemon-socket/socket").exists():
        daemon_active = True
    elif shutil.which("systemctl"):
        try:
            rc = subprocess.run(
                ["systemctl", "is-active", "--quiet", "nix-daemon.service"],
                timeout=3,
            ).returncode
            daemon_active = rc == 0
        except Exception:
            pass

    return {
        "installed": installed,
        "is_nixos": is_nixos_host(),
        "nix_bin": nix_bin,
        "nix_env_bin": nix_env_bin,
        "nixos_rebuild_bin": nixos_rebuild,
        "version": version,
        "flakes_enabled": flakes_enabled,
        "daemon_active": daemon_active,
        "determinate_uninstaller": Path("/nix/nix-installer").is_file(),
    }


def _nix_env_dict() -> dict[str, str]:
    env = os.environ.copy()
    extra = [str(d) for d in NIX_EXTRA_BIN_DIRS if d.is_dir()]
    if extra:
        env["PATH"] = ":".join(extra) + ":" + env.get("PATH", "")
    return env


def _installed_nix_map() -> dict[str, dict[str, str]]:
    """Return {attr_or_name_lower: {name, attr, version, store_path}} for installed Nix packages."""
    out: dict[str, dict[str, str]] = {}
    nix_bin = find_nix_binary("nix")
    if nix_bin:
        try:
            r = subprocess.run(
                [nix_bin, "--extra-experimental-features", "nix-command flakes", "profile", "list", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
                env=_nix_env_dict(),
            )
            if r.returncode == 0 and r.stdout.strip():
                data = json.loads(r.stdout)
                elements = data.get("elements") if isinstance(data, dict) else data
                items_iter: list[tuple[str, dict]] = []
                if isinstance(elements, dict):
                    items_iter = [(k, v) for k, v in elements.items() if isinstance(v, dict)]
                elif isinstance(elements, list):
                    items_iter = [(str(i), v) for i, v in enumerate(elements) if isinstance(v, dict)]
                for key_name, el in items_iter:
                    attr_path = str(el.get("attrPath") or "")
                    # e.g. legacyPackages.x86_64-linux.firefox -> firefox
                    attr = attr_path.rsplit(".", 1)[-1] if attr_path else key_name
                    store_paths = el.get("storePaths") or []
                    sp = str(store_paths[0]) if store_paths else ""
                    ver = ""
                    if sp:
                        base = os.path.basename(sp)
                        m = re.match(r"^[a-z0-9]{32}-(.+?)-([0-9][A-Za-z0-9._+-]*)$", base)
                        if m:
                            ver = m.group(2)
                    entry = {
                        "name": attr or key_name,
                        "attr": attr or key_name,
                        "profile_key": key_name,
                        "version": ver or "Nix Profile",
                        "store_path": sp,
                    }
                    out[(attr or key_name).lower()] = entry
                    if key_name:
                        out[key_name.lower()] = entry
        except Exception:
            pass

    nix_env = find_nix_binary("nix-env")
    if not out and nix_env:
        try:
            r = subprocess.run([nix_env, "-q"], capture_output=True, text=True, timeout=10, env=_nix_env_dict())
            if r.returncode == 0:
                for ln in r.stdout.splitlines():
                    ln = ln.strip()
                    if not ln:
                        continue
                    m = re.match(r"^(.+?)-([0-9][A-Za-z0-9._+-]*)$", ln)
                    nm = m.group(1) if m else ln
                    ver = m.group(2) if m else "installed"
                    out[nm.lower()] = {"name": nm, "attr": nm, "profile_key": nm, "version": ver, "store_path": ""}
        except Exception:
            pass
    return out


def list_installed_nix(filter_q: str = "", limit: int = 250) -> list[AppItem]:
    """List installed Nix packages across NixOS and non-NixOS systems."""
    installed = _installed_nix_map()
    qlow = filter_q.lower().strip()
    seen: set[str] = set()
    items: list[AppItem] = []
    nixos = is_nixos_host()
    lbl = "NixOS · Nixpkgs" if nixos else "Nix · Nixpkgs"

    for entry in installed.values():
        attr = entry["attr"]
        if attr.lower() in seen:
            continue
        seen.add(attr.lower())
        if qlow and qlow not in attr.lower():
            continue
        items.append(
            AppItem(
                id=f"nix:{attr}",
                name=attr,
                summary=f"Installed Nix package ({attr})",
                version=entry.get("version") or "Nix",
                source_type="nix",
                source_label=lbl,
                repo_or_remote="nixpkgs",
                install_ref=attr,
                installed=True,
                icon_name=attr,
                verified=True,
                arch=get_system_arch(),
                extra={"profile_key": entry.get("profile_key", attr), "store_path": entry.get("store_path", "")},
            )
        )
    items.sort(key=lambda x: x.name.lower())
    return items[:limit]


def _search_nix_online(query: str, limit: int = 25) -> list[dict[str, Any]]:
    """Fast Nixpkgs search via search.nixos.org backend (works even before Nix is installed locally)."""
    body = {
        "from": 0,
        "size": limit,
        "query": {
            "bool": {
                "filter": [{"term": {"type": "package"}}],
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            "fields": [
                                "package_attr_name^9",
                                "package_pname^6",
                                "package_description^2",
                                "package_longDescription",
                            ],
                            "type": "best_fields",
                        }
                    }
                ],
            }
        },
        "_source": [
            "package_attr_name",
            "package_pname",
            "package_pversion",
            "package_description",
            "package_homepage",
            "package_license_set",
            "package_maintainers_set",
        ],
    }
    raw_body = json.dumps(body).encode("utf-8")
    for url in NIX_SEARCH_API_URLS:
        try:
            req = urllib.request.Request(
                url,
                data=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": NIX_SEARCH_AUTH,
                    "User-Agent": NIX_USER_AGENT,
                },
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            hits = ((data.get("hits") or {}).get("hits") or [])
            if hits:
                return [h.get("_source") or {} for h in hits if isinstance(h, dict)]
        except Exception:
            continue
    return []


def _search_nix_local(query: str, limit: int = 25) -> list[dict[str, Any]]:
    """Fallback local Nixpkgs search via `nix search nixpkgs <query> --json`."""
    nix_bin = find_nix_binary("nix")
    if not nix_bin:
        return []
    try:
        r = subprocess.run(
            [nix_bin, "--extra-experimental-features", "nix-command flakes", "search", "nixpkgs", query, "--json"],
            capture_output=True,
            text=True,
            timeout=25,
            env=_nix_env_dict(),
        )
        if r.returncode != 0 or not r.stdout.strip():
            return []
        data = json.loads(r.stdout)
        out: list[dict[str, Any]] = []
        for full_attr, meta in list(data.items())[:limit]:
            attr = full_attr.rsplit(".", 1)[-1]
            out.append(
                {
                    "package_attr_name": attr,
                    "package_pname": meta.get("pname") or attr,
                    "package_pversion": meta.get("version") or "",
                    "package_description": meta.get("description") or "",
                }
            )
        return out
    except Exception:
        return []


def search_nix(query: str, limit: int = 25, online_override: list[dict[str, Any]] | None = None) -> list[AppItem]:
    """Search Nixpkgs (online search.nixos.org primary, local `nix search` fallback)."""
    q = query.strip()
    if not q:
        return []
    installed = _installed_nix_map()
    raw_hits = online_override if online_override is not None else _search_nix_online(q, limit=limit)
    if not raw_hits and online_override is None:
        raw_hits = _search_nix_local(q, limit=limit)

    nixos = is_nixos_host()
    lbl = "NixOS · Nixpkgs" if nixos else "Nix · Nixpkgs"
    items: list[AppItem] = []
    seen: set[str] = set()

    for h in raw_hits[:limit]:
        attr = str(h.get("package_attr_name") or h.get("package_pname") or "").strip()
        if not attr or attr.lower() in seen:
            continue
        seen.add(attr.lower())
        pname = str(h.get("package_pname") or attr).strip()
        ver = str(h.get("package_pversion") or "nixpkgs").strip()
        desc = str(h.get("package_description") or f"Nixpkgs package ({attr})").strip()
        hp_list = h.get("package_homepage") or []
        hp = str(hp_list[0]) if isinstance(hp_list, list) and hp_list else (str(hp_list) if isinstance(hp_list, str) else "")
        lic_list = h.get("package_license_set") or []
        lic = ", ".join(str(x) for x in lic_list[:2]) if isinstance(lic_list, list) else ""
        maint_list = h.get("package_maintainers_set") or []
        maint = str(maint_list[0]) if isinstance(maint_list, list) and maint_list else ""
        is_inst = attr.lower() in installed or pname.lower() in installed

        items.append(
            AppItem(
                id=f"nix:{attr}",
                name=pname,
                summary=desc,
                version=installed.get(attr.lower(), {}).get("version") or ver,
                source_type="nix",
                source_label=lbl,
                repo_or_remote="nixpkgs",
                install_ref=attr,
                installed=is_inst,
                homepage_url=hp,
                icon_name=pname.lower(),
                downloads_label="Nixpkgs · Reproducible",
                verified=True,
                license_name=lic,
                repo_maintainer=maint,
                arch=get_system_arch(),
            )
        )
    return items


def check_nix_updates() -> list[UpdateItem]:
    """Check if Nix profile packages are present (Nix profile upgrades atomically on Update All)."""
    st = detect_nix_status()
    if not st["installed"]:
        return []
    installed = _installed_nix_map()
    if not installed:
        return []
    # Nix profile does not expose a fast dry-run version diff without evaluating full nixpkgs;
    # surface a single clean Nixpkgs profile sync item when user has Nix profile packages installed.
    return [
        UpdateItem(
            id="nix:profile-all",
            name=f"Nixpkgs Profile ({len(installed)} package(s))",
            source_type="nix",
            source_label="NixOS · Nixpkgs" if st["is_nixos"] else "Nix · Nixpkgs",
            current_version="installed",
            new_version="latest nixpkgs",
            install_ref="--all",
        )
    ]


def build_nix_setup_command(method: str = "determinate") -> list[str]:
    """Return the installer command to set up Nix on any non-NixOS Linux distro.

    Methods:
      - 'determinate' (default, recommended): Determinate Nix Installer — native SELinux,
        systemd & immutable-distro support, enables flakes automatically, and ships with
        clean `/nix/nix-installer uninstall`.
      - 'official': Official upstream nixos.org multi-user daemon installer (`--daemon`).
    """
    if method == "official":
        return [
            "bash",
            "-c",
            "set -euo pipefail; "
            "TMP=$(mktemp -d /tmp/chameleon-nix-inst.XXXXXX); trap 'rm -rf \"$TMP\"' EXIT; "
            "curl -fsSL --proto '=https' --tlsv1.2 https://nixos.org/nix/install -o \"$TMP/install-nix.sh\"; "
            "sh \"$TMP/install-nix.sh\" --daemon --yes; "
            "mkdir -p /etc/nix; "
            "grep -q 'experimental-features' /etc/nix/nix.conf 2>/dev/null || "
            "echo 'experimental-features = nix-command flakes' >> /etc/nix/nix.conf",
        ]
    return [
        "bash",
        "-c",
        "set -euo pipefail; "
        "TMP=$(mktemp -d /tmp/chameleon-nix-inst.XXXXXX); trap 'rm -rf \"$TMP\"' EXIT; "
        "curl -fsSL --proto '=https' --tlsv1.2 https://install.determinate.systems/nix -o \"$TMP/nix-installer.sh\"; "
        "sh \"$TMP/nix-installer.sh\" install --no-confirm",
    ]


def ensure_nix_xdg_profile_script(home_dir: Path | None = None) -> None:
    """Ensure ~/.profile exports ~/.nix-profile/share in XDG_DATA_DIRS on non-NixOS distros."""
    if is_nixos_host():
        return
    home = home_dir or Path(os.path.expanduser("~"))
    marker = "# Chameleon Installer: expose Nix profile apps to desktop launchers"
    snippet = (
        f"\n{marker}\n"
        'if [ -d "$HOME/.nix-profile/share" ]; then\n'
        '    case ":${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:" in\n'
        '        *":$HOME/.nix-profile/share:"*) ;;\n'
        '        *) export XDG_DATA_DIRS="$HOME/.nix-profile/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}" ;;\n'
        "    esac\n"
        "fi\n"
    )
    for rc_name in (".profile", ".xprofile"):
        p = home / rc_name
        try:
            existing = p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""
            if marker not in existing:
                p.write_text(existing + snippet, encoding="utf-8")
        except OSError:
            pass


def install_nix_package(
    attr: str,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    """Install a Nixpkgs package and (on non-NixOS hosts) label its desktop shortcuts with 'NIX'."""
    clean_attr = re.sub(r"[^A-Za-z0-9._+-]", "", attr.strip())
    if not clean_attr:
        return False, "Invalid Nix package attribute name."

    nix_bin = find_nix_binary("nix")
    nix_env = find_nix_binary("nix-env")
    if not nix_bin and not nix_env:
        return (
            False,
            "Nix is not installed on this system yet. Use Sources & Settings -> 'Set Up Nix Package Manager' "
            "(or run `chameleon-installer --setup-nix`) first!",
        )

    if pct_cb:
        pct_cb(15)
    if nix_bin:
        cmd = [
            nix_bin,
            "--extra-experimental-features",
            "nix-command flakes",
            "profile",
            "install",
            f"nixpkgs#{clean_attr}",
        ]
    else:
        cmd = [nix_env, "-iA", f"nixpkgs.{clean_attr}"]

    if log_cb:
        log_cb(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=_nix_env_dict())
    if proc_cb:
        proc_cb(proc)
    assert proc.stdout is not None
    for raw in proc.stdout:
        if log_cb and raw.strip():
            log_cb(raw.rstrip())
    rc = proc.wait()
    if rc != 0:
        return False, f"Nix install failed for '{clean_attr}' (exit {rc})."

    if pct_cb:
        pct_cb(90)
    # On non-NixOS distros, append ' NIX' to desktop shortcuts & mirror into ~/.local/share/applications/
    if not is_nixos_host():
        ensure_nix_xdg_profile_script()
        try:
            from .shortcut_labels import label_installed_nix_apps
            n_lbl = label_installed_nix_apps(cfg=cfg, log_cb=log_cb)
            if n_lbl and log_cb:
                log_cb(f"[+] Labeled {n_lbl} Nix desktop shortcut(s) with 'NIX' in Application Menu!")
        except Exception:
            pass
    if pct_cb:
        pct_cb(100)
    return True, f"Installed Nix package '{clean_attr}'!"


def remove_nix_package(
    attr: str,
    profile_key: str = "",
    log_cb: Callable[[str], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
) -> tuple[bool, str]:
    """Remove an installed Nix package and prune any orphaned NIX shortcut overrides."""
    target = (profile_key or attr).strip()
    if not target:
        return False, "Missing Nix package identifier."
    nix_bin = find_nix_binary("nix")
    nix_env = find_nix_binary("nix-env")
    if nix_bin:
        cmd = [nix_bin, "--extra-experimental-features", "nix-command flakes", "profile", "remove", target]
    elif nix_env:
        cmd = [nix_env, "-e", target]
    else:
        return False, "Nix is not installed."

    if log_cb:
        log_cb(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=_nix_env_dict())
    if proc_cb:
        proc_cb(proc)
    assert proc.stdout is not None
    for raw in proc.stdout:
        if log_cb and raw.strip():
            log_cb(raw.rstrip())
    rc = proc.wait()
    if rc == 0 and not is_nixos_host():
        try:
            from .shortcut_labels import prune_orphaned_shortcut_overrides
            prune_orphaned_shortcut_overrides()
        except Exception:
            pass
    return rc == 0, (f"Removed Nix package '{target}'." if rc == 0 else f"Nix remove failed (exit {rc}).")


def upgrade_nix_packages(
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    """Upgrade all user Nix profile packages (and re-sync NIX shortcut labels on non-NixOS)."""
    nix_bin = find_nix_binary("nix")
    nix_env = find_nix_binary("nix-env")
    if not nix_bin and not nix_env:
        return True, "Nix not installed (skipped)."
    if nix_bin:
        cmd = [nix_bin, "--extra-experimental-features", "nix-command flakes", "profile", "upgrade", "--all"]
    else:
        cmd = [nix_env, "-u", "*"]
    if log_cb:
        log_cb(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=_nix_env_dict())
    if proc_cb:
        proc_cb(proc)
    assert proc.stdout is not None
    for raw in proc.stdout:
        if log_cb and raw.strip():
            log_cb(raw.rstrip())
    rc = proc.wait()
    if rc == 0 and not is_nixos_host():
        try:
            from .shortcut_labels import label_installed_nix_apps, prune_orphaned_shortcut_overrides
            prune_orphaned_shortcut_overrides()
            label_installed_nix_apps(cfg=cfg, log_cb=log_cb)
        except Exception:
            pass
    if pct_cb:
        pct_cb(100 if rc == 0 else 0)
    return rc == 0, ("Nix packages updated!" if rc == 0 else f"Nix upgrade exited with code {rc}.")
