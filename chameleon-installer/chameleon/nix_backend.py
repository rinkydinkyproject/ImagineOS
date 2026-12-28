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

import base64
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .metadata import resolve_origin_icon_url
from .models import AppItem, UpdateItem, detect_distro_family, get_distro_info, get_system_arch

NIX_SEARCH_DEFAULT_SCHEMA = 53
NIX_SEARCH_API_URLS = [
    f"https://search.nixos.org/backend/latest-{NIX_SEARCH_DEFAULT_SCHEMA}-nixos-unstable/_search",
    f"https://search.nixos.org/backend/latest-{NIX_SEARCH_DEFAULT_SCHEMA}-nixos-26.11/_search",
    f"https://search.nixos.org/backend/latest-{NIX_SEARCH_DEFAULT_SCHEMA}-nixos-26.05/_search",
]
# Public read-only Elasticsearch credentials published by search.nixos.org frontend JS
NIX_SEARCH_AUTH = "Basic YVdWU0FMWHBadjpYOGdQSG56TDUyd0ZFZWt1eHNmUTljU2g="
NIX_USER_AGENT = "ChameleonInstaller/0.9 (+https://imagineos.net)"
NIX_SCHEMA_CACHE_FILE = Path(os.path.expanduser("~/.cache/chameleon/nix_search_schema.json"))
NIX_SCHEMA_CACHE_TTL = 86400  # 24 hours
_NIX_SEARCH_CFG_MEM: dict[str, Any] | None = None


def _discover_nix_search_schema(force: bool = False) -> tuple[list[str], str]:
    """Return live (urls, auth_header) for search.nixos.org, auto-discovering schema bumps on 404."""
    global _NIX_SEARCH_CFG_MEM
    now = time.time()
    if not force and _NIX_SEARCH_CFG_MEM and (now - float(_NIX_SEARCH_CFG_MEM.get("ts", 0))) < NIX_SCHEMA_CACHE_TTL:
        return list(_NIX_SEARCH_CFG_MEM["urls"]), str(_NIX_SEARCH_CFG_MEM["auth"])

    if not force and NIX_SCHEMA_CACHE_FILE.is_file():
        try:
            cached = json.loads(NIX_SCHEMA_CACHE_FILE.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("urls")
                and cached.get("auth")
                and (now - float(cached.get("ts", 0))) < NIX_SCHEMA_CACHE_TTL
            ):
                _NIX_SEARCH_CFG_MEM = cached
                return list(cached["urls"]), str(cached["auth"])
        except Exception:
            pass

    if not force:
        return list(NIX_SEARCH_API_URLS), NIX_SEARCH_AUTH

    # Live auto-discovery from search.nixos.org frontend bundle
    try:
        req = urllib.request.Request("https://search.nixos.org/packages", headers={"User-Agent": NIX_USER_AGENT})
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        js_urls = re.findall(r'src="([^"]*index\.[^"]+\.js[^"]*)"', html) or re.findall(r'src="([^"]+\.js[^"]*)"', html)
        schema_ver: int | None = None
        auth_hdr = NIX_SEARCH_AUTH
        branches: list[str] = ["nixos-unstable"]
        for u in js_urls[:4]:
            full = u if u.startswith("http") else "https://search.nixos.org" + (u if u.startswith("/") else "/" + u)
            try:
                jreq = urllib.request.Request(full, headers={"User-Agent": NIX_USER_AGENT})
                with urllib.request.urlopen(jreq, timeout=8) as jr:
                    js = jr.read().decode("utf-8", errors="ignore")
                m_ver = re.search(r'elasticsearchMappingSchemaVersion\s*:\s*parseInt\(\s*["\'](\d+)["\']\s*\)', js)
                if m_ver:
                    schema_ver = int(m_ver.group(1))
                m_u = re.search(r'elasticsearchUsername\s*:\s*["\']([^"\']+)["\']', js)
                m_p = re.search(r'elasticsearchPassword\s*:\s*["\']([^"\']+)["\']', js)
                if m_u and m_p:
                    tok = base64.b64encode(f"{m_u.group(1)}:{m_p.group(1)}".encode("utf-8")).decode("ascii")
                    auth_hdr = f"Basic {tok}"
                found_br = re.findall(r'"branch"\s*:\s*"(nixos-[0-9.]+)"', js)
                for b in reversed(found_br):
                    if b not in branches:
                        branches.append(b)
                if schema_ver is not None:
                    break
            except Exception:
                continue
        if schema_ver is not None:
            urls = [f"https://search.nixos.org/backend/latest-{schema_ver}-{b}/_search" for b in branches[:3]]
            payload = {"ts": now, "schema": schema_ver, "urls": urls, "auth": auth_hdr}
            _NIX_SEARCH_CFG_MEM = payload
            try:
                NIX_SCHEMA_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                NIX_SCHEMA_CACHE_FILE.write_text(json.dumps(payload), encoding="utf-8")
            except OSError:
                pass
            return urls, auth_hdr
    except Exception:
        pass
    return list(NIX_SEARCH_API_URLS), NIX_SEARCH_AUTH


def _post_nix_search(body: dict[str, Any], timeout: int = 8) -> list[dict[str, Any]]:
    """POST a query to search.nixos.org, auto-refreshing the schema index on 404/401/403."""
    raw_body = json.dumps(body).encode("utf-8")
    urls, auth_hdr = _discover_nix_search_schema(force=False)
    for attempt in range(2):
        need_rediscover = False
        for url in urls:
            try:
                req = urllib.request.Request(
                    url,
                    data=raw_body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": auth_hdr,
                        "User-Agent": NIX_USER_AGENT,
                    },
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                hits = (data.get("hits") or {}).get("hits") or []
                return [h.get("_source") or {} for h in hits if isinstance(h, dict)]
            except urllib.error.HTTPError as he:
                if he.code in (401, 403, 404):
                    need_rediscover = True
                continue
            except Exception:
                continue
        if need_rediscover and attempt == 0:
            new_urls, new_auth = _discover_nix_search_schema(force=True)
            if new_urls != urls or new_auth != auth_hdr:
                urls, auth_hdr = new_urls, new_auth
                continue
        break
    return []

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
                        "original_url": str(el.get("originalUrl") or ""),
                        "flake_url": str(el.get("url") or ""),
                        "source_kind": "profile",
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
                    out[nm.lower()] = {
                        "name": nm,
                        "attr": nm,
                        "profile_key": nm,
                        "version": ver,
                        "store_path": "",
                        "original_url": "",
                        "flake_url": "",
                        "source_kind": "nix-env",
                    }
        except Exception:
            pass
    return out


def _unique_installed_nix(installed_map: dict[str, dict[str, str]] | None = None) -> list[dict[str, str]]:
    """Return deduplicated installed Nix package entries keyed by profile_key."""
    imap = installed_map if installed_map is not None else _installed_nix_map()
    seen: set[str] = set()
    entries: list[dict[str, str]] = []
    for e in imap.values():
        k = (e.get("profile_key") or e.get("attr") or e.get("name") or "").lower()
        if not k or k in seen:
            continue
        seen.add(k)
        entries.append(e)
    return entries


def _find_local_nix_desktop_icon(store_path: str, attr: str) -> str:
    """Extract the real `Icon=` name or path from an installed Nix package's .desktop file."""
    cand_dirs: list[Path] = []
    if store_path:
        sp_apps = Path(store_path) / "share" / "applications"
        if sp_apps.is_dir():
            cand_dirs.append(sp_apps)
    cand_dirs.extend(d for d in NIX_DESKTOP_EXPORT_DIRS if d.is_dir())
    alow = attr.lower().replace("_", "-")
    for d in cand_dirs:
        try:
            for fp in sorted(d.glob("*.desktop")):
                stem = fp.stem.lower().replace("_", "-")
                if d.parent.parent == Path(store_path) or alow in stem or stem in alow:
                    txt = fp.read_text(encoding="utf-8", errors="ignore")
                    m = re.search(r"^\s*Icon\s*=\s*(.+?)\s*$", txt, re.M)
                    if m:
                        ico = m.group(1).strip()
                        if ico:
                            return ico
        except OSError:
            continue
    return attr.lower()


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
        sp = entry.get("store_path", "")
        curated = _curated_nix_meta(attr)
        hp = curated["homepage"] if curated else ""
        fh_id = curated["flathub_id"] if curated else ""
        icon_name = _find_local_nix_desktop_icon(sp, attr)
        icon_url = resolve_origin_icon_url(homepage_url=hp, flathub_id=fh_id) if (hp or fh_id) else ""
        extra = {"profile_key": entry.get("profile_key", attr), "store_path": sp}
        if fh_id:
            extra["flathub_app_id"] = fh_id
        items.append(
            AppItem(
                id=f"nix:{attr}",
                name=curated["name"] if curated else attr,
                summary=curated["summary"] if curated else f"Installed Nix package ({attr})",
                version=entry.get("version") or "Nix",
                source_type="nix",
                source_label=lbl,
                repo_or_remote="nixpkgs",
                install_ref=attr,
                installed=True,
                homepage_url=hp,
                icon_url=icon_url,
                icon_name=icon_name,
                verified=True,
                arch=get_system_arch(),
                extra=extra,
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
    return _post_nix_search(body, timeout=8)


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
        curated = _curated_nix_meta(attr) or _curated_nix_meta(pname)
        if not hp and curated:
            hp = curated["homepage"]
        fh_id = curated["flathub_id"] if curated else ""
        lic_list = h.get("package_license_set") or []
        lic = ", ".join(str(x) for x in lic_list[:2]) if isinstance(lic_list, list) else ""
        maint_list = h.get("package_maintainers_set") or []
        maint = str(maint_list[0]) if isinstance(maint_list, list) and maint_list else ""
        is_inst = attr.lower() in installed or pname.lower() in installed
        icon_url = resolve_origin_icon_url(homepage_url=hp, flathub_id=fh_id)
        extra: dict[str, Any] = {}
        if fh_id:
            extra["flathub_app_id"] = fh_id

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
                icon_url=icon_url,
                icon_name=pname.lower(),
                downloads_label="Nixpkgs · Reproducible",
                verified=True,
                license_name=lic,
                repo_maintainer=maint,
                arch=get_system_arch(),
                extra=extra,
            )
        )
    return items


def _ver_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver or "")
    return tuple(int(n) for n in nums[:6])


def _nix_versions_differ_newer(current: str, upstream: str) -> bool:
    """Return True when `upstream` represents a genuinely newer version than `current`."""
    c = (current or "").strip().lstrip("vV")
    u = (upstream or "").strip().lstrip("vV")
    if not u or u.lower() in ("nixpkgs", "latest", "installed", "nix profile"):
        return False
    if not c or c.lower() in ("nixpkgs", "installed", "nix profile"):
        return True
    if c == u:
        return False
    ct, ut = _ver_tuple(c), _ver_tuple(u)
    if ct and ut:
        if ut != ct:
            return ut > ct
        return False
    return c != u


def _batch_lookup_nixpkgs_versions(attrs: list[str]) -> dict[str, str]:
    """Batch-query search.nixos.org for the latest nixpkgs-unstable versions of installed attrs."""
    clean = sorted({a.strip() for a in attrs if a and a.strip()})
    if not clean:
        return {}
    body = {
        "from": 0,
        "size": max(len(clean) * 2, 20),
        "query": {
            "bool": {
                "filter": [
                    {"term": {"type": "package"}},
                    {"terms": {"package_attr_name": clean}},
                ]
            }
        },
        "_source": ["package_attr_name", "package_pname", "package_pversion"],
    }
    hits = _post_nix_search(body, timeout=8)
    out: dict[str, str] = {}
    for h in hits:
        attr = str(h.get("package_attr_name") or "").strip()
        ver = str(h.get("package_pversion") or "").strip()
        if attr and ver:
            out[attr.lower()] = ver
    return out


def _probe_nix_profile_dry_run(nix_bin: str) -> tuple[bool, list[str]]:
    """Run `nix profile upgrade --all --dry-run` and return (ok, lines_indicating_changes)."""
    try:
        r = subprocess.run(
            [nix_bin, "--extra-experimental-features", "nix-command flakes", "profile", "upgrade", "--all", "--dry-run"],
            capture_output=True,
            text=True,
            timeout=20,
            env=_nix_env_dict(),
        )
        combined = "\n".join(filter(None, [r.stdout, r.stderr]))
        if r.returncode != 0:
            return False, []
        change_lines = [
            ln.strip()
            for ln in combined.splitlines()
            if re.search(
                r"(upgrading\s+'|these\s+\d+\s+path|will be fetched|will be built|updating\s+element)",
                ln,
                re.I,
            )
        ]
        return True, change_lines
    except Exception:
        return False, []


def check_nix_updates() -> list[UpdateItem]:
    """Check installed Nix profile packages against latest Nixpkgs versions (no phantom updates)."""
    st = detect_nix_status()
    if not st["installed"]:
        return []
    entries = _unique_installed_nix(_installed_nix_map())
    if not entries:
        return []

    lbl = "NixOS · Nixpkgs" if st["is_nixos"] else "Nix · Nixpkgs"
    updates: list[UpdateItem] = []

    nixpkgs_entries = [
        e for e in entries
        if not e.get("original_url") or "nixpkgs" in e.get("original_url", "").lower()
    ]
    third_party_entries = [e for e in entries if e not in nixpkgs_entries]

    # Fast single-request online version check for nixpkgs-installed packages
    online_versions = _batch_lookup_nixpkgs_versions([e["attr"] for e in nixpkgs_entries])
    unresolved_any = False

    for e in nixpkgs_entries:
        attr = e["attr"]
        pkey = e.get("profile_key") or attr
        cur_ver = e.get("version") or "installed"
        up_ver = online_versions.get(attr.lower(), "")
        if not up_ver:
            unresolved_any = True
            continue
        if _nix_versions_differ_newer(cur_ver, up_ver):
            curated = _curated_nix_meta(attr)
            updates.append(
                UpdateItem(
                    id=f"nix:{pkey}",
                    name=curated["name"] if curated else attr,
                    source_type="nix",
                    source_label=lbl,
                    current_version=cur_ver,
                    new_version=up_ver,
                    install_ref=pkey,
                    extra={"attr": attr, "original_url": e.get("original_url", "")},
                )
            )

    # If any packages come from 3rd-party flakes or couldn't be looked up online,
    # probe `nix profile upgrade --all --dry-run` so we only report real pending upgrades.
    nix_bin = st.get("nix_bin") or ""
    if (third_party_entries or (unresolved_any and not online_versions)) and nix_bin:
        ok_dry, change_lines = _probe_nix_profile_dry_run(nix_bin)
        if ok_dry and change_lines:
            # Parse explicit `upgrading 'pkg' from ... to ...` lines when Nix prints them
            matched_specific = False
            for ln in change_lines:
                m = re.search(r"upgrading\s+'([^']+)'", ln, re.I)
                if m:
                    pk = m.group(1)
                    if not any(u.install_ref == pk for u in updates):
                        updates.append(
                            UpdateItem(
                                id=f"nix:{pk}",
                                name=pk,
                                source_type="nix",
                                source_label=lbl,
                                current_version="installed",
                                new_version="latest flake",
                                install_ref=pk,
                            )
                        )
                        matched_specific = True
            if not matched_specific and not updates:
                updates.append(
                    UpdateItem(
                        id="nix:profile-all",
                        name=f"Nixpkgs Profile ({len(entries)} package(s))",
                        source_type="nix",
                        source_label=lbl,
                        current_version="installed",
                        new_version="latest nixpkgs",
                        install_ref="--all",
                    )
                )

    return updates


def get_nix_install_options(distro_family: str | None = None) -> list[dict[str, Any]]:
    """Return all supported Nix installation options tailored to the host distro."""
    fam = (distro_family or detect_distro_family()).lower()
    native_meta = {
        "arch": ("pacman -S nix (+ nix-daemon & nix-users group)", "Arch / CachyOS Official Repo"),
        "debian": ("apt install nix-setup-systemd (+ flakes)", "Debian / Ubuntu APT"),
        "fedora": ("dnf install nix (+ nix-daemon & flakes)", "Fedora DNF Repo"),
        "gentoo": ("emerge sys-apps/nix (+ nix-daemon & flakes)", "Gentoo Portage"),
        "opensuse": ("zypper install nix (from devel:tools / OSS)", "openSUSE / ImagineOS Zypper"),
    }
    opts: list[dict[str, Any]] = [
        {
            "id": "determinate",
            "title": "Determinate Nix Installer (Recommended — SELinux, Flakes & Easy Uninstall)",
            "subtitle": "Official cross-distro installer with native SELinux & systemd support, flakes enabled out of the box, and 1-command `/nix/nix-installer uninstall`.",
            "requires_root": True,
            "recommended": True,
        }
    ]
    if fam in native_meta:
        cmd_hint, pm_lbl = native_meta[fam]
        opts.append(
            {
                "id": "native_pkg",
                "title": f"Native Package Manager — {pm_lbl}",
                "subtitle": f"Installs Nix directly via your distro's package manager ({cmd_hint}) and configures nix-daemon + flakes.",
                "requires_root": True,
                "recommended": False,
            }
        )
    opts.extend(
        [
            {
                "id": "official_daemon",
                "title": "Official NixOS Multi-User Daemon Installer (--daemon)",
                "subtitle": "Standard upstream nixos.org/nix/install multi-user systemd daemon installer.",
                "requires_root": True,
                "recommended": False,
            },
            {
                "id": "official_single",
                "title": "Official NixOS Single-User Installer (--no-daemon)",
                "subtitle": "Installs Nix for your user account without a background root daemon (creates /nix owned by you).",
                "requires_root": False,
                "recommended": False,
            },
        ]
    )
    return opts


CURATED_NIX_STOREFRONT: dict[str, list[tuple[str, str, str, str, str, str]]] = {
    # section: [(attr, display_name, summary, flathub_id_for_icon, category, origin_homepage)]
    "discover": [
        ("blender", "Blender", "Free and open-source 3D creation, modeling & VFX suite", "org.blender.Blender", "Graphics", "https://www.blender.org"),
        ("obs-studio", "OBS Studio", "Live streaming and screen recording studio", "com.obsproject.Studio", "AudioVideo", "https://obsproject.com"),
        ("vscodium", "VSCodium", "Telemetry-free open-source build of Visual Studio Code", "com.vscodium.codium", "Development", "https://vscodium.com"),
        ("gimp", "GIMP", "GNU Image Manipulation Program for photo retouching", "org.gimp.GIMP", "Graphics", "https://www.gimp.org"),
        ("krita", "Krita", "Professional digital painting & illustration studio", "org.kde.krita", "Graphics", "https://krita.org"),
        ("vlc", "VLC Media Player", "Universal open-source multimedia player", "org.videolan.VLC", "AudioVideo", "https://www.videolan.org/vlc/"),
        ("neovim", "Neovim", "Hyperextensible modern Vim-based text editor", "io.neovim.nvim", "Development", "https://neovim.io"),
        ("godot_4", "Godot Engine", "Feature-packed open-source 2D and 3D game engine", "org.godotengine.Godot", "Development", "https://godotengine.org"),
    ],
    "create": [
        ("blender", "Blender", "Free and open-source 3D creation suite", "org.blender.Blender", "Graphics", "https://www.blender.org"),
        ("krita", "Krita", "Digital painting and illustration studio", "org.kde.krita", "Graphics", "https://krita.org"),
        ("inkscape", "Inkscape", "Vector graphics editor (SVG)", "org.inkscape.Inkscape", "Graphics", "https://inkscape.org"),
        ("kdenlive", "Kdenlive", "Non-linear video editor by KDE", "org.kde.kdenlive", "AudioVideo", "https://kdenlive.org"),
        ("audacity", "Audacity", "Multi-track audio editor and recorder", "org.audacityteam.Audacity", "AudioVideo", "https://www.audacityteam.org"),
        ("darktable", "darktable", "Photography workflow & RAW developer", "org.darktable.Darktable", "Graphics", "https://www.darktable.org"),
    ],
    "play": [
        ("lutris", "Lutris", "Open gaming platform for Linux", "net.lutris.Lutris", "Game", "https://lutris.net"),
        ("heroic", "Heroic Games Launcher", "Epic Games, GOG & Amazon Games launcher", "com.heroicgameslauncher.hgl", "Game", "https://heroicgameslauncher.com"),
        ("prismlauncher", "Prism Launcher", "Custom Minecraft launcher with mod support", "org.prismlauncher.PrismLauncher", "Game", "https://prismlauncher.org"),
        ("retroarch", "RetroArch", "Multi-system retro game emulator frontend", "org.libretro.RetroArch", "Game", "https://www.retroarch.com"),
        ("mangohud", "MangoHud", "Vulkan/OpenGL performance monitoring overlay", "", "Game", "https://github.com/flightlessmango/MangoHud"),
        ("protonup-qt", "ProtonUp-Qt", "Manage Proton-GE & Wine-GE compatibility tools", "net.davidotek.pupgui2", "Game", "https://davidotek.github.io/protonup-qt/"),
    ],
    "work": [
        ("libreoffice-qt6", "LibreOffice", "Full open-source office suite (Writer, Calc, Impress)", "org.libreoffice.LibreOffice", "Office", "https://www.libreoffice.org"),
        ("obsidian", "Obsidian", "Private Markdown knowledge base & note-taking", "md.obsidian.Obsidian", "Office", "https://obsidian.md"),
        ("thunderbird", "Thunderbird", "Open-source email, calendar & contacts client", "org.mozilla.Thunderbird", "Network", "https://www.thunderbird.net"),
        ("bitwarden-desktop", "Bitwarden", "Open-source password manager", "com.bitwarden.desktop", "Utility", "https://bitwarden.com"),
        ("firefox", "Firefox", "Fast, private open-source web browser", "org.mozilla.firefox", "Network", "https://www.mozilla.org/firefox/"),
        ("signal-desktop", "Signal Desktop", "Private end-to-end encrypted messenger", "org.signal.Signal", "Network", "https://signal.org"),
    ],
    "develop": [
        ("vscodium", "VSCodium", "Open-source VS Code without telemetry", "com.vscodium.codium", "Development", "https://vscodium.com"),
        ("zed-editor", "Zed Editor", "High-performance multiplayer code editor in Rust", "dev.zed.Zed", "Development", "https://zed.dev"),
        ("neovim", "Neovim", "Hyperextensible modern Vim-based editor", "io.neovim.nvim", "Development", "https://neovim.io"),
        ("ghostty", "Ghostty", "GPU-accelerated cross-platform terminal emulator", "", "System", "https://ghostty.org"),
        ("lazygit", "Lazygit", "Simple terminal UI for Git workflows", "", "Development", "https://github.com/jesseduffield/lazygit"),
        ("devenv", "devenv", "Fast, declarative developer environments powered by Nix", "", "Development", "https://devenv.sh"),
    ],
}

_FLAKE_PKG_ORIGIN_HINTS: dict[str, tuple[str, str]] = {
    # pkg_lower: (homepage_url, flathub_id)
    "hyprland": ("https://hyprland.org", ""),
    "waybar": ("https://github.com/Alexays/Waybar", ""),
    "sway": ("https://swaywm.org", ""),
    "osu-lazer-bin": ("https://osu.ppy.sh", "sh.ppy.osu"),
    "wine-ge": ("https://github.com/GloriousEggroll/wine-ge-custom", ""),
    "proton-ge": ("https://github.com/GloriousEggroll/proton-ge-custom", ""),
    "firefox-addons": ("https://www.mozilla.org/firefox/", "org.mozilla.firefox"),
    "home-manager": ("https://github.com/nix-community/home-manager", ""),
    "nixvim": ("https://github.com/nix-community/nixvim", ""),
    "nix-alien": ("https://github.com/thiagokokada/nix-alien", ""),
    "mesa_git": ("https://www.mesa3d.org", ""),
    "gamescope_git": ("https://github.com/ValveSoftware/gamescope", ""),
    "scx": ("https://github.com/sched-ext/scx", ""),
}


def _curated_nix_meta(attr_or_name: str) -> dict[str, str] | None:
    key = (attr_or_name or "").strip().lower()
    if not key:
        return None
    for rows in CURATED_NIX_STOREFRONT.values():
        for attr, name, summary, fh_id, cat, hp in rows:
            if key in (attr.lower(), name.lower()):
                return {
                    "attr": attr,
                    "name": name,
                    "summary": summary,
                    "flathub_id": fh_id,
                    "category": cat,
                    "homepage": hp,
                }
    return None


def build_nix_storefront_shelf(
    section: str = "discover",
    flathub_icon_map: dict[str, str] | None = None,
) -> list[AppItem]:
    """Build curated Nixpkgs AppItem cards for the graphical Storefront (works even before Nix is installed)."""
    installed = _installed_nix_map()
    nixos = is_nixos_host()
    lbl = "NixOS · Nixpkgs" if nixos else "Nix · Nixpkgs"
    rows = CURATED_NIX_STOREFRONT.get(section, CURATED_NIX_STOREFRONT["discover"])
    fmap = flathub_icon_map or {}
    out: list[AppItem] = []
    for attr, name, summary, fh_id, cat, hp in rows:
        is_inst = attr.lower() in installed or name.lower() in installed
        ver = installed.get(attr.lower(), {}).get("version") or "nixpkgs"
        icon_url = (
            (fmap.get(fh_id.lower()) if fh_id else "")
            or fmap.get(name.lower())
            or fmap.get(attr.lower())
            or resolve_origin_icon_url(homepage_url=hp, flathub_id=fh_id)
        )
        out.append(
            AppItem(
                id=f"nix:{attr}",
                name=name,
                summary=summary,
                version=ver,
                source_type="nix",
                source_label=lbl,
                repo_or_remote="nixpkgs",
                install_ref=attr,
                installed=is_inst,
                homepage_url=hp,
                icon_url=icon_url,
                icon_name=name.lower().replace(" ", "-"),
                rating=4.7,
                downloads_label="Nixpkgs · Reproducible",
                verified=True,
                category=cat,
                arch=get_system_arch(),
                extra={"flathub_app_id": fh_id} if fh_id else {},
            )
        )
    return out


def _flake_url_to_homepage(flake_url: str) -> str:
    fu = (flake_url or "").strip()
    m = re.match(r"^github:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", fu, re.I)
    if m:
        return f"https://github.com/{m.group(1)}"
    m2 = re.match(r"^gitlab:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", fu, re.I)
    if m2:
        return f"https://gitlab.com/{m2.group(1)}"
    return fu if fu.startswith(("http://", "https://")) else ""


def search_third_party_nix_sources(query: str, enabled_sources: dict[str, str] | None = None) -> list[AppItem]:
    """Search curated/enabled 3rd-party Nix flakes (NUR, nix-gaming, chaotic, nixpkgs-wayland, etc.)."""
    from .repo_catalog import get_curated_repo_catalog, load_enabled_nix_sources

    qlow = query.strip().lower()
    if not qlow:
        return []
    enabled = enabled_sources if enabled_sources is not None else load_enabled_nix_sources()
    cat = get_curated_repo_catalog(allow_remote=False)["nix_sources"]
    by_id = {e.id: e for e in cat}
    items: list[AppItem] = []

    for alias, flake_url in enabled.items():
        if alias in ("nixpkgs-unstable", "nixos-stable"):
            continue
        entry = by_id.get(alias)
        samples = entry.sample_packages if entry else []
        flake_hp = _flake_url_to_homepage(flake_url)
        for pkg in samples:
            if qlow in pkg.lower() or qlow in alias.lower() or (entry and qlow in entry.summary.lower()):
                ref = f"{flake_url}#{pkg}"
                hint_hp, hint_fh = _FLAKE_PKG_ORIGIN_HINTS.get(pkg.lower(), ("", ""))
                hp = hint_hp or flake_hp
                icon_url = resolve_origin_icon_url(homepage_url=hp, repo_url=flake_url, flathub_id=hint_fh)
                extra = {"flathub_app_id": hint_fh} if hint_fh else {}
                items.append(
                    AppItem(
                        id=f"nix_flake:{alias}:{pkg}",
                        name=pkg,
                        summary=f"From 3rd-party Nix flake '{alias}' ({entry.name if entry else flake_url})",
                        version=alias,
                        source_type="nix_flake",
                        source_label=f"Nix Flake · {alias}",
                        repo_or_remote=flake_url,
                        install_ref=ref,
                        installed=False,
                        homepage_url=hp,
                        icon_url=icon_url,
                        icon_name=pkg.lower(),
                        downloads_label=f"Flake · {alias}",
                        verified=False,
                        repo_maintainer=alias,
                        arch=get_system_arch(),
                        extra=extra,
                    )
                )
    return items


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
    clean_attr = re.sub(r"[^A-Za-z0-9._+:\/#-]", "", attr.strip())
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
    flake_target = clean_attr if "#" in clean_attr else f"nixpkgs#{clean_attr}"
    if nix_bin:
        cmd = [
            nix_bin,
            "--extra-experimental-features",
            "nix-command flakes",
            "profile",
            "install",
            flake_target,
        ]
    else:
        cmd = [nix_env, "-iA", f"nixpkgs.{clean_attr.split('#')[-1]}"]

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
    target_ref: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    cfg: dict | None = None,
) -> tuple[bool, str]:
    """Upgrade Nix profile packages (all or single) with `--refresh`, legacy `nix-env` fallback, and before/after diff."""
    nix_bin = find_nix_binary("nix")
    nix_env = find_nix_binary("nix-env")
    nix_chan = find_nix_binary("nix-channel")
    if not nix_bin and not nix_env:
        return True, "Nix not installed (skipped)."

    before_entries = {e["profile_key"].lower(): e for e in _unique_installed_nix(_installed_nix_map())}
    if not before_entries:
        if log_cb:
            log_cb("[*] No Nix user profile packages installed yet (nothing to upgrade).")
        if pct_cb:
            pct_cb(100)
        return True, "No Nix profile packages installed."

    clean_target = (target_ref or "").strip()
    is_all = (not clean_target) or clean_target == "--all"
    has_legacy_only = all(e.get("source_kind") == "nix-env" for e in before_entries.values())

    def _run_stream(cmd: list[str]) -> tuple[int, list[str]]:
        if log_cb:
            log_cb(f"$ {' '.join(cmd)}")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=_nix_env_dict(),
        )
        if proc_cb:
            proc_cb(proc)
        lines: list[str] = []
        assert proc.stdout is not None
        for raw in proc.stdout:
            s = raw.rstrip()
            if s:
                lines.append(s)
                if log_cb:
                    log_cb(s)
        return proc.wait(), lines

    if pct_cb:
        pct_cb(15)

    rc = 0
    out_lines: list[str] = []
    if nix_bin and not has_legacy_only:
        profile_arg = "--all" if is_all else clean_target
        cmd = [
            nix_bin,
            "--extra-experimental-features",
            "nix-command flakes",
            "profile",
            "upgrade",
            "--refresh",
            profile_arg,
        ]
        rc, out_lines = _run_stream(cmd)

        joined = "\n".join(out_lines).lower()
        # Fallback cleanly if user has a legacy nix-env manifest incompatible with `nix profile`
        if rc != 0 and nix_env and ("incompatible with 'nix profile'" in joined or "manifest" in joined):
            if log_cb:
                log_cb("[*] Detected legacy nix-env profile — updating channels and upgrading via nix-env...")
            if nix_chan:
                _run_stream([nix_chan, "--update"])
            rc, out_lines = _run_stream([nix_env, "-u", "*" if is_all else clean_target])
        elif "was not installed from an unlocked flake" in joined or "does not have an originalurl" in joined:
            if log_cb:
                log_cb("[!] Note: One or more Nix packages were installed from a locked flake reference and must be reinstalled from an unlocked ref (e.g. nixpkgs#<pkg>) to auto-upgrade.")
    else:
        if nix_chan:
            _run_stream([nix_chan, "--update"])
        rc, out_lines = _run_stream([nix_env, "-u", "*" if is_all else clean_target])

    if pct_cb:
        pct_cb(85 if rc == 0 else 0)

    if rc == 0 and not is_nixos_host():
        try:
            from .shortcut_labels import label_installed_nix_apps, prune_orphaned_shortcut_overrides
            prune_orphaned_shortcut_overrides()
            label_installed_nix_apps(cfg=cfg, log_cb=log_cb)
        except Exception:
            pass

    if rc != 0:
        if pct_cb:
            pct_cb(0)
        return False, f"Nix upgrade exited with code {rc}."

    after_entries = {e["profile_key"].lower(): e for e in _unique_installed_nix(_installed_nix_map())}
    upgraded: list[str] = []
    for k, a_entry in after_entries.items():
        b_entry = before_entries.get(k)
        if not b_entry:
            continue
        if (
            a_entry.get("store_path") != b_entry.get("store_path")
            or a_entry.get("version") != b_entry.get("version")
        ):
            upgraded.append(f"{a_entry['name']} ({b_entry.get('version', '?')} -> {a_entry.get('version', '?')})")

    if pct_cb:
        pct_cb(100)

    if upgraded:
        summary = f"Updated {len(upgraded)} Nix package(s): {', '.join(upgraded[:4])}" + ("…" if len(upgraded) > 4 else ".")
    else:
        summary = f"All {len(after_entries)} Nix package(s) are already at the latest nixpkgs revision."
    if log_cb:
        log_cb(f"[+] {summary}")
    return True, summary
