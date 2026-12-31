"""Shared AppImage search, install, adopt, scan, icon extraction & update engine.

100% compatible with ~/.config/imagineos/appimages.json used by imos-appimage
and ImagineOS System Updater.
"""
from __future__ import annotations

import configparser
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .metadata import format_compact_number, rating_from_github_stars
from .models import (
    APPIMAGE_DIR,
    APPIMAGE_REGISTRY,
    CACHE_DIR,
    USER_DESKTOP_DIR,
    USER_ICON_DIR,
    AppItem,
    UpdateItem,
    append_log_file,
    get_system_arch,
    load_config,
)

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) ImagineOS-Chameleon/0.2"
APPIMAGEHUB_FEED_URL = "https://appimage.github.io/feed.json"
AM_DB_URL_X86 = "https://raw.githubusercontent.com/ivan-hc/AM/main/programs/x86_64-apps"
AM_DB_URL_ARM = "https://raw.githubusercontent.com/ivan-hc/AM/main/programs/aarch64-apps"
AM_SCRIPT_BASE = "https://raw.githubusercontent.com/ivan-hc/AM/main/programs"
GH_RELEASE_CACHE_FILE = CACHE_DIR / "gh_releases_cache.json"
GH_RELEASE_CACHE_TTL = 1200  # 20 minutes

# Common app name aliases for matching existing AppImages against AppImageHub & AM
CATALOG_ALIASES = {
    "balenaetcher": "etcher",
    "openshotvideoeditor": "openshot",
    "githubdesktop": "desktop",
    "popsicleusbflasher": "popsicle",
    "rcloneui": "rclone-ui",
    "streamingservicelauncher": "streamingservicelauncher",
}


def load_registry() -> dict:
    if APPIMAGE_REGISTRY.is_file():
        try:
            data = json.loads(APPIMAGE_REGISTRY.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("apps"), dict):
                return data
        except Exception:
            pass
    return {"apps": {}}


def save_registry(reg: dict) -> None:
    APPIMAGE_REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    APPIMAGE_REGISTRY.write_text(json.dumps(reg, indent=2) + "\n", encoding="utf-8")


def parse_github_repo(spec: str) -> tuple[str, str] | None:
    spec = spec.strip().rstrip("/")
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git|/releases.*|/tree.*|/blob.*)?$", spec, re.I)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", spec)
    if m:
        return m.group(1), m.group(2)
    return None


def _gh_auth_headers() -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json, application/json;q=0.9",
    }
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if not tok:
        try:
            tok = str(load_config().get("github_token") or "").strip()
        except Exception:
            tok = ""
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def _http_get_json(url: str, timeout: int = 18) -> dict | list:
    headers = _gh_auth_headers() if "api.github.com" in url else {
        "User-Agent": USER_AGENT,
        "Accept": "application/json;q=0.9",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_get_text(url: str, timeout: int = 18) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _load_gh_cache() -> dict:
    try:
        if GH_RELEASE_CACHE_FILE.is_file():
            data = json.loads(GH_RELEASE_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_gh_cache(cache: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        GH_RELEASE_CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
    except Exception:
        pass


def gh_latest_tag_web(owner: str, repo: str, timeout: int = 14) -> str:
    """Resolve latest GitHub release tag via Web CDN redirect & releases.atom (NO api.github.com 60/hr limit!)."""
    # 1) Direct redirect probe: https://github.com/owner/repo/releases/latest -> /releases/tag/<TAG>
    latest_url = f"https://github.com/{owner}/{repo}/releases/latest"
    for attempt in range(2):
        try:
            req = urllib.request.Request(latest_url, method="HEAD", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                final_url = resp.geturl()
            m = re.search(r"/releases/tag/([^/?#]+)", final_url)
            if m:
                return urllib.parse.unquote(m.group(1))
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                time.sleep(1.5)
                continue
            if exc.code in (405, 403):
                # Some proxies dislike HEAD; try lightweight GET
                try:
                    req_g = urllib.request.Request(latest_url, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req_g, timeout=timeout) as resp:
                        m = re.search(r"/releases/tag/([^/?#]+)", resp.geturl())
                        if m:
                            return urllib.parse.unquote(m.group(1))
                except Exception:
                    pass
            break
        except Exception:
            break

    # 2) Fallback for prerelease/continuous-only repos: GitHub Releases Atom feed (also Web CDN!)
    try:
        atom = _http_get_text(f"https://github.com/{owner}/{repo}/releases.atom", timeout=timeout)
        m = re.search(r'href="https?://github\.com/[^"]+/releases/tag/([^"]+)"', atom)
        if m:
            return urllib.parse.unquote(m.group(1))
    except Exception:
        pass
    return ""


def gh_release_assets_web(owner: str, repo: str, tag: str, timeout: int = 16) -> list[dict]:
    """Fetch release .AppImage assets via GitHub's expanded_assets HTML endpoint (NO api.github.com limit!)."""
    if not tag:
        return []
    tag_enc = urllib.parse.quote(tag, safe="")
    url = f"https://github.com/{owner}/{repo}/releases/expanded_assets/{tag_enc}"
    for attempt in range(2):
        try:
            html = _http_get_text(url, timeout=timeout)
            assets: list[dict] = []
            seen: set[str] = set()
            for href in re.findall(r'href="(/[^"]+/releases/download/[^"]+)"', html):
                full_url = f"https://github.com{href}"
                fname = urllib.parse.unquote(href.rsplit("/", 1)[-1])
                if not fname or full_url in seen:
                    continue
                seen.add(full_url)
                assets.append({"name": fname, "browser_download_url": full_url})
            return assets
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                time.sleep(1.5)
                continue
            break
        except Exception:
            break
    return []


def gh_latest_release(
    owner: str,
    repo: str,
    need_assets: bool = True,
    use_cache: bool = True,
) -> dict:
    """Rate-limit-free GitHub release lookup (Web CDN redirect + expanded_assets first, API fallback only)."""
    cache_key = f"{owner}/{repo}".lower()
    now = int(time.time())
    cache = _load_gh_cache() if use_cache else {}
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < GH_RELEASE_CACHE_TTL:
        if not need_assets or cached.get("assets"):
            return {"tag_name": cached.get("tag", ""), "assets": cached.get("assets") or []}

    # Primary: Web CDN (no 60 req/hr API rate limit!)
    tag = gh_latest_tag_web(owner, repo)
    if tag:
        assets = gh_release_assets_web(owner, repo, tag) if need_assets else (
            (cached.get("assets") or []) if isinstance(cached, dict) and cached.get("tag") == tag else []
        )
        cache[cache_key] = {"ts": now, "tag": tag, "assets": assets}
        _save_gh_cache(cache)
        if not need_assets or assets:
            return {"tag_name": tag, "assets": assets}

    # Secondary fallback: GitHub REST API (with optional GITHUB_TOKEN if configured)
    try:
        data = _http_get_json(f"https://api.github.com/repos/{owner}/{repo}/releases/latest", timeout=18)
        if isinstance(data, dict):
            t = str(data.get("tag_name") or data.get("name") or "")
            a = [
                {"name": str(x.get("name") or ""), "browser_download_url": str(x.get("browser_download_url") or "")}
                for x in (data.get("assets") or [])
                if isinstance(x, dict)
            ]
            cache[cache_key] = {"ts": now, "tag": t, "assets": a}
            _save_gh_cache(cache)
            return data
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            if tag:
                return {"tag_name": tag, "assets": []}
            raise
    rels = _http_get_json(f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=5", timeout=18)
    if isinstance(rels, list):
        for rel in rels:
            if isinstance(rel, dict) and pick_appimage_asset(rel.get("assets") or []):
                return rel
        if rels and isinstance(rels[0], dict):
            return rels[0]
    raise RuntimeError(f"No releases found for {owner}/{repo}")


def pick_appimage_asset(
    assets: list[dict],
    target_arch: str | None = None,
    asset_pattern: str = "",
) -> dict | None:
    arch = target_arch or get_system_arch()
    candidates = []
    pat_low = asset_pattern.strip().lower()
    for a in assets:
        name = str(a.get("name", ""))
        low = name.lower()
        if not low.endswith(".appimage"):
            continue
        if any(bad in low for bad in (".zsync", ".sha256", ".asc", ".sig", "debug")):
            continue
        if arch == "aarch64":
            if any(bad in low for bad in ("x86_64", "amd64", "x64", "i386", "i686", "32bit", "win", "macos")):
                continue
            score = 0
            if "aarch64" in low or "arm64" in low:
                score += 12
            if "linux" in low:
                score += 3
        else:
            if any(bad in low for bad in ("arm64", "aarch64", "armv7", "armhf", "i386", "i686", "32bit", "riscv", "ppc64")):
                continue
            score = 0
            if "x86_64" in low or "amd64" in low or "x64" in low:
                score += 12
            if "linux" in low:
                score += 3
        if pat_low and fnmatch.fnmatch(low, pat_low):
            score += 50
        candidates.append((score, a))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _cache_fresh(path: Path, ttl_hours: int) -> bool:
    if not path.is_file():
        return False
    age = time.time() - path.stat().st_mtime
    return age < max(1, ttl_hours) * 3600


def load_appimagehub_catalog(ttl_hours: int = 24, force_refresh: bool = False) -> list[dict]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / "appimagehub-feed.json"
    if not force_refresh and _cache_fresh(cache_file, ttl_hours):
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    try:
        raw = _http_get_json(APPIMAGEHUB_FEED_URL, timeout=22)
        items = raw.get("items", []) if isinstance(raw, dict) else []
        compact = []
        for it in items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            if not name:
                continue
            gh_repo = ""
            homepage = ""
            for lnk in it.get("links") or []:
                if not isinstance(lnk, dict):
                    continue
                ltype = str(lnk.get("type") or "").lower()
                lurl = str(lnk.get("url") or "").strip()
                if ltype == "github" and lurl:
                    parsed = parse_github_repo(lurl)
                    if parsed:
                        gh_repo = f"{parsed[0]}/{parsed[1]}"
                    else:
                        gh_repo = lurl.strip("/")
                elif ltype == "download" and "github.com/" in lurl and not gh_repo:
                    parsed = parse_github_repo(lurl)
                    if parsed:
                        gh_repo = f"{parsed[0]}/{parsed[1]}"
                elif ltype == "homepage" and lurl:
                    homepage = lurl
            if not gh_repo:
                continue
            icons = it.get("icons") or []
            icon_url = ""
            if isinstance(icons, list) and icons:
                ic = str(icons[0]).strip().lstrip("/")
                if ic:
                    icon_url = ic if ic.startswith("http") else f"https://appimage.github.io/database/{ic}"
            raw_shots = it.get("screenshots") or []
            shot_urls = []
            if isinstance(raw_shots, list):
                for sc in raw_shots[:5]:
                    s_u = str(sc or "").strip().lstrip("/")
                    if s_u:
                        shot_urls.append(s_u if s_u.startswith("http") else f"https://appimage.github.io/database/{s_u}")
            compact.append(
                {
                    "name": name,
                    "description": str(it.get("description") or "").strip(),
                    "repo": gh_repo,
                    "homepage": homepage or f"https://github.com/{gh_repo}",
                    "icon": icon_url,
                    "screenshots": shot_urls,
                    "categories": it.get("categories") or [],
                }
            )
        if compact:
            cache_file.write_text(json.dumps(compact), encoding="utf-8")
        return compact
    except Exception:
        if cache_file.is_file():
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return []


def load_am_catalog(ttl_hours: int = 24, force_refresh: bool = False) -> list[dict]:
    """Load lightweight app index from AM (portable-linux-apps database)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    arch = get_system_arch()
    cache_file = CACHE_DIR / f"am-catalog-{arch}.json"
    if not force_refresh and _cache_fresh(cache_file, ttl_hours):
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    url = AM_DB_URL_ARM if arch == "aarch64" else AM_DB_URL_X86
    try:
        raw = _http_get_text(url, timeout=22)
        entries = []
        for line in raw.splitlines():
            line = line.strip()
            if not line or not line.startswith("◆"):
                continue
            # Format: ◆ appname : description
            body = line.lstrip("◆").strip()
            if " : " in body:
                name, desc = body.split(" : ", 1)
            elif ":" in body:
                name, desc = body.split(":", 1)
            else:
                continue
            name = name.strip()
            desc = desc.strip()
            if name:
                entries.append({"name": name, "description": desc, "arch": arch})
        if entries:
            cache_file.write_text(json.dumps(entries), encoding="utf-8")
        return entries
    except Exception:
        if cache_file.is_file():
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return []


def resolve_am_script_to_source(app_name: str, arch: str | None = None) -> tuple[str, str] | None:
    """Inspect an AM install script to find its upstream GitHub owner/repo or direct AppImage URL."""
    arch_dir = "aarch64" if (arch or get_system_arch()) == "aarch64" else "x86_64"
    url = f"{AM_SCRIPT_BASE}/{arch_dir}/{urllib.parse.quote(app_name)}"
    try:
        script = _http_get_text(url, timeout=15)
    except Exception:
        return None
    m = re.search(r"api\.github\.com/repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", script)
    if m:
        return ("github", m.group(1))
    m = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases", script)
    if m:
        return ("github", m.group(1))
    m = re.search(r"(https?://[^\s\"']+\.AppImage)", script, re.I)
    if m:
        return ("url", m.group(1))
    return None


def search_appimages(
    query: str,
    include_hub: bool = True,
    include_am: bool = True,
    include_github: bool = True,
    ttl_hours: int = 24,
    limit: int = 30,
) -> list[AppItem]:
    q = query.strip()
    if not q:
        return []
    reg = load_registry().get("apps") or {}
    installed_repos = {
        str(v.get("repo") or "").lower(): slug
        for slug, v in reg.items()
        if v.get("repo")
    }
    installed_slugs = set(reg.keys())
    results: list[AppItem] = []
    seen_keys: set[str] = set()

    # 1. Direct GitHub owner/repo or direct .AppImage URL typed into search box!
    gh_direct = parse_github_repo(q)
    if gh_direct:
        owner, repo = gh_direct
        repo_key = f"{owner}/{repo}".lower()
        try:
            rel = gh_latest_release(owner, repo)
            tag = str(rel.get("tag_name") or rel.get("name") or "latest")
            asset = pick_appimage_asset(rel.get("assets") or [])
            summary = (
                f"Direct GitHub AppImage ({asset['name']})"
                if asset
                else f"GitHub repository ({tag}) — no matching {get_system_arch()} .AppImage asset found"
            )
            results.append(
                AppItem(
                    id=f"appimage:gh:{repo_key}",
                    name=repo,
                    summary=summary,
                    version=tag,
                    source_type="appimage",
                    source_label="GitHub Releases",
                    repo_or_remote=f"{owner}/{repo}",
                    install_ref=f"{owner}/{repo}",
                    installed=repo_key in installed_repos,
                    homepage_url=f"https://github.com/{owner}/{repo}",
                    arch=get_system_arch(),
                    extra={"appimage_slug": installed_repos.get(repo_key, "")},
                )
            )
            seen_keys.add(repo_key)
        except Exception:
            pass
    elif re.match(r"^https?://.*\.appimage(\?.*)?$", q, re.I):
        base = q.split("?")[0].rstrip("/").split("/")[-1]
        slug = re.sub(r"[^a-z0-9._-]+", "-", re.sub(r"\.appimage$", "", base, flags=re.I).lower()).strip("-") or "app"
        results.append(
            AppItem(
                id=f"appimage:url:{slug}",
                name=base,
                summary="Direct AppImage download URL (will be tracked for ETag/Last-Modified updates)",
                version="Direct URL",
                source_type="appimage",
                source_label="Direct AppImage URL",
                repo_or_remote="Direct HTTPS",
                install_ref=q,
                installed=slug in installed_slugs,
                homepage_url=q,
                arch=get_system_arch(),
                extra={"appimage_slug": slug if slug in installed_slugs else ""},
            )
        )
        return results

    qlow = q.lower()
    tokens = [t for t in re.split(r"\s+", qlow) if t]

    # 2. AppImageHub curated catalog (~1,400+ real desktop AppImages — local cached JSON)
    seen_names: set[str] = set()
    browse_all_appimages = qlow in ("appimage", "appimages", "portable")
    if include_hub:
        hub_items = load_appimagehub_catalog(ttl_hours=ttl_hours)
        scored = []
        for it in hub_items:
            name = it.get("name", "")
            desc = it.get("description", "")
            repo = it.get("repo", "")
            if browse_all_appimages:
                sc = (20 if it.get("icon") else 0) + (10 if desc else 0)
                scored.append((sc, it))
                continue
            hay = f"{name} {desc} {repo}".lower()
            if not all(t in hay for t in tokens):
                continue
            sc = 0
            nlow = name.lower()
            if nlow == qlow:
                sc += 120
            elif nlow.startswith(qlow):
                sc += 60
            elif qlow in nlow:
                sc += 30
            elif qlow in desc.lower():
                sc += 12
            if it.get("icon"):
                sc += 5
            scored.append((sc, it))
        scored.sort(key=lambda x: (-x[0], x[1]["name"].lower()))
        for _, it in scored[:18]:
            rkey = it["repo"].lower()
            nkey = _normalize_match_key(it["name"])
            if rkey in seen_keys or (nkey and nkey in seen_names):
                continue
            seen_keys.add(rkey)
            if nkey:
                seen_names.add(nkey)
            cats = it.get("categories") or []
            results.append(
                AppItem(
                    id=f"appimage:hub:{rkey}",
                    name=it["name"],
                    summary=it["description"] or f"Portable AppImage ({it['name']})",
                    version="Latest",
                    source_type="appimage",
                    source_label="AppImage · AppImageHub",
                    repo_or_remote="AppImageHub",
                    install_ref=it["repo"],
                    installed=rkey in installed_repos,
                    homepage_url=it.get("homepage") or f"https://github.com/{it['repo']}",
                    icon_url=str(it.get("icon") or ""),
                    icon_name=it["name"].lower().replace(" ", "-"),
                    developer=it["repo"].split("/")[0] if "/" in it["repo"] else "AppImageHub",
                    rating=4.5,
                    downloads_label="AppImageHub",
                    category=str(cats[0]) if isinstance(cats, list) and cats else "",
                    screenshots=list(it.get("screenshots") or [])[:5],
                    arch=get_system_arch(),
                    extra={
                        "appimage_slug": installed_repos.get(rkey, ""),
                        "repo": it["repo"],
                        "screenshots": list(it.get("screenshots") or [])[:5],
                    },
                )
            )

    # 3. AM / Portable-Linux-Apps database (~2,000+ curated desktop AppImages — ALWAYS searched!)
    if include_am:
        am_items = load_am_catalog(ttl_hours=ttl_hours)
        scored_am = []
        for it in am_items:
            name = it.get("name", "")
            desc = it.get("description", "")
            hay = f"{name} {desc}".lower()
            if not all(t in hay for t in tokens):
                continue
            nlow = name.lower()
            sc = 110 if nlow == qlow else (55 if nlow.startswith(qlow) else (25 if qlow in nlow else 10))
            scored_am.append((sc, it))
        scored_am.sort(key=lambda x: (-x[0], x[1]["name"].lower()))
        for _, it in scored_am[:18]:
            nm = it["name"]
            slug = re.sub(r"[^a-z0-9._-]+", "-", nm.lower()).strip("-")
            nkey = _normalize_match_key(nm)
            if nkey and nkey in seen_names:
                continue
            if nkey:
                seen_names.add(nkey)
            pretty_nm = nm.replace("-", " ").title() if nm.islower() and len(nm) > 3 else nm
            results.append(
                AppItem(
                    id=f"appimage:am:{slug}",
                    name=pretty_nm,
                    summary=it["description"] or f"Portable desktop AppImage ({pretty_nm})",
                    version="Latest",
                    source_type="appimage",
                    source_label="AppImage · Portable Apps",
                    repo_or_remote="Portable Apps",
                    install_ref=f"am:{nm}",
                    installed=slug in installed_slugs,
                    homepage_url="https://portable-linux-apps.github.io/",
                    icon_name=nm.lower(),
                    developer="Portable Linux Apps",
                    rating=4.4,
                    downloads_label="Portable Apps",
                    arch=get_system_arch(),
                    extra={"am_name": nm, "appimage_slug": slug if slug in installed_slugs else ""},
                )
            )

    # 4. Filtered Upstream Release fallback (ONLY if curated catalogs returned < 6 hits; never spam raw GitHub code repos!)
    if include_github and not gh_direct and len(results) < 6:
        try:
            q_enc = urllib.parse.quote(f"{q} appimage in:name,description,topics stars:>=50")
            data = _http_get_json(
                f"https://api.github.com/search/repositories?q={q_enc}&sort=stars&order=desc&per_page=8",
                timeout=10,
            )
            skip_words = ("template", "builder", "action", "runtime", "appimagetool", "awesome-", "docker", "nix")
            for repo_obj in (data.get("items") or []) if isinstance(data, dict) else []:
                full = str(repo_obj.get("full_name") or "")
                rname = str(repo_obj.get("name") or "")
                rkey = full.lower()
                nkey = _normalize_match_key(rname)
                if not full or rkey in seen_keys or (nkey and nkey in seen_names):
                    continue
                if any(w in rname.lower() for w in skip_words):
                    continue
                seen_keys.add(rkey)
                if nkey:
                    seen_names.add(nkey)
                stars = int(repo_obj.get("stargazers_count") or 0)
                desc = str(repo_obj.get("description") or "").strip()
                owner_obj = repo_obj.get("owner") or {}
                avatar = str(owner_obj.get("avatar_url") or "")
                results.append(
                    AppItem(
                        id=f"appimage:up:{rkey}",
                        name=rname.replace("-", " ").title() if rname.islower() else rname,
                        summary=desc or f"Portable AppImage application ({rname})",
                        version="Latest",
                        source_type="appimage",
                        source_label="AppImage · Upstream Release",
                        repo_or_remote="Upstream",
                        install_ref=full,
                        installed=rkey in installed_repos,
                        homepage_url=str(repo_obj.get("homepage") or repo_obj.get("html_url") or f"https://github.com/{full}"),
                        icon_url=avatar,
                        developer=str(owner_obj.get("login") or full.split("/")[0]),
                        rating=rating_from_github_stars(stars),
                        downloads=stars,
                        downloads_label=f"★ {format_compact_number(stars)}" if stars else "Upstream",
                        arch=get_system_arch(),
                        extra={"appimage_slug": installed_repos.get(rkey, ""), "repo": full},
                    )
                )
        except Exception:
            pass

    return results[:limit]


def _parse_elf_headers_readonly(app_path: Path) -> tuple[bool, int, int, dict[bytes, tuple[int, int]]]:
    """Strictly read-only ELF32/ELF64 section & extent parser (NEVER mutates the file).

    Returns (is_elf, elf_end_offset, file_size, sections_by_name) where
    sections_by_name maps section name bytes (e.g. b".upd_info") -> (sh_offset, sh_size).
    """
    sections: dict[bytes, tuple[int, int]] = {}
    try:
        with open(app_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            file_size = fh.tell()
            if file_size < 52:
                return False, 0, file_size, sections
            fh.seek(0)
            ehdr = fh.read(64)
            if len(ehdr) < 52 or ehdr[:4] != b"\x7fELF":
                return False, 0, file_size, sections

            ei_class = ehdr[4]
            ei_data = ehdr[5]
            if ei_class not in (1, 2) or ei_data not in (1, 2):
                return False, 0, file_size, sections
            endian = "<" if ei_data == 1 else ">"

            if ei_class == 2:
                if len(ehdr) < 64:
                    return False, 0, file_size, sections
                e_phoff = struct.unpack_from(f"{endian}Q", ehdr, 32)[0]
                e_shoff = struct.unpack_from(f"{endian}Q", ehdr, 40)[0]
                e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
                    f"{endian}HHHHH", ehdr, 54
                )
                min_shent = 64
                min_phent = 56
            else:
                e_phoff = struct.unpack_from(f"{endian}I", ehdr, 28)[0]
                e_shoff = struct.unpack_from(f"{endian}I", ehdr, 32)[0]
                e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
                    f"{endian}HHHHH", ehdr, 42
                )
                min_shent = 40
                min_phent = 32

            elf_end = 64 if ei_class == 2 else 52

            # Program header extents (handles stripped-section ELF runtimes too)
            if e_phoff > 0 and e_phnum > 0 and e_phentsize >= min_phent and e_phnum <= 256:
                ph_table_end = e_phoff + e_phnum * e_phentsize
                elf_end = max(elf_end, ph_table_end)
                if ph_table_end <= file_size:
                    fh.seek(e_phoff)
                    phtab = fh.read(e_phnum * e_phentsize)
                    for i in range(e_phnum):
                        off = i * e_phentsize
                        if ei_class == 2:
                            p_offset = struct.unpack_from(f"{endian}Q", phtab, off + 8)[0]
                            p_filesz = struct.unpack_from(f"{endian}Q", phtab, off + 32)[0]
                        else:
                            p_offset = struct.unpack_from(f"{endian}I", phtab, off + 4)[0]
                            p_filesz = struct.unpack_from(f"{endian}I", phtab, off + 16)[0]
                        if p_filesz > 0:
                            elf_end = max(elf_end, p_offset + p_filesz)

            # Section header table & .shstrtab
            if e_shoff > 0 and e_shentsize >= min_shent:
                if e_shoff + e_shentsize <= file_size and (e_shnum == 0 or e_shstrndx == 0xFFFF):
                    fh.seek(e_shoff)
                    sh0 = fh.read(e_shentsize)
                    if len(sh0) >= min_shent:
                        if ei_class == 2:
                            sh0_size = struct.unpack_from(f"{endian}Q", sh0, 32)[0]
                            sh0_link = struct.unpack_from(f"{endian}I", sh0, 40)[0]
                        else:
                            sh0_size = struct.unpack_from(f"{endian}I", sh0, 20)[0]
                            sh0_link = struct.unpack_from(f"{endian}I", sh0, 24)[0]
                        if e_shnum == 0:
                            e_shnum = sh0_size
                        if e_shstrndx == 0xFFFF:
                            e_shstrndx = sh0_link

                if e_shnum > 0 and e_shnum <= 4096:
                    sh_table_end = e_shoff + e_shnum * e_shentsize
                    elf_end = max(elf_end, sh_table_end)
                    if sh_table_end <= file_size:
                        fh.seek(e_shoff)
                        shtab = fh.read(e_shnum * e_shentsize)
                        parsed: list[tuple[int, int, int, int]] = []
                        for i in range(e_shnum):
                            off = i * e_shentsize
                            if ei_class == 2:
                                sh_name, sh_type = struct.unpack_from(f"{endian}II", shtab, off)
                                sh_offset, sh_size = struct.unpack_from(f"{endian}QQ", shtab, off + 24)
                            else:
                                sh_name, sh_type = struct.unpack_from(f"{endian}II", shtab, off)
                                sh_offset, sh_size = struct.unpack_from(f"{endian}II", shtab, off + 16)
                            parsed.append((sh_name, sh_type, sh_offset, sh_size))
                            # SHT_NOBITS (8) occupies no bytes on disk
                            if sh_type != 8 and sh_size > 0:
                                elf_end = max(elf_end, sh_offset + sh_size)

                        if e_shstrndx < len(parsed):
                            _, _, str_off, str_sz = parsed[e_shstrndx]
                            if str_off > 0 and 0 < str_sz <= 262144 and str_off + str_sz <= file_size:
                                fh.seek(str_off)
                                shstrtab = fh.read(str_sz)
                                for sh_name, _sh_type, sh_offset, sh_size in parsed:
                                    if sh_name < len(shstrtab):
                                        nul = shstrtab.find(b"\x00", sh_name)
                                        name = shstrtab[sh_name:nul] if nul != -1 else shstrtab[sh_name:]
                                        if name:
                                            sections[name] = (sh_offset, sh_size)

            return True, elf_end, file_size, sections
    except Exception:
        return False, 0, 0, sections


def _read_elf_section_readonly(app_path: Path, section_name: bytes = b".upd_info") -> bytes:
    """Read an ELF section purely in read-only mode ('rb'); never invokes objcopy or writes to disk."""
    is_elf, _elf_end, file_size, sections = _parse_elf_headers_readonly(app_path)
    if not is_elf:
        return b""
    sec = sections.get(section_name)
    if not sec:
        return b""
    sh_offset, sh_size = sec
    if sh_offset <= 0 or sh_size <= 0 or sh_offset + sh_size > file_size:
        return b""
    try:
        with open(app_path, "rb") as fh:
            fh.seek(sh_offset)
            return fh.read(min(sh_size, 65536))
    except Exception:
        return b""


def _validate_downloaded_appimage(tmp: Path, expected_total: int, actual_done: int) -> None:
    """Verify a freshly downloaded AppImage is complete and intact before replacing dest."""
    if actual_done <= 0:
        raise OSError("Downloaded AppImage is empty (0 bytes).")
    if expected_total > 0 and actual_done != expected_total:
        raise OSError(
            f"Incomplete/truncated AppImage download: received {actual_done} of {expected_total} bytes."
        )
    if actual_done < 65536:
        raise OSError(
            f"Downloaded file is too small to be a valid AppImage ({actual_done} bytes)."
        )
    is_elf, elf_end, file_size, _sections = _parse_elf_headers_readonly(tmp)
    if not is_elf:
        raise OSError(
            "Downloaded file is not a valid ELF AppImage (remote server may have returned an error page)."
        )
    if elf_end > file_size:
        raise OSError(
            f"Downloaded AppImage is truncated inside its ELF structure ({file_size} < {elf_end} bytes)."
        )
    if elf_end > 0 and file_size <= elf_end + 4096:
        raise OSError(
            f"Downloaded AppImage is missing its embedded filesystem payload "
            f"({file_size} bytes vs {elf_end}-byte ELF runtime stub)."
        )


def read_embedded_upd_info(app_path: Path) -> str:
    """Extract AppImage Type-2 embedded update information (.upd_info or gh-releases-zsync).

    Strictly read-only: parses the ELF .upd_info section in pure Python instead of
    invoking `objcopy --dump-section` (which rewrites and truncates AppImages in-place
    when called without an explicit output path).
    """
    raw_sec = _read_elf_section_readonly(app_path, b".upd_info")
    if raw_sec:
        raw = raw_sec.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        if raw:
            return raw
    try:
        with open(app_path, "rb") as fh:
            head = fh.read(2097152)
        m = re.search(
            rb"(gh-releases-zsync\|[^\x00\r\n]{3,240}|gitlab-releases-zsync\|[^\x00\r\n]{3,240}|zsync\|https?://[^\x00\r\n]{4,240})",
            head,
        )
        if m:
            return m.group(1).decode("utf-8", errors="ignore").strip()
    except Exception:
        pass
    return ""


def parse_upd_info_to_source(upd_info: str) -> tuple[str, str] | None:
    if not upd_info:
        return None
    parts = upd_info.split("|")
    if parts[0] == "gh-releases-zsync" and len(parts) >= 3 and parts[1] and parts[2]:
        return ("github", f"{parts[1]}/{parts[2]}")
    if parts[0] == "zsync" and len(parts) >= 2 and parts[1].startswith(("http://", "https://")):
        url = parts[1]
        if url.lower().endswith(".zsync"):
            url = url[:-6]
        return ("url", url)
    return None


def _clean_appimage_stem(filename: str) -> tuple[str, str]:
    """Parse an AppImage filename into (clean_app_name, detected_version).

    Examples:
        Obsidian-1.7.7.AppImage -> ("Obsidian", "1.7.7")
        Krita-5.2.6-x86_64.AppImage -> ("Krita", "5.2.6")
        Affinity-3.3.3-7-x86_64-2.AppImage -> ("Affinity", "3.3.3")
        drift-2-2.appimage -> ("drift", "")
    """
    stem = re.sub(r"\.appimage$", "", filename, flags=re.I).strip()
    # Strip browser duplicate download suffixes like " (1)" / " (2)" and hyphen copy counters (-2, -2-2, -3)
    stem = re.sub(r"\s*\(\d+\)\s*$", "", stem)
    stem = re.sub(r"(?:-\d{1,2})+$", "", stem)
    # Strip architecture, OS, and packaging noise tokens FIRST (before stripping small numbers)
    noise = (
        r"(?:x86[_-]?64|amd64|x64|aarch64|arm64|armv7l?|i386|i686|linux\d*|gnu|portable|"
        r"appimage|continuous|latest|stable|release|build|glibc[\d.]*|qt\d|gtk\d)"
    )
    stem = re.sub(rf"(?:^|[-_ .]){noise}(?=$|[-_ .])", " ", stem, flags=re.I)
    ver = ""
    vm = re.search(r"[-_ ]v?(\d+\.\d+(?:\.\d+)*(?:[-._]?(?:rc|beta|alpha|pre)\d*)?)", stem, re.I)
    if vm:
        ver = vm.group(1)
        stem = stem[: vm.start()] + " " + stem[vm.end() :]
    # Strip trailing build revision numbers (e.g. "-7") and short git commit hashes (e.g. -0269a33)
    stem = re.sub(r"(?:^|[-_ ])(?:\d{1,2}|[0-9a-f]{7,8})(?=$|[-_ ])", " ", stem, flags=re.I)
    cleaned = re.sub(r"[-_]+", " ", stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_.")
    return (cleaned or re.sub(r"\.appimage$", "", filename, flags=re.I), ver)


def _version_sort_key(ver: str) -> tuple:
    parts = re.findall(r"\d+", ver or "")
    return tuple(int(p) for p in parts[:4]) if parts else (0,)


def load_gearlever_sources() -> dict[str, dict]:
    """Read existing GearLever update_manager configurations (Flatpak or native) if present.

    Returns a dict keyed by both resolved file_path and normalized app key ->
        {"source_type": "github"|"url", "source_val": ..., "asset_pattern": ..., "name": ...}
    """
    home = Path.home()
    candidates = [
        home / ".var" / "app" / "it.mijorus.gearlever" / "config" / "gearlever.conf",
        home / ".config" / "gearlever" / "gearlever.conf",
    ]
    out: dict[str, dict] = {}
    for conf_path in candidates:
        if not conf_path.is_file():
            continue
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(conf_path, encoding="utf-8")
        except Exception:
            continue
        for sec in cp.sections():
            if not sec.startswith("app.") or sec.endswith(".update_manager"):
                continue
            upd_sec = f"{sec}.update_manager"
            if not cp.has_section(upd_sec):
                continue
            repo = cp.get(upd_sec, "repo", fallback="").strip()
            url = cp.get(upd_sec, "url", fallback="").strip()
            pattern = cp.get(upd_sec, "repo_filename", fallback="").strip()
            if not repo and not url:
                continue
            src_type = ""
            src_val = ""
            if repo:
                gh = parse_github_repo(repo)
                if gh:
                    src_type, src_val = "github", f"{gh[0]}/{gh[1]}"
            if not src_type and url:
                gh = parse_github_repo(url)
                if gh:
                    src_type, src_val = "github", f"{gh[0]}/{gh[1]}"
                elif url.startswith(("http://", "https://")):
                    src_type, src_val = "url", url
            if not src_type:
                continue

            fpath = cp.get(sec, "file_path", fallback="").strip()
            gname = cp.get(sec, "name", fallback="").strip()
            rec = {
                "source_type": src_type,
                "source_val": src_val,
                "asset_pattern": pattern,
                "name": gname,
            }
            if fpath:
                out[fpath] = rec
                cname, _ = _clean_appimage_stem(Path(fpath).name)
                ck = _normalize_match_key(cname)
                if len(ck) >= 3:
                    out.setdefault(f"key:{ck}", rec)
            if gname and not re.match(r"^[0-9a-z]{8,12}$", gname):
                nk = _normalize_match_key(gname)
                if len(nk) >= 3:
                    out.setdefault(f"key:{nk}", rec)
            if pattern:
                pname, _ = _clean_appimage_stem(pattern.replace("*", ""))
                pk = _normalize_match_key(pname)
                if len(pk) >= 3:
                    out.setdefault(f"key:{pk}", rec)
    return out


def _normalize_match_key(name: str) -> str:
    low = name.lower().strip()
    low = re.sub(r"[-_ ]?(appimage|linux|desktop|portable|client|bin|git)$", "", low)
    return re.sub(r"[^a-z0-9]+", "", low)


def _versions_equivalent(v1: str, v2: str) -> bool:
    if not v1 or not v2:
        return False
    def _norm(v: str) -> str:
        s = v.strip().lower()
        s = re.sub(r"^(?:v|ver|version|release|rel)[-_.]?", "", s)
        return s
    n1, n2 = _norm(v1), _norm(v2)
    return bool(n1 and n2 and (n1 == n2 or n2.endswith(n1) or n1.endswith(n2)))


def _parse_electron_app_update_yml(text: str) -> tuple[str, str] | None:
    """Parse Electron builder's resources/app-update.yml for GitHub owner/repo or generic URL."""
    provider = ""
    owner = ""
    repo = ""
    url = ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        k, v = s.split(":", 1)
        k = k.strip().lower()
        v = v.strip().strip("'\"")
        if k == "provider":
            provider = v.lower()
        elif k == "owner":
            owner = v
        elif k == "repo":
            repo = v
        elif k == "url":
            url = v
    if provider == "github" and owner and repo:
        return ("github", f"{owner}/{repo}")
    if owner and repo and not provider:
        return ("github", f"{owner}/{repo}")
    if url:
        gh = parse_github_repo(url)
        if gh:
            return ("github", f"{gh[0]}/{gh[1]}")
        if url.lower().endswith(".appimage"):
            return ("url", url)
    return None


def _scan_existing_desktop_hints(app_path: Path) -> dict[str, str]:
    """Check ~/.local/share/applications/*.desktop for existing metadata (GearLever, AppImageLauncher, etc.)."""
    hints: dict[str, str] = {}
    if not USER_DESKTOP_DIR.is_dir():
        return hints
    resolved = str(app_path.resolve())
    fname = app_path.name
    try:
        for df in USER_DESKTOP_DIR.glob("*.desktop"):
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            if resolved not in txt and fname not in txt:
                continue
            for line in txt.splitlines():
                if "=" not in line or line.startswith("#"):
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k == "Name" and v and "name" not in hints:
                    hints["name"] = v
                elif k == "X-AppImage-Version" and v:
                    hints["version"] = v
                elif k == "X-AppImage-UpdateInformation" and v:
                    hints["upd_info"] = v
                elif k == "X-AppImage-Source-Url" and v:
                    hints["source_url"] = v
    except Exception:
        pass
    return hints


def extract_appimage_metadata(app_path: Path) -> dict:
    """Inspect an AppImage's internal .desktop, AppStream XML, Electron app-update.yml & package.json."""
    clean_name, file_ver = _clean_appimage_stem(app_path.name)
    meta: dict = {
        "name": clean_name,
        "version": file_ver,
        "app_id": "",
        "upd_info": "",
        "electron_source": None,
        "github_candidates": [],
        "homepage": "",
    }

    # Check user desktop hints first (fast, no extraction needed)
    hints = _scan_existing_desktop_hints(app_path)
    hname = hints.get("name", "")
    if hname and not re.search(r"[-_](?:x86_64|amd64|x64|arm64|linux|\d+\.\d+)", hname, re.I):
        meta["name"] = hname
    if hints.get("version") and not meta["version"]:
        meta["version"] = hints["version"]
    if hints.get("upd_info"):
        meta["upd_info"] = hints["upd_info"]
    if hints.get("source_url"):
        gh = parse_github_repo(hints["source_url"])
        if gh:
            meta["github_candidates"].append(f"{gh[0]}/{gh[1]}")

    # Targeted lightweight extraction of metadata files inside the AppImage squashfs
    if app_path.is_file() and os.access(app_path, os.R_OK):
        try:
            with open(app_path, "rb") as fh:
                magic = fh.read(4)
            is_elf = magic == b"\x7fELF"
        except Exception:
            is_elf = False

        if is_elf and os.access(app_path, os.X_OK):
            globs = [
                "*.desktop",
                "resources/app-update.yml",
                "resources/app/package.json",
                "usr/share/metainfo/*.xml",
                "usr/share/appdata/*.xml",
            ]
            with tempfile.TemporaryDirectory(prefix="chameleon-meta-") as tmpd:
                env = {**os.environ, "APPIMAGE_EXTRACT_AND_RUN": "1"}
                for pattern in globs:
                    try:
                        subprocess.run(
                            [str(app_path), "--appimage-extract", pattern],
                            cwd=tmpd,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=6,
                            env=env,
                        )
                    except Exception:
                        break
                squash = Path(tmpd) / "squashfs-root"
                if squash.is_dir():
                    # 1) Electron app-update.yml
                    yml_p = squash / "resources" / "app-update.yml"
                    if yml_p.is_file():
                        try:
                            esrc = _parse_electron_app_update_yml(yml_p.read_text(encoding="utf-8", errors="ignore"))
                            if esrc:
                                meta["electron_source"] = esrc
                        except Exception:
                            pass

                    # 2) Embedded .desktop file (only read [Desktop Entry] section, ignore [Desktop Action ...])
                    for df in sorted(squash.glob("*.desktop"))[:2]:
                        try:
                            in_main = True
                            for line in df.read_text(encoding="utf-8", errors="ignore").splitlines():
                                s = line.strip()
                                if s.startswith("["):
                                    in_main = s.lower() == "[desktop entry]"
                                    continue
                                if not in_main or "=" not in s or s.startswith("#"):
                                    continue
                                k, v = s.split("=", 1)
                                k, v = k.strip(), v.strip()
                                if k == "Name" and v:
                                    meta["name"] = v
                                elif k == "X-AppImage-Version" and v:
                                    meta["version"] = v
                                elif k == "X-AppImage-UpdateInformation" and v and not meta["upd_info"]:
                                    meta["upd_info"] = v
                        except Exception:
                            pass

                    # 3) AppStream .metainfo.xml / .appdata.xml
                    for xml_dir in (squash / "usr/share/metainfo", squash / "usr/share/appdata"):
                        if not xml_dir.is_dir():
                            continue
                        for xf in sorted(xml_dir.glob("*.xml"))[:2]:
                            try:
                                raw_xml = xf.read_text(encoding="utf-8", errors="ignore")
                                id_m = re.search(r"<id>([^<]+)</id>", raw_xml)
                                if id_m and not meta["app_id"]:
                                    meta["app_id"] = id_m.group(1).strip()
                                for url_m in re.finditer(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", raw_xml):
                                    cand = url_m.group(1).rstrip("/")
                                    if cand.endswith(".git"):
                                        cand = cand[:-4]
                                    if cand not in meta["github_candidates"]:
                                        meta["github_candidates"].append(cand)
                                hp_m = re.search(r'<url[^>]*type=["\']homepage["\'][^>]*>([^<]+)</url>', raw_xml)
                                if hp_m and not meta["homepage"]:
                                    meta["homepage"] = hp_m.group(1).strip()
                                rel_m = re.search(r'<release[^>]*version=["\']([^"\']+)["\']', raw_xml)
                                if rel_m and not meta["version"]:
                                    meta["version"] = rel_m.group(1).strip()
                            except Exception:
                                pass

                    # 4) Electron package.json
                    pkg_p = squash / "resources" / "app" / "package.json"
                    if pkg_p.is_file():
                        try:
                            pj = json.loads(pkg_p.read_text(encoding="utf-8", errors="ignore"))
                            if isinstance(pj, dict):
                                if pj.get("version") and not meta["version"]:
                                    meta["version"] = str(pj["version"])
                                if pj.get("productName"):
                                    meta["name"] = str(pj["productName"])
                                rep = pj.get("repository")
                                rep_url = rep.get("url", "") if isinstance(rep, dict) else str(rep or "")
                                for cand_url in (rep_url, str(pj.get("homepage") or "")):
                                    gh = parse_github_repo(cand_url.replace("git+", ""))
                                    if gh:
                                        slug_gh = f"{gh[0]}/{gh[1]}"
                                        if slug_gh not in meta["github_candidates"]:
                                            meta["github_candidates"].append(slug_gh)
                        except Exception:
                            pass
    return meta


def _verify_github_appimage_repo(repo_spec: str) -> tuple[bool, str]:
    """Verify a GitHub owner/repo publishes a matching-arch .AppImage release; returns (ok, latest_tag)."""
    gh = parse_github_repo(repo_spec)
    if not gh:
        return False, ""
    try:
        rel = gh_latest_release(gh[0], gh[1])
        asset = pick_appimage_asset(rel.get("assets") or [])
        if asset:
            tag = str(rel.get("tag_name") or rel.get("name") or "latest")
            return True, tag
    except Exception:
        pass
    return False, ""


def discover_appimage_source(
    app_path: Path,
    display_name: str = "",
    allow_network: bool = True,
    allow_gh_search: bool = True,
    verify_online: bool = False,
    gearlever_map: dict[str, dict] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict:
    """Multi-tier automatic upstream repository & update-source discovery for any AppImage.

    Tiers:
      0. Existing GearLever update_manager config migration (if present on system)
      1. Embedded Type-2 .upd_info ELF section / binary zsync signature
      2. Internal Electron resources/app-update.yml, .desktop hints, AppStream XML & package.json
      3. AppImageHub curated catalog (~1,400+ apps, local cache)
      4. AM / Portable-Linux-Apps database (~2,000+ apps, local cache)
      5. Live GitHub Releases API search fallback (name-matched + asset-verified, rate-limit safe)
      6. Baseline version alignment so up-to-date AppImages aren't falsely flagged
    """
    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    meta = extract_appimage_metadata(app_path)
    best_name = display_name.strip() or meta["name"]
    detected_ver = meta["version"]
    result = {
        "name": best_name,
        "version": detected_ver,
        "source_type": "local",
        "source_val": "",
        "asset_pattern": "",
        "via": "",
        "latest_tag": "",
        "matched_latest": False,
        "homepage": meta.get("homepage") or "",
        "rate_limited": False,
    }

    def _finalize_github(repo_slug: str, via: str, verify: bool = False, asset_pattern: str = "") -> bool:
        latest_tag = ""
        if (verify or verify_online) and allow_network:
            ok, latest_tag = _verify_github_appimage_repo(repo_slug)
            if verify and not ok:
                return False
        result["source_type"] = "github"
        result["source_val"] = repo_slug
        result["asset_pattern"] = asset_pattern
        result["via"] = via
        result["latest_tag"] = latest_tag
        result["homepage"] = result["homepage"] or f"https://github.com/{repo_slug}"
        if latest_tag and _versions_equivalent(detected_ver, latest_tag):
            result["matched_latest"] = True
        log(f"[+] Auto-discovered {best_name} -> GitHub {repo_slug} (via {via})")
        return True

    # Build normalized lookup keys early (used by Tier 0, 3, 4, 5)
    clean_file_name, _ = _clean_appimage_stem(app_path.name)
    lookup_keys = {k for k in (_normalize_match_key(best_name), _normalize_match_key(clean_file_name)) if len(k) >= 3}
    for k in list(lookup_keys):
        alias = CATALOG_ALIASES.get(k)
        if alias:
            lookup_keys.add(_normalize_match_key(alias))
    if meta.get("app_id"):
        tail = meta["app_id"].rsplit(".", 1)[-1]
        tk = _normalize_match_key(tail)
        if len(tk) >= 3:
            lookup_keys.add(tk)

    # Tier 0: GearLever existing config migration (instant, zero network!)
    gl_map = gearlever_map if gearlever_map is not None else load_gearlever_sources()
    gl_hit = gl_map.get(str(app_path.resolve()))
    if not gl_hit:
        for lk in lookup_keys:
            if f"key:{lk}" in gl_map:
                gl_hit = gl_map[f"key:{lk}"]
                break
    if gl_hit:
        if gl_hit["source_type"] == "github":
            _finalize_github(gl_hit["source_val"], "gearlever", verify=False, asset_pattern=gl_hit.get("asset_pattern", ""))
            return result
        result["source_type"] = "url"
        result["source_val"] = gl_hit["source_val"]
        result["via"] = "gearlever"
        log(f"[+] Auto-discovered {best_name} -> {gl_hit['source_val']} (via GearLever config)")
        return result

    # Tier 1: Embedded .upd_info ELF section or desktop X-AppImage-UpdateInformation
    upd_raw = read_embedded_upd_info(app_path) or meta.get("upd_info", "")
    parsed = parse_upd_info_to_source(upd_raw)
    if parsed:
        if parsed[0] == "github":
            _finalize_github(parsed[1], "upd_info", verify=False)
            return result
        result["source_type"] = "url"
        result["source_val"] = parsed[1]
        result["via"] = "upd_info"
        log(f"[+] Auto-discovered {best_name} -> {parsed[1]} (via embedded .upd_info)")
        return result

    # Tier 2A: Electron resources/app-update.yml
    esrc = meta.get("electron_source")
    if esrc:
        if esrc[0] == "github":
            _finalize_github(esrc[1], "app-update.yml", verify=False)
            return result
        result["source_type"] = "url"
        result["source_val"] = esrc[1]
        result["via"] = "app-update.yml"
        log(f"[+] Auto-discovered {best_name} -> {esrc[1]} (via Electron app-update.yml)")
        return result

    # Tier 2B: Internal AppStream .metainfo.xml / package.json / desktop GitHub links
    for cand in meta.get("github_candidates") or []:
        if _finalize_github(cand, "metainfo", verify=verify_online):
            return result

    if not allow_network:
        return result

    # Tier 3: AppImageHub curated catalog (~1,400+ apps, cached locally — authoritative!)
    try:
        hub_items = load_appimagehub_catalog(ttl_hours=24)
        for it in hub_items:
            hk = _normalize_match_key(str(it.get("name") or ""))
            repo_tail = _normalize_match_key(str(it.get("repo") or "").split("/")[-1])
            if hk in lookup_keys or repo_tail in lookup_keys:
                if _finalize_github(str(it["repo"]), "appimagehub", verify=verify_online):
                    return result
    except Exception:
        pass

    # Tier 4: AM / Portable-Linux-Apps catalog (~2,000+ apps, cached locally)
    try:
        am_items = load_am_catalog(ttl_hours=24)
        for it in am_items:
            ak = _normalize_match_key(str(it.get("name") or ""))
            if ak in lookup_keys:
                resolved = resolve_am_script_to_source(str(it["name"]))
                if resolved:
                    if resolved[0] == "github" and _finalize_github(resolved[1], "am-catalog", verify=verify_online):
                        return result
                    if resolved[0] == "url":
                        result["source_type"] = "url"
                        result["source_val"] = resolved[1]
                        result["via"] = "am-catalog"
                        log(f"[+] Auto-discovered {best_name} -> {resolved[1]} (via AM catalog)")
                        return result
                break
    except Exception:
        pass

    # Tier 5: Live GitHub Search API fallback (strict name match + verified .AppImage asset, rate-limit safe)
    if allow_gh_search and lookup_keys:
        try:
            q_enc = urllib.parse.quote(f"{best_name} appimage in:name,description,topics")
            data = _http_get_json(
                f"https://api.github.com/search/repositories?q={q_enc}&sort=stars&order=desc&per_page=5",
                timeout=10,
            )
            for repo_obj in (data.get("items") or [])[:3] if isinstance(data, dict) else []:
                full = str(repo_obj.get("full_name") or "")
                rname = _normalize_match_key(str(repo_obj.get("name") or ""))
                owner = _normalize_match_key(str((repo_obj.get("owner") or {}).get("login") or ""))
                if not full:
                    continue
                if any(k == rname or k == owner or (len(k) >= 4 and rname.startswith(k)) for k in lookup_keys):
                    if _finalize_github(full, "github-search", verify=True):
                        return result
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                result["rate_limited"] = True
        except Exception:
            pass

    return result


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def extract_appimage_icon(app_path: Path, slug: str) -> str:
    """Best-effort icon extraction from a downloaded AppImage (.DirIcon or .png/.svg)."""
    USER_ICON_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="chameleon-icon-") as tmpd:
        try:
            subprocess.run(
                [str(app_path), "--appimage-extract", ".DirIcon"],
                cwd=tmpd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=12,
                env={**os.environ, "APPIMAGE_EXTRACT_AND_RUN": "1"},
            )
            squash = Path(tmpd) / "squashfs-root"
            cand = squash / ".DirIcon"
            if cand.exists():
                real = cand.resolve() if cand.is_symlink() else cand
                if real.is_file():
                    ext = ".svg" if real.read_bytes()[:64].lstrip().startswith(b"<") else ".png"
                    out_icon = USER_ICON_DIR / f"imos-appimage-{slug}{ext}"
                    shutil.copy2(real, out_icon)
                    return str(out_icon)
        except Exception:
            pass
    return "application-x-executable"


def write_desktop_entry(slug: str, display_name: str, app_path: Path, icon_name: str = "") -> Path:
    from .shortcut_labels import format_labeled_name, get_label_settings, strip_format_suffix

    USER_DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    icon = icon_name or extract_appimage_icon(app_path, slug)
    desk = USER_DESKTOP_DIR / f"imos-appimage-{slug}.desktop"
    enabled, fpak_s, aimg_s = get_label_settings()
    orig_clean = strip_format_suffix(display_name, kind="appimage")
    shown_name = format_labeled_name(orig_clean, "appimage", fpak_suffix=fpak_s, aimg_suffix=aimg_s) if enabled else orig_clean
    extra_tag = (
        f"X-Chameleon-Shortcut-Tagged={aimg_s}\n"
        f"X-Chameleon-Orig-Name={orig_clean}\n"
        if enabled
        else ""
    )
    desk.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={shown_name}\n"
        "Comment=AppImage managed by ImagineOS Chameleon Installer & imos\n"
        f'Exec="{app_path}" %U\n'
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Utility;Application;\n"
        "StartupNotify=true\n"
        f"{extra_tag}",
        encoding="utf-8",
    )
    if shutil.which("update-desktop-database"):
        subprocess.run(
            ["update-desktop-database", str(USER_DESKTOP_DIR)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return desk


def _download_with_progress(
    url: str,
    dest: Path,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> tuple[str, str, str]:
    """Download AppImage atomically with truncation & ELF/payload checks; return (sha256, etag, last_modified)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    etag = ""
    last_mod = ""
    total = 0
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            etag = str(resp.headers.get("ETag") or "").strip()
            last_mod = str(resp.headers.get("Last-Modified") or "").strip()
            last_pct = -1
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if total > 0:
                    pct = min(99, int(done * 100 / total))
                    if pct != last_pct:
                        last_pct = pct
                        if pct_cb:
                            pct_cb(pct)
                        if log_cb and pct % 10 == 0:
                            log_cb(f"  Downloading {dest.name}: {pct}% ({done // 1048576}/{total // 1048576} MiB)")
            out.flush()
            os.fsync(out.fileno())
        _validate_downloaded_appimage(tmp, total, done)
        os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    if pct_cb:
        pct_cb(100)
    return h.hexdigest(), etag, last_mod


def install_appimage(
    spec: str,
    display_name: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> tuple[bool, str]:
    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    # Resolve AM catalog reference -> upstream GitHub repo or direct URL
    if spec.startswith("am:"):
        am_name = spec[3:].strip()
        log(f"[*] Resolving upstream AppImage source from AM catalog for '{am_name}'...")
        resolved = resolve_am_script_to_source(am_name)
        if not resolved:
            return False, f"Could not resolve a direct GitHub/AppImage URL from AM script '{am_name}'."
        spec = resolved[1]
        display_name = display_name or am_name
        log(f"[+] Resolved '{am_name}' -> {resolved[0]}:{spec}")

    reg = load_registry()
    gh = parse_github_repo(spec)
    if gh:
        owner, repo = gh
        slug = re.sub(r"[^a-z0-9._-]+", "-", (display_name or repo).lower()).strip("-")
        log(f"[*] Querying GitHub latest release for {owner}/{repo}...")
        rel = gh_latest_release(owner, repo)
        tag = str(rel.get("tag_name") or rel.get("name") or "latest")
        asset = pick_appimage_asset(rel.get("assets") or [])
        if not asset:
            return False, f"No {get_system_arch()} .AppImage asset found in {owner}/{repo} release {tag}."
        dl_url = str(asset["browser_download_url"])
        dest = APPIMAGE_DIR / f"{slug}.AppImage"
        log(f"[*] Downloading {asset['name']} ({tag}) -> {dest}")
        sha, etag, last_mod = _download_with_progress(dl_url, dest, log_cb=log_cb, pct_cb=pct_cb)
        desk = write_desktop_entry(slug, display_name or repo, dest)
        reg["apps"][slug] = {
            "name": display_name or repo,
            "source_type": "github",
            "repo": f"{owner}/{repo}",
            "source_url": f"https://github.com/{owner}/{repo}",
            "download_url": dl_url,
            "asset_name": str(asset["name"]),
            "tag": tag,
            "etag": etag,
            "last_modified": last_mod,
            "sha256": sha,
            "path": str(dest),
            "desktop": str(desk),
        }
        save_registry(reg)
        msg = f"Installed {display_name or repo} ({tag}) -> {dest} (tracked for automatic updates!)"
        log(f"[+] {msg}")
        return True, msg

    if re.match(r"^https?://.*\.appimage(\?.*)?$", spec, re.I):
        base = spec.split("?")[0].rstrip("/").split("/")[-1]
        slug = re.sub(r"[^a-z0-9._-]+", "-", re.sub(r"\.appimage$", "", base, flags=re.I).lower()).strip("-") or "app"
        dest = APPIMAGE_DIR / f"{slug}.AppImage"
        log(f"[*] Downloading direct AppImage -> {dest}")
        sha, etag, last_mod = _download_with_progress(spec, dest, log_cb=log_cb, pct_cb=pct_cb)
        # Auto-inspect embedded .upd_info so even direct-URL downloads upgrade into GitHub tracking if present!
        upd = read_embedded_upd_info(dest)
        parsed = parse_upd_info_to_source(upd)
        desk = write_desktop_entry(slug, display_name or slug, dest)
        entry = {
            "name": display_name or slug,
            "source_type": "url",
            "source_url": spec,
            "download_url": spec,
            "asset_name": base,
            "tag": etag or last_mod or "direct",
            "etag": etag,
            "last_modified": last_mod,
            "sha256": sha,
            "path": str(dest),
            "desktop": str(desk),
        }
        if parsed and parsed[0] == "github":
            entry["source_type"] = "github"
            entry["repo"] = parsed[1]
            entry["source_url"] = f"https://github.com/{parsed[1]}"
            log(f"[+] Detected embedded GitHub update info -> {parsed[1]}")
        reg["apps"][slug] = entry
        save_registry(reg)
        msg = f"Installed {display_name or slug} -> {dest}"
        log(f"[+] {msg}")
        return True, msg

    return False, f"Unsupported AppImage source: {spec}"


def _head_metadata(url: str) -> tuple[str, str]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return str(resp.headers.get("ETag") or "").strip(), str(resp.headers.get("Last-Modified") or "").strip()


def deduplicate_registry(log_cb: Callable[[str], None] | None = None) -> int:
    """Collapse duplicate AppImage entries (e.g. -2, -2-2, older versions of the same app/repo) in appimages.json."""
    reg = load_registry()
    apps = reg.get("apps") or {}
    if len(apps) <= 1:
        return 0

    groups: dict[str, list[tuple[str, dict]]] = {}
    for slug, info in apps.items():
        if not isinstance(info, dict):
            continue
        repo = str(info.get("repo") or "").strip().lower()
        pat = str(info.get("asset_pattern") or "").strip().lower()
        raw_name = str(info.get("name") or slug)
        cname, cver = _clean_appimage_stem(raw_name)
        nkey = _normalize_match_key(cname) or slug.lower()
        # Group by repo+pattern if tracked on GitHub, otherwise by normalized app name
        gkey = f"repo:{repo}:{pat}" if repo else f"app:{nkey}"
        groups.setdefault(gkey, []).append((slug, info))

    cleaned: dict[str, dict] = {}
    removed = 0
    for entries in groups.values():
        def _rank(pair: tuple[str, dict]) -> tuple:
            sl, inf = pair
            p = Path(str(inf.get("path") or ""))
            exists = 1 if p.is_file() else 0
            stype = str(inf.get("source_type") or "local")
            has_src = 1 if stype in ("github", "url") else 0
            tag = str(inf.get("tag") or "")
            _, fver = _clean_appimage_stem(p.name if p.name else sl)
            eff_ver = tag if tag not in ("", "adopted", "local") else fver
            has_copy_suffix = 1 if re.search(r"-\d+(?:-\d+)*$", sl) else 0
            try:
                mtime = int(p.stat().st_mtime) if exists else 0
            except Exception:
                mtime = 0
            return (exists, has_src, _version_sort_key(eff_ver), -has_copy_suffix, mtime)

        entries.sort(key=_rank, reverse=True)
        best_slug, best_info = entries[0]
        removed += len(entries) - 1

        # Clean up raw-filename display names and 'adopted' tags if filename carries a version
        p = Path(str(best_info.get("path") or ""))
        cname, fver = _clean_appimage_stem(p.name if p.name else str(best_info.get("name") or best_slug))
        if re.search(r"[-_](?:x86_64|amd64|x64|arm64|linux|\d+\.\d+)", str(best_info.get("name") or ""), re.I):
            best_info["name"] = cname
        if best_info.get("tag") in ("", "adopted", "local") and fver:
            best_info["tag"] = fver

        clean_slug = re.sub(r"[^a-z0-9._-]+", "-", str(best_info.get("name") or best_slug).lower()).strip("-") or best_slug
        if clean_slug in cleaned:
            clean_slug = best_slug
        cleaned[clean_slug] = best_info

    if removed > 0 or set(cleaned.keys()) != set(apps.keys()):
        reg["apps"] = cleaned
        save_registry(reg)
        msg = f"[+] Cleaned AppImage registry: collapsed {removed} duplicate entries ({len(cleaned)} unique AppImages tracked)."
        append_log_file(msg)
        if log_cb:
            log_cb(msg)
    return removed


def check_appimage_updates(log_cb: Callable[[str], None] | None = None, auto_discover: bool = True) -> list[UpdateItem]:
    try:
        deduplicate_registry(log_cb=log_cb)
    except Exception:
        pass
    if auto_discover:
        try:
            discover_system_appimages(force_retry_local=False, log_cb=log_cb)
        except Exception:
            pass
    reg = load_registry()
    apps = reg.get("apps") or {}
    updates: list[UpdateItem] = []
    checked_repos: dict[str, dict] = {}
    for slug, info in sorted(apps.items()):
        name = str(info.get("name") or slug)
        stype = str(info.get("source_type") or "")
        if stype == "github" and info.get("repo"):
            repo_str = str(info["repo"]).strip()
            rkey = repo_str.lower()
            try:
                owner, repo = repo_str.split("/", 1)
                cur_tag = str(info.get("tag") or "")
                # If still 'adopted', try inferring version from filename so we don't falsely flag up-to-date apps
                if cur_tag in ("", "adopted", "local"):
                    _, fver = _clean_appimage_stem(Path(str(info.get("path") or "")).name)
                    if fver:
                        cur_tag = fver
                # Fast rate-limit-free tag-only check via GitHub Web CDN redirect!
                if rkey in checked_repos:
                    rel = checked_repos[rkey]
                else:
                    rel = gh_latest_release(owner, repo, need_assets=False, use_cache=True)
                    checked_repos[rkey] = rel
                new_tag = str(rel.get("tag_name") or rel.get("name") or "")
                if not new_tag or new_tag == cur_tag or _versions_equivalent(cur_tag, new_tag):
                    continue
                # Only fetch release assets HTML when a REAL update exists!
                if not rel.get("assets"):
                    rel = gh_latest_release(owner, repo, need_assets=True, use_cache=True)
                    checked_repos[rkey] = rel
                asset = pick_appimage_asset(
                    rel.get("assets") or [],
                    asset_pattern=str(info.get("asset_pattern") or ""),
                )
                if asset:
                    updates.append(
                        UpdateItem(
                            id=f"appimage:{slug}",
                            name=name,
                            source_type="appimage",
                            source_label=f"AppImage · {repo_str}",
                            current_version=cur_tag or "installed",
                            new_version=new_tag,
                            install_ref=slug,
                            extra={"repo": repo_str, "asset_url": asset["browser_download_url"], "asset_name": asset["name"]},
                        )
                    )
            except Exception as exc:
                err_line = f"[AppImage] Could not check {name} ({repo_str}): {exc}"
                append_log_file(err_line)
                if log_cb:
                    log_cb(err_line)
        elif stype == "url" and info.get("download_url"):
            try:
                etag, last_mod = _head_metadata(str(info["download_url"]))
                old_etag = str(info.get("etag") or "")
                old_lm = str(info.get("last_modified") or "")
                changed = (etag and old_etag and etag != old_etag) or (last_mod and old_lm and last_mod != old_lm)
                if changed:
                    updates.append(
                        UpdateItem(
                            id=f"appimage:{slug}",
                            name=name,
                            source_type="appimage",
                            source_label="AppImage · Direct URL",
                            current_version=old_lm or old_etag or "installed",
                            new_version=last_mod or etag or "Newer build",
                            install_ref=slug,
                            extra={"download_url": info["download_url"]},
                        )
                    )
            except Exception as exc:
                append_log_file(f"[AppImage] Direct URL check failed for {name}: {exc}")
    return updates


def update_appimage(
    slug: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> tuple[int, int]:
    """Update one tracked AppImage (by slug) or all tracked AppImages. Returns (updated, failed)."""
    def log(msg: str) -> None:
        append_log_file(msg)
        if log_cb:
            log_cb(msg)

    if not slug:
        try:
            deduplicate_registry(log_cb=log_cb)
        except Exception:
            pass

    reg = load_registry()
    apps = reg.get("apps") or {}
    targets = [slug.lower()] if slug else sorted(apps.keys())
    updated = 0
    failed = 0
    for key in targets:
        info = apps.get(key)
        if not info:
            continue
        name = str(info.get("name") or key)
        stype = str(info.get("source_type") or "")
        dest = Path(info.get("path") or (APPIMAGE_DIR / f"{key}.AppImage"))
        try:
            if stype == "github" and info.get("repo"):
                owner, repo = str(info["repo"]).split("/", 1)
                cur_tag = str(info.get("tag") or "")
                if cur_tag in ("", "adopted", "local"):
                    _, fver = _clean_appimage_stem(dest.name)
                    if fver:
                        cur_tag = fver
                rel = gh_latest_release(owner, repo, need_assets=False, use_cache=True)
                new_tag = str(rel.get("tag_name") or rel.get("name") or "")
                if new_tag and (new_tag == cur_tag or _versions_equivalent(cur_tag, new_tag)) and dest.is_file():
                    if info.get("tag") != new_tag:
                        info["tag"] = new_tag
                        save_registry(reg)
                    log(f"  [ok] {name} ({cur_tag}) is already up to date.")
                    continue
                if not rel.get("assets"):
                    rel = gh_latest_release(owner, repo, need_assets=True, use_cache=True)
                asset = pick_appimage_asset(
                    rel.get("assets") or [],
                    asset_pattern=str(info.get("asset_pattern") or ""),
                )
                if not asset:
                    log(f"  [skip] {name} {new_tag} has no matching {get_system_arch()} AppImage asset.")
                    continue
                log(f"  [update] {name}: {cur_tag} -> {new_tag} ({asset['name']})...")
                sha, etag, last_mod = _download_with_progress(
                    str(asset["browser_download_url"]), dest, log_cb=log_cb, pct_cb=pct_cb
                )
                info["tag"] = new_tag
                info["asset_name"] = str(asset["name"])
                info["download_url"] = str(asset["browser_download_url"])
                info["etag"] = etag
                info["last_modified"] = last_mod
                info["sha256"] = sha
                info["path"] = str(dest)
                updated += 1
                log(f"  [+] Updated {name} to {new_tag}!")
            elif stype == "url" and info.get("download_url"):
                url = str(info["download_url"])
                etag, last_mod = _head_metadata(url)
                if (etag and etag == info.get("etag")) or (last_mod and last_mod == info.get("last_modified")):
                    if dest.is_file():
                        log(f"  [ok] {name} is already up to date.")
                        continue
                log(f"  [update] Downloading refreshed AppImage for {name}...")
                sha, new_etag, new_lm = _download_with_progress(url, dest, log_cb=log_cb, pct_cb=pct_cb)
                info["etag"] = new_etag
                info["last_modified"] = new_lm
                info["tag"] = new_lm or new_etag or "direct"
                info["sha256"] = sha
                info["path"] = str(dest)
                updated += 1
                log(f"  [+] Updated {name}!")
        except Exception as exc:
            failed += 1
            log(f"  [!] Failed updating {name}: {exc}")
    if updated > 0:
        save_registry(reg)
    return updated, failed


def adopt_local_appimage(
    path_str: str,
    source_spec: str = "",
    log_cb: Callable[[str], None] | None = None,
    auto_discover: bool = True,
    keep_in_place: bool = False,
    allow_gh_search: bool = True,
    gearlever_map: dict[str, dict] | None = None,
) -> tuple[bool, str]:
    src_path = Path(os.path.expanduser(path_str)).resolve()
    if not src_path.is_file():
        return False, f"File not found: {src_path}"

    src_type = "local"
    src_val = ""
    asset_pattern = ""
    via = "manual" if source_spec.strip() else ""
    discovered_name = ""
    detected_tag = "adopted"
    homepage = ""

    if source_spec.strip():
        gh = parse_github_repo(source_spec)
        if gh:
            src_type, src_val = "github", f"{gh[0]}/{gh[1]}"
        elif source_spec.strip().startswith(("http://", "https://")):
            src_type, src_val = "url", source_spec.strip()
        else:
            return False, f"Invalid GitHub repo or URL: {source_spec}"
    else:
        disc = discover_appimage_source(
            src_path,
            allow_network=auto_discover,
            allow_gh_search=allow_gh_search,
            gearlever_map=gearlever_map,
            log_cb=log_cb,
        )
        discovered_name = str(disc.get("name") or "")
        src_type = str(disc.get("source_type") or "local")
        src_val = str(disc.get("source_val") or "")
        asset_pattern = str(disc.get("asset_pattern") or "")
        via = str(disc.get("via") or "")
        homepage = str(disc.get("homepage") or "")
        if disc.get("matched_latest") and disc.get("latest_tag"):
            detected_tag = str(disc["latest_tag"])
        elif disc.get("version"):
            detected_tag = str(disc["version"])

    clean_name, file_ver = _clean_appimage_stem(src_path.name)
    display_name = discovered_name or clean_name
    if detected_tag == "adopted" and file_ver:
        detected_tag = file_ver

    slug = re.sub(r"[^a-z0-9._-]+", "-", display_name.lower()).strip("-") or "app"
    dest = src_path
    APPIMAGE_DIR.mkdir(parents=True, exist_ok=True)
    if not keep_in_place and not str(src_path).startswith(str(APPIMAGE_DIR.resolve())):
        dest = APPIMAGE_DIR / f"{slug}.AppImage"
        shutil.copy2(src_path, dest)
    os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    sha = file_sha256(dest)
    desk = write_desktop_entry(slug, display_name, dest)
    reg = load_registry()
    entry = {
        "name": display_name,
        "source_type": src_type,
        "source_url": f"https://github.com/{src_val}" if src_type == "github" else (src_val or homepage),
        "download_url": "" if src_type != "url" else src_val,
        "asset_name": dest.name,
        "asset_pattern": asset_pattern,
        "tag": detected_tag,
        "sha256": sha,
        "path": str(dest),
        "desktop": str(desk),
        "discovered_via": via,
        "discovery_checked_at": int(time.time()),
    }
    if src_type == "github":
        entry["repo"] = src_val
    reg["apps"][slug] = entry
    save_registry(reg)
    if src_val:
        via_txt = f" via {via}" if via else ""
        note = f"({src_type}: {src_val}{via_txt})"
    else:
        note = "(local only — open App Details → 'Set Update Source (Advanced)' to attach manually)"
    return True, f"Adopted '{display_name}' {note} -> {dest}"


def set_appimage_source(slug: str, source_spec: str) -> tuple[bool, str]:
    reg = load_registry()
    apps = reg.get("apps") or {}
    key = slug.lower()
    if key not in apps:
        return False, f"AppImage '{slug}' not found in registry."
    gh = parse_github_repo(source_spec)
    if gh:
        apps[key]["source_type"] = "github"
        apps[key]["repo"] = f"{gh[0]}/{gh[1]}"
        apps[key]["source_url"] = f"https://github.com/{gh[0]}/{gh[1]}"
        apps[key]["tag"] = apps[key].get("tag") or "adopted"
        apps[key]["discovered_via"] = "manual"
    elif source_spec.strip().startswith(("http://", "https://")):
        apps[key]["source_type"] = "url"
        apps[key]["source_url"] = source_spec.strip()
        apps[key]["download_url"] = source_spec.strip()
        apps[key].pop("repo", None)
        apps[key]["discovered_via"] = "manual"
    else:
        return False, "Enter a GitHub repo (owner/repo or https://github.com/owner/repo) or direct https:// URL."
    save_registry(reg)
    return True, f"Updated source for '{slug}' -> {apps[key]['source_url']}"


def find_system_appimage_files(extra_dirs: list[Path] | None = None, deduplicate: bool = True) -> list[Path]:
    """Find existing .AppImage files across standard user folders & .desktop shortcuts.

    When deduplicate=True, collapses older versions & duplicate copy suffixes (-2, -2-2)
    so only the newest file per app is tracked.
    """
    home = Path.home()
    search_dirs: list[Path] = list(extra_dirs) if extra_dirs is not None else [
        APPIMAGE_DIR,
        home / "AppImages",
        home / ".local" / "bin",
        home / "bin",
        home / "Downloads",
    ]
    dir_priority = {str(d.resolve()): idx for idx, d in enumerate(search_dirs) if d.exists()}
    found: dict[str, Path] = {}
    for d in search_dirs:
        if not d.is_dir():
            continue
        try:
            for fp in sorted(d.iterdir()):
                if fp.is_file() and fp.name.lower().endswith(".appimage"):
                    found[str(fp.resolve())] = fp.resolve()
        except Exception:
            pass

    # Also catch AppImages managed by GearLever / AppImageLauncher / custom folders via .desktop Exec=
    if extra_dirs is None and USER_DESKTOP_DIR.is_dir():
        try:
            for df in USER_DESKTOP_DIR.glob("*.desktop"):
                txt = df.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r"Exec\s*=\s*(?:env\s+\S+\s+)*\"?([^\n\"]+\.appimage)\"?", txt, re.I):
                    cand = Path(os.path.expanduser(m.group(1).strip()))
                    if cand.is_file():
                        found[str(cand.resolve())] = cand.resolve()
        except Exception:
            pass

    paths = sorted(found.values(), key=lambda p: p.name.lower())
    if not deduplicate:
        return paths

    # Collapse duplicate/older copies of the same app -> keep highest version, then newest mtime, then primary dir
    best_by_key: dict[str, tuple[tuple, Path]] = {}
    for p in paths:
        cname, cver = _clean_appimage_stem(p.name)
        nkey = _normalize_match_key(cname) or p.name.lower()
        has_copy_suffix = 1 if re.search(r"-\d+(?:-\d+)*\.appimage$", p.name, re.I) else 0
        try:
            mtime = int(p.stat().st_mtime)
        except Exception:
            mtime = 0
        d_prio = dir_priority.get(str(p.parent.resolve()), 50)
        rank = (_version_sort_key(cver), -has_copy_suffix, -d_prio, mtime)
        prev = best_by_key.get(nkey)
        if prev is None or rank > prev[0]:
            best_by_key[nkey] = (rank, p)
    return sorted((v[1] for v in best_by_key.values()), key=lambda p: p.name.lower())


def resolve_untracked_appimages(
    force: bool = False,
    allow_network: bool = True,
    max_gh_searches: int = 8,
    gearlever_map: dict[str, dict] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[int, list[str]]:
    """Auto-discover upstream repos for existing 'local' AppImages already in appimages.json."""
    reg = load_registry()
    apps = reg.get("apps") or {}
    now = int(time.time())
    gl_map = gearlever_map if gearlever_map is not None else load_gearlever_sources()
    upgraded = 0
    gh_budget = max_gh_searches
    lines: list[str] = []
    dirty = False

    for slug, info in sorted(apps.items()):
        if str(info.get("source_type") or "local") != "local":
            continue
        last_chk = int(info.get("discovery_checked_at") or 0)
        if not force and last_chk and (now - last_chk) < 86400:
            continue
        app_path = Path(str(info.get("path") or ""))
        if not app_path.is_file():
            continue
        disc = discover_appimage_source(
            app_path,
            display_name=str(info.get("name") or slug),
            allow_network=allow_network,
            allow_gh_search=gh_budget > 0,
            gearlever_map=gl_map,
            log_cb=log_cb,
        )
        if disc.get("rate_limited"):
            gh_budget = 0
        elif disc.get("via") in ("github-search", ""):
            gh_budget = max(0, gh_budget - 1)
        info["discovery_checked_at"] = now
        dirty = True
        if disc.get("source_type") in ("github", "url") and disc.get("source_val"):
            stype = disc["source_type"]
            sval = disc["source_val"]
            info["source_type"] = stype
            info["discovered_via"] = disc.get("via") or ""
            if disc.get("asset_pattern"):
                info["asset_pattern"] = disc["asset_pattern"]
            if stype == "github":
                info["repo"] = sval
                info["source_url"] = f"https://github.com/{sval}"
            else:
                info["source_url"] = sval
                info["download_url"] = sval
            if disc.get("matched_latest") and disc.get("latest_tag"):
                info["tag"] = disc["latest_tag"]
            elif disc.get("version") and info.get("tag") in ("", "adopted", "local"):
                info["tag"] = disc["version"]
            upgraded += 1
            lines.append(f"[linked] {info.get('name', slug)} -> {stype}:{sval} (via {disc.get('via')})")
        else:
            lines.append(f"[unresolved] {info.get('name', slug)} (no upstream repo match yet)")

    if dirty:
        save_registry(reg)
    return upgraded, lines


def discover_system_appimages(
    scan_dirs: list[Path] | None = None,
    force_retry_local: bool = True,
    allow_network: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> dict:
    """System-wide auto-discovery: deduplicate registry, adopt existing AppImages in-place + auto-link repos."""
    try:
        deduplicate_registry(log_cb=log_cb)
    except Exception:
        pass
    reg = load_registry()
    apps = reg.get("apps") or {}
    tracked_paths = {
        str(Path(v.get("path", "")).resolve())
        for v in apps.values()
        if v.get("path")
    }
    tracked_keys = {_normalize_match_key(str(v.get("name") or k)) for k, v in apps.items()}
    gl_map = load_gearlever_sources()
    files = find_system_appimage_files(extra_dirs=scan_dirs, deduplicate=True)
    adopted = 0
    already_tracked = 0
    gh_budget = 8
    lines: list[str] = []

    for fp in files:
        rpath = str(fp.resolve())
        cname, _ = _clean_appimage_stem(fp.name)
        ckey = _normalize_match_key(cname)
        if rpath in tracked_paths or (ckey and ckey in tracked_keys):
            already_tracked += 1
            continue
        ok, msg = adopt_local_appimage(
            rpath,
            log_cb=log_cb,
            auto_discover=allow_network,
            keep_in_place=True,
            allow_gh_search=gh_budget > 0,
            gearlever_map=gl_map,
        )
        if ok:
            adopted += 1
            if ckey:
                tracked_keys.add(ckey)
            if "(local only" in msg or "via github-search" in msg:
                gh_budget = max(0, gh_budget - 1)
            lines.append(f"[adopted] {msg}")

    upgraded, upg_lines = resolve_untracked_appimages(
        force=force_retry_local,
        allow_network=allow_network,
        max_gh_searches=gh_budget,
        gearlever_map=gl_map,
        log_cb=log_cb,
    )
    lines.extend(upg_lines)

    # Count how many entries still have no upstream repo
    reg2 = load_registry().get("apps") or {}
    unresolved = sum(1 for v in reg2.values() if str(v.get("source_type") or "local") == "local")

    if not files and not upg_lines:
        lines.append("No untracked .AppImage files found in standard user folders.")

    return {
        "adopted": adopted,
        "upgraded": upgraded,
        "already_tracked": already_tracked,
        "unresolved": unresolved,
        "lines": lines,
    }


def scan_appimage_directory(scan_dir: Path | None = None, log_cb: Callable[[str], None] | None = None) -> tuple[int, list[str]]:
    extra = [scan_dir] if scan_dir is not None else None
    res = discover_system_appimages(scan_dirs=extra, force_retry_local=True, log_cb=log_cb)
    return res["adopted"] + res["upgraded"], res["lines"]


def format_bytes(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


def _move_file_to_trash(fp: Path) -> bool:
    """Safely move a file to the desktop Trash (gio trash -> XDG Trash fallback)."""
    if not fp.is_file():
        return False
    if shutil.which("gio"):
        try:
            r = subprocess.run(["gio", "trash", str(fp)], capture_output=True, timeout=15)
            if r.returncode == 0 and not fp.exists():
                return True
        except Exception:
            pass
    # Pure-Python FreeDesktop.org XDG Trash fallback
    try:
        trash_root = Path(os.path.expanduser("~/.local/share/Trash"))
        files_dir = trash_root / "files"
        info_dir = trash_root / "info"
        files_dir.mkdir(parents=True, exist_ok=True)
        info_dir.mkdir(parents=True, exist_ok=True)
        dest_name = fp.name
        counter = 1
        while (files_dir / dest_name).exists() or (info_dir / f"{dest_name}.trashinfo").exists():
            dest_name = f"{fp.stem}.{counter}{fp.suffix}"
            counter += 1
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        (info_dir / f"{dest_name}.trashinfo").write_text(
            f"[Trash Info]\nPath={urllib.parse.quote(str(fp.resolve()))}\nDeletionDate={ts}\n",
            encoding="utf-8",
        )
        shutil.move(str(fp), str(files_dir / dest_name))
        return True
    except Exception:
        return False


def find_duplicate_appimages(extra_dirs: list[Path] | None = None) -> list[dict]:
    """Identify apps with multiple/older .AppImage versions across user folders.

    Returns a list of groups, each containing the single newest 'keep' file and all
    older/duplicate files eligible for safe optional cleanup.
    """
    home = Path.home()
    search_dirs: list[Path] = list(extra_dirs) if extra_dirs is not None else [
        APPIMAGE_DIR,
        home / "AppImages",
        home / ".local" / "bin",
        home / "bin",
        home / "Downloads",
    ]
    dir_priority = {str(d.resolve()): idx for idx, d in enumerate(search_dirs) if d.exists()}
    all_files = find_system_appimage_files(extra_dirs=extra_dirs, deduplicate=False)

    grouped: dict[str, list[Path]] = {}
    for p in all_files:
        cname, _ = _clean_appimage_stem(p.name)
        nkey = _normalize_match_key(cname)
        if not nkey:
            continue
        grouped.setdefault(nkey, []).append(p)

    results: list[dict] = []
    for nkey, paths in sorted(grouped.items()):
        if len(paths) < 2:
            continue

        sizes: dict[Path, int] = {}
        for p in paths:
            try:
                sizes[p] = int(p.stat().st_size)
            except Exception:
                sizes[p] = 0
        max_sz = max(sizes.values()) if sizes else 0

        def _rank(p: Path) -> tuple:
            _, cver = _clean_appimage_stem(p.name)
            has_copy_suffix = 1 if re.search(r"(?:-\d+(?:-\d+)*|\s*\(\d+\))\.appimage$", p.name, re.I) else 0
            try:
                mtime = int(p.stat().st_mtime)
            except Exception:
                mtime = 0
            sz = sizes.get(p, 0)
            d_prio = dir_priority.get(str(p.parent.resolve()), 50)
            # Never keep a truncated/stub file (<25% of largest sibling) over a full working AppImage!
            is_complete = 1 if (sz > 524288 and (max_sz == 0 or sz >= max_sz * 0.25)) else 0
            return (is_complete, _version_sort_key(cver), -has_copy_suffix, -d_prio, mtime, sz)

        ranked = sorted(paths, key=_rank, reverse=True)
        keep_p = ranked[0]
        keep_name, keep_ver = _clean_appimage_stem(keep_p.name)
        try:
            keep_sz = int(keep_p.stat().st_size)
        except Exception:
            keep_sz = 0

        dups = []
        reclaim = 0
        for dp in ranked[1:]:
            _, dver = _clean_appimage_stem(dp.name)
            try:
                dsz = int(dp.stat().st_size)
            except Exception:
                dsz = 0
            reclaim += dsz
            if dver and keep_ver and dver != keep_ver:
                reason = f"Older version ({dver} < {keep_ver})"
            elif dp.parent.resolve() != keep_p.parent.resolve():
                reason = f"Duplicate copy in {dp.parent.name}/"
            else:
                reason = "Duplicate copy"
            dups.append(
                {
                    "path": str(dp),
                    "name": dp.name,
                    "version": dver or "unknown",
                    "size": dsz,
                    "reason": reason,
                }
            )

        results.append(
            {
                "app_name": keep_name,
                "key": nkey,
                "keep": {
                    "path": str(keep_p),
                    "name": keep_p.name,
                    "version": keep_ver or "latest",
                    "size": keep_sz,
                },
                "duplicates": dups,
                "reclaimable_bytes": reclaim,
            }
        )

    results.sort(key=lambda g: (-g["reclaimable_bytes"], g["app_name"].lower()))
    return results


def _repoint_desktop_shortcuts(old_path: str, new_path: str) -> None:
    if not USER_DESKTOP_DIR.is_dir() or old_path == new_path:
        return
    for df in USER_DESKTOP_DIR.glob("*.desktop"):
        try:
            txt = df.read_text(encoding="utf-8", errors="ignore")
            if old_path in txt:
                df.write_text(txt.replace(old_path, new_path), encoding="utf-8")
        except Exception:
            pass


def cleanup_duplicate_appimages(
    paths_to_remove: list[str],
    consolidate_kept: bool = False,
    permanent_delete: bool = False,
    extra_dirs: list[Path] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict:
    """Safely trash/delete selected duplicate AppImages & optionally consolidate kept copies into ~/Applications."""
    def log(msg: str) -> None:
        append_log_file(msg)
        if log_cb:
            log_cb(msg)

    groups = find_duplicate_appimages(extra_dirs=extra_dirs)
    keep_by_dup: dict[str, Path] = {}
    protected_keeps: set[str] = set()
    for g in groups:
        kp = Path(g["keep"]["path"]).resolve()
        protected_keeps.add(str(kp))
        for d in g["duplicates"]:
            keep_by_dup[str(Path(d["path"]).resolve())] = kp

    removed = 0
    bytes_freed = 0
    consolidated = 0
    errors: list[str] = []

    for raw_p in paths_to_remove:
        fp = Path(raw_p).resolve()
        if str(fp) in protected_keeps:
            errors.append(f"Skipped protected newest copy: {fp.name}")
            continue
        if not fp.is_file():
            continue
        try:
            sz = int(fp.stat().st_size)
        except Exception:
            sz = 0
        ok = False
        if permanent_delete:
            try:
                fp.unlink()
                ok = True
            except Exception as exc:
                errors.append(f"Could not delete {fp.name}: {exc}")
        else:
            ok = _move_file_to_trash(fp)
            if not ok:
                errors.append(f"Could not move {fp.name} to Trash.")
        if ok:
            removed += 1
            bytes_freed += sz
            keep_target = keep_by_dup.get(str(fp))
            if keep_target is not None:
                _repoint_desktop_shortcuts(str(fp), str(keep_target))
            verb = "Deleted" if permanent_delete else "Moved to Trash"
            log(f"[+] {verb}: {fp} ({format_bytes(sz)})")

    if consolidate_kept:
        APPIMAGE_DIR.mkdir(parents=True, exist_ok=True)
        reg = load_registry()
        apps = reg.get("apps") or {}
        for g in groups:
            kp = Path(g["keep"]["path"]).resolve()
            if not kp.is_file():
                continue
            if kp.parent.resolve() == APPIMAGE_DIR.resolve():
                continue
            dest = APPIMAGE_DIR / kp.name
            if dest.exists():
                continue
            try:
                shutil.move(str(kp), str(dest))
                os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                _repoint_desktop_shortcuts(str(kp), str(dest))
                for info in apps.values():
                    if str(Path(str(info.get("path") or "")).resolve()) == str(kp):
                        info["path"] = str(dest)
                consolidated += 1
                log(f"[+] Consolidated kept AppImage -> {dest}")
            except Exception as exc:
                errors.append(f"Could not consolidate {kp.name}: {exc}")
        if consolidated > 0:
            save_registry(reg)

    # Sync registry & desktop DB
    try:
        deduplicate_registry(log_cb=log_cb)
        reg = load_registry()
        apps = reg.get("apps") or {}
        stale = [k for k, v in apps.items() if v.get("path") and not Path(str(v["path"])).is_file()]
        for k in stale:
            apps.pop(k, None)
        if stale:
            save_registry(reg)
        if shutil.which("update-desktop-database"):
            subprocess.run(["update-desktop-database", str(USER_DESKTOP_DIR)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    return {
        "removed": removed,
        "bytes_freed": bytes_freed,
        "consolidated": consolidated,
        "errors": errors,
    }


def remove_appimage(slug: str) -> tuple[bool, str]:
    reg = load_registry()
    apps = reg.get("apps") or {}
    key = slug.lower()
    if key not in apps:
        return False, f"AppImage '{slug}' not found in registry."
    info = apps.pop(key)
    for pkey in ("path", "desktop"):
        p = Path(info.get(pkey, ""))
        if p.is_file():
            p.unlink(missing_ok=True)
    save_registry(reg)
    if shutil.which("update-desktop-database"):
        subprocess.run(
            ["update-desktop-database", str(USER_DESKTOP_DIR)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return True, f"Removed AppImage '{info.get('name', slug)}' and its menu shortcut."


def _resolve_local_appimage_icon(slug: str, app_path: Path, display_name: str, desktop_path: str = "", repo: str = "") -> tuple[str, str]:
    """Find a real icon for an installed AppImage: (local_icon_path_or_theme, remote_icon_url)."""
    local_icon = ""

    # 1) Check our managed .desktop file and any existing .desktop file (including GearLever's ~/.icons!)
    desktop_candidates: list[Path] = []
    if desktop_path:
        dp = Path(desktop_path)
        if dp.is_file():
            desktop_candidates.append(dp)
    if USER_DESKTOP_DIR.is_dir():
        fname = app_path.name
        nlow = display_name.lower()
        for df in USER_DESKTOP_DIR.glob("*.desktop"):
            if df in desktop_candidates:
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
                if (fname and fname in txt) or (f"Name={display_name}\n" in txt) or (len(nlow) >= 4 and f"/{nlow}" in txt.lower()):
                    desktop_candidates.append(df)
            except Exception:
                pass

    for df in desktop_candidates:
        try:
            for line in df.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("Icon="):
                    val = line.split("=", 1)[1].strip()
                    if not val or val == "application-x-executable":
                        continue
                    p = Path(val)
                    if p.is_file():
                        local_icon = str(p)
                        break
                    for ext in (".png", ".svg", ".ico", ".xpm"):
                        if Path(val + ext).is_file():
                            local_icon = val + ext
                            break
                    if local_icon:
                        break
                    if "/" not in val:
                        local_icon = val
                        break
        except Exception:
            pass
        if local_icon:
            break

    # 2) Check Chameleon/imos extracted icon cache
    if not local_icon:
        for ext in (".png", ".svg"):
            cand = USER_ICON_DIR / f"imos-appimage-{slug}{ext}"
            if cand.is_file():
                local_icon = str(cand)
                break

    # 3) Check cached AppImageHub catalog for a high-res icon URL fallback
    icon_url = ""
    try:
        hub_cache = CACHE_DIR / "appimagehub-feed.json"
        if hub_cache.is_file():
            hub = json.loads(hub_cache.read_text(encoding="utf-8"))
            rlow = repo.lower().strip()
            nkey = _normalize_match_key(display_name)
            for it in hub:
                if (rlow and str(it.get("repo") or "").lower() == rlow) or (
                    nkey and _normalize_match_key(str(it.get("name") or "")) == nkey
                ):
                    icon_url = str(it.get("icon") or "")
                    if icon_url:
                        break
    except Exception:
        pass

    return local_icon or slug, icon_url


def list_installed_appimages() -> list[AppItem]:
    reg = load_registry().get("apps") or {}
    items = []
    for slug, info in sorted(reg.items()):
        stype = str(info.get("source_type") or "local")
        via = str(info.get("discovered_via") or "")
        repo = str(info.get("repo") or "")
        origin = str(repo or info.get("source_url") or "Local file (auto-discovery pending)")
        via_badge = f" · auto ({via})" if via and via != "manual" else ""
        label = (
            f"AppImage · GitHub{via_badge}"
            if stype == "github"
            else (f"AppImage · Direct URL{via_badge}" if stype == "url" else "AppImage · Local")
        )
        display_name = str(info.get("name") or slug)
        app_path = Path(str(info.get("path") or ""))
        icon_name, icon_url = _resolve_local_appimage_icon(
            slug, app_path, display_name, desktop_path=str(info.get("desktop") or ""), repo=repo
        )
        items.append(
            AppItem(
                id=f"appimage:{slug}",
                name=display_name,
                summary=f"Source: {origin}  |  File: {info.get('path', '')}",
                version=str(info.get("tag") or "local"),
                source_type="appimage",
                source_label=label,
                repo_or_remote=origin,
                install_ref=slug,
                installed=True,
                homepage_url=str(info.get("source_url") or ""),
                icon_name=icon_name,
                icon_url=icon_url,
                arch=get_system_arch(),
                extra={
                    "appimage_slug": slug,
                    "local_path": str(info.get("path") or ""),
                    "source_type": stype,
                    "repo": repo,
                    "discovered_via": via,
                },
            )
        )
    return items
