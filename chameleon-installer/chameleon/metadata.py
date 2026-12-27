"""Online metadata, ratings, download stats, Flathub v2 discovery & icon/screenshot cache."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .models import CACHE_DIR, IMAGE_CACHE_DIR, AppItem

USER_AGENT = "ImagineOS-Chameleon/0.6"
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FLATHUB_API = "https://flathub.org/api/v2"
SNAPCRAFT_API = "https://api.snapcraft.io/v2/snaps/find"


def format_compact_number(n: int) -> str:
    if n <= 0:
        return ""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K" if n < 100_000 else f"{int(round(n / 1_000))}K"
    return str(n)


def rating_from_monthly_installs(installs_month: int, verified: bool = False) -> float:
    """Derive a clean 3.8..5.0 popularity rating from Flathub monthly install volume."""
    if installs_month <= 0:
        return 4.2 if verified else 0.0
    # log10(100)=2 -> 4.0, log10(10000)=4 -> 4.55, log10(200000)=5.3 -> 4.9
    score = 3.45 + 0.27 * math.log10(max(10, installs_month))
    if verified:
        score += 0.1
    return round(max(3.8, min(5.0, score)), 1)


def rating_from_github_stars(stars: int) -> float:
    if stars <= 0:
        return 0.0
    score = 3.6 + 0.29 * math.log10(max(10, stars))
    return round(max(3.8, min(5.0, score)), 1)


def rating_from_aur_votes(votes: int, popularity: float = 0.0) -> float:
    if votes <= 0 and popularity <= 0:
        return 0.0
    score = 3.7 + 0.32 * math.log10(max(5, votes + int(popularity * 10)))
    return round(max(3.8, min(4.9, score)), 1)


def star_string(rating: float) -> str:
    if rating <= 0:
        return ""
    full = int(round(rating))
    full = max(1, min(5, full))
    return ("★" * full) + ("☆" * (5 - full))


def _cache_fresh(path: Path, ttl_hours: int) -> bool:
    if not path.is_file():
        return False
    return (time.time() - path.stat().st_mtime) < max(1, ttl_hours) * 3600


def _get_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _post_json(url: str, payload: dict, timeout: int = 12) -> Any:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _flathub_hit_to_appitem(hit: dict, installed_map: dict[str, tuple[str, str]] | None = None) -> AppItem | None:
    app_id = str(hit.get("app_id") or hit.get("id") or "").strip()
    name = str(hit.get("name") or "").strip()
    if not app_id or not name:
        return None
    inst_month = int(hit.get("installs_last_month") or 0)
    verified = bool(hit.get("verification_verified"))
    dev = str(hit.get("developer_name") or "").strip()
    cats = hit.get("main_categories") or hit.get("categories") or []
    cat = str(cats[0]) if isinstance(cats, list) and cats else ""
    inst_info = (installed_map or {}).get(app_id)
    dl_label = f"{format_compact_number(inst_month)}/mo" if inst_month > 0 else "Flathub"
    upd_ts = int(hit.get("updated_at") or 0)
    upd_str = ""
    if upd_ts > 0:
        try:
            upd_str = time.strftime("%Y-%m-%d", time.gmtime(upd_ts))
        except Exception:
            upd_str = ""
    v_web = str(hit.get("verification_website") or "").strip()
    v_login = str(hit.get("verification_login_name") or "").strip()
    repo_maint = (v_login or v_web or dev) if verified else "Flathub Community (Unverified)"
    return AppItem(
        id=f"flatpak:{app_id}",
        name=name,
        summary=str(hit.get("summary") or "").strip() or f"Flatpak application ({app_id})",
        version=inst_info[0] if (inst_info and inst_info[0]) else "Latest",
        source_type="flatpak",
        source_label="Flatpak · Flathub",
        repo_or_remote="flathub",
        install_ref=app_id,
        installed=inst_info is not None,
        homepage_url=f"https://flathub.org/apps/{app_id}",
        icon_url=str(hit.get("icon") or "").strip(),
        icon_name=app_id,
        developer=dev,
        rating=rating_from_monthly_installs(inst_month, verified=verified),
        downloads=inst_month,
        downloads_label=dl_label,
        verified=verified,
        category=cat,
        license_name=str(hit.get("project_license") or ""),
        description=str(hit.get("description") or "").strip(),
        last_updated=upd_str,
        repo_maintainer=repo_maint,
        upstream_author=dev,
        owner_mismatch=(not verified and bool(dev)),
        extra={
            "remotes": "flathub",
            "scope": inst_info[1] if inst_info else "system",
            "last_updated_ts": upd_ts,
            "verification_website": v_web,
            "verification_login": v_login,
        },
    )


def fetch_flathub_collection(
    endpoint: str,
    per_page: int = 18,
    ttl_hours: int = 12,
    installed_map: dict[str, tuple[str, str]] | None = None,
) -> list[AppItem]:
    """Fetch a Flathub v2 collection (e.g. 'popular', 'trending', 'category/Game')."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe_key = re.sub(r"[^a-z0-9_-]+", "_", endpoint.lower())
    cache_file = CACHE_DIR / f"flathub_{safe_key}.json"
    hits: list[dict] = []
    if _cache_fresh(cache_file, ttl_hours):
        try:
            hits = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            hits = []
    if not hits:
        try:
            url = f"{FLATHUB_API}/collection/{endpoint}?page=1&per_page={per_page}"
            data = _get_json(url, timeout=14)
            hits = data.get("hits", []) if isinstance(data, dict) else []
            if hits:
                cache_file.write_text(json.dumps(hits), encoding="utf-8")
        except Exception:
            if cache_file.is_file():
                try:
                    hits = json.loads(cache_file.read_text(encoding="utf-8"))
                except Exception:
                    hits = []

    items = []
    for h in hits:
        if isinstance(h, dict):
            it = _flathub_hit_to_appitem(h, installed_map=installed_map)
            if it:
                items.append(it)
    return items


def search_flathub_metadata(query: str, limit: int = 20) -> dict[str, dict]:
    """Query Flathub v2 search API to obtain icons, monthly downloads, verified badges & ratings."""
    q = query.strip()
    if not q:
        return {}
    try:
        data = _post_json(f"{FLATHUB_API}/search", {"query": q, "hits_per_page": limit}, timeout=10)
        hits = data.get("hits", []) if isinstance(data, dict) else []
        by_key: dict[str, dict] = {}
        for h in hits:
            if not isinstance(h, dict):
                continue
            aid = str(h.get("app_id") or "").strip()
            nm = str(h.get("name") or "").strip().lower()
            if aid:
                by_key[aid.lower()] = h
            if nm and nm not in by_key:
                by_key[nm] = h
        return by_key
    except Exception:
        return {}


def fetch_flathub_app_detail(app_id: str) -> dict[str, Any]:
    """Fetch full Flathub appstream + total/monthly download stats + screenshots."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "_", app_id)
    cache_file = CACHE_DIR / f"detail_{safe_id}.json"
    if _cache_fresh(cache_file, 12):
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    out: dict[str, Any] = {}
    try:
        app_data = _get_json(f"{FLATHUB_API}/appstream/{urllib.parse.quote(app_id)}", timeout=12)
        if isinstance(app_data, dict):
            desc = str(app_data.get("description") or "").strip()
            # Strip HTML tags lightly into readable paragraphs
            desc = re.sub(r"</p>\s*<p>", "\n\n", desc, flags=re.I)
            desc = re.sub(r"<li[^>]*>", "• ", desc, flags=re.I)
            desc = re.sub(r"</li>", "\n", desc, flags=re.I)
            desc = re.sub(r"<[^>]+>", "", desc).strip()
            shots = []
            for sc in app_data.get("screenshots") or []:
                if not isinstance(sc, dict):
                    continue
                sizes = sc.get("sizes") or []
                picked = ""
                for sz in sizes:
                    if isinstance(sz, dict) and sz.get("src"):
                        picked = str(sz["src"])
                        w = int(sz.get("width") or 0)
                        if 600 <= w <= 1300:
                            break
                if picked:
                    shots.append(picked)
            out["description"] = desc
            out["screenshots"] = shots[:4]
            out["developer"] = str(app_data.get("developer_name") or "")
            out["license"] = str(app_data.get("project_license") or "")
            out["icon"] = str(app_data.get("icon") or "")
            urls_d = app_data.get("urls") or {}
            if isinstance(urls_d, dict) and urls_d.get("homepage"):
                out["upstream_homepage"] = str(urls_d["homepage"])
            rels = app_data.get("releases") or []
            if rels and isinstance(rels[0], dict):
                out["version"] = str(rels[0].get("version") or "")
                try:
                    ts_val = int(rels[0].get("timestamp") or 0)
                    if ts_val > 0:
                        out["last_updated_ts"] = ts_val
                except Exception:
                    pass
    except Exception:
        pass
    try:
        vstat = _get_json(f"{FLATHUB_API}/verification/{urllib.parse.quote(app_id)}/status", timeout=8)
        if isinstance(vstat, dict):
            out["verified"] = bool(vstat.get("verified"))
            out["verification_website"] = str(vstat.get("website") or "")
            out["verification_login"] = str(vstat.get("login_name") or "")
    except Exception:
        pass
    try:
        stats = _get_json(f"{FLATHUB_API}/stats/{urllib.parse.quote(app_id)}", timeout=10)
        if isinstance(stats, dict):
            out["installs_total"] = int(stats.get("installs_total") or 0)
            out["installs_last_month"] = int(stats.get("installs_last_month") or 0)
    except Exception:
        pass
    if out:
        try:
            cache_file.write_text(json.dumps(out), encoding="utf-8")
        except Exception:
            pass
    return out


_GENERIC_ICON_SKIP_HOSTS = {
    "nixos.org",
    "search.nixos.org",
    "wiki.nixos.org",
    "repology.org",
    "pypi.org",
    "crates.io",
    "npmjs.com",
    "www.npmjs.com",
    "sourceforge.net",
}


def is_generic_fallback_icon(url: str) -> bool:
    """Return True if `url` is a domain-favicon fallback that a dedicated app icon can upgrade."""
    u = (url or "").lower()
    return ("google.com/s2/favicons" in u) or ("icons.duckduckgo.com/ip3/" in u)


def _extract_github_owner(url: str) -> str:
    """Extract GitHub org/owner from `https://github.com/owner/repo` or `github:owner/repo`."""
    raw = (url or "").strip()
    if not raw:
        return ""
    m = re.match(r"^github:([A-Za-z0-9_.-]+)(?:/[A-Za-z0-9_.-]+)?", raw, re.I)
    if m:
        return m.group(1)
    m = re.match(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)(?:/|$)", raw, re.I)
    if m and m.group(1).lower() not in ("topics", "explore", "search", "features", "orgs", "marketplace"):
        return m.group(1)
    return ""


def resolve_origin_icon_url(
    homepage_url: str = "",
    repo_url: str = "",
    flathub_id: str = "",
) -> str:
    """Derive a real application/origin icon URL from Flathub ID, origin repo, or official website.

    Returns a fast `https://` URL immediately (no blocking HTTP call); `fetch_cached_image()`
    then upgrades domain favicons to the origin site's own high-res apple-touch-icon/PNG and
    auto-heals Flathub CDN icons via the Flathub v2 API in the background.
    """
    fh = (flathub_id or "").strip()
    if fh:
        return f"https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/{fh}.png"

    # Prefer official website origin icon over GitHub org avatar when homepage is a dedicated project domain
    hp = (homepage_url or "").strip()
    if hp.startswith(("http://", "https://")):
        try:
            parsed = urllib.parse.urlparse(hp)
            host = (parsed.hostname or "").lower()
            if host and host not in _GENERIC_ICON_SKIP_HOSTS:
                gh_owner = _extract_github_owner(hp)
                if gh_owner:
                    return f"https://github.com/{gh_owner}.png?size=128"
                if host in ("gitlab.com", "codeberg.org", "git.sr.ht"):
                    # Fall through to repo_url or host favicon
                    pass
                else:
                    return f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(host)}&sz=128"
        except Exception:
            pass

    for candidate in (repo_url, homepage_url):
        gh_owner = _extract_github_owner(candidate)
        if gh_owner:
            return f"https://github.com/{gh_owner}.png?size=128"

    if hp.startswith(("http://", "https://")):
        try:
            host = (urllib.parse.urlparse(hp).hostname or "").lower()
            if host and host not in _GENERIC_ICON_SKIP_HOSTS:
                return f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(host)}&sz=128"
        except Exception:
            pass
    return ""


def fetch_origin_site_icon_url(homepage_url: str, timeout: int = 4) -> str:
    """Discover the highest-resolution `<link rel="apple-touch-icon|icon">` directly from an origin site."""
    hp = (homepage_url or "").strip()
    if not hp.startswith(("http://", "https://")):
        return ""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(hp.lower().encode("utf-8")).hexdigest()[:16]
    cache_file = CACHE_DIR / f"origin_icon_{digest}.json"
    if _cache_fresh(cache_file, 168):  # 7 days
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return str(data.get("icon_url") or "")
        except Exception:
            pass

    best_url = ""
    best_score = -1
    try:
        req = urllib.request.Request(
            hp,
            headers={
                "User-Agent": BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl() or hp
            html = resp.read(48_000).decode("utf-8", errors="ignore")
        for tag in re.findall(r"<link\b[^>]*>", html, re.I):
            rel_m = re.search(r"""\brel\s*=\s*['"]([^'"]+)['"]""", tag, re.I)
            href_m = re.search(r"""\bhref\s*=\s*['"]([^'"]+)['"]""", tag, re.I)
            if not rel_m or not href_m:
                continue
            rel = rel_m.group(1).lower()
            if "icon" not in rel or "mask-icon" in rel:
                continue
            href = href_m.group(1).strip()
            if not href or href.startswith("data:"):
                continue
            abs_u = urllib.parse.urljoin(final_url, href)
            if not abs_u.startswith(("http://", "https://")):
                continue
            score = 10
            if "apple-touch-icon" in rel:
                score += 40
            low_u = abs_u.lower().split("?", 1)[0]
            if low_u.endswith(".png"):
                score += 30
            elif low_u.endswith(".svg"):
                score += 28
            elif low_u.endswith(".webp"):
                score += 24
            elif low_u.endswith(".ico"):
                score += 8
            sz_m = re.search(r"""\bsizes\s*=\s*['"](\d+)x\d+['"]""", tag, re.I)
            if sz_m:
                sz_v = int(sz_m.group(1))
                score += min(45, sz_v // 4)
            if score > best_score:
                best_score = score
                best_url = abs_u
    except Exception:
        pass

    try:
        cache_file.write_text(json.dumps({"icon_url": best_url}), encoding="utf-8")
    except Exception:
        pass
    return best_url


def _detect_image_ext(raw: bytes, url: str = "") -> str:
    """Validate raw image magic bytes and return the proper extension, or '' if not an image."""
    if not raw or len(raw) < 12:
        return ""
    head = raw[:32]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head.startswith(b"BM"):
        return ".bmp"
    if head[:4] == b"\x00\x00\x01\x00":
        return ".ico"
    # SVG check (must NOT be an HTML error page)
    lead = raw[:512].lstrip().lower()
    if b"<svg" in lead and b"<html" not in lead and b"<!doctype html" not in lead:
        return ".svg"
    return ""


def _download_image_bytes(url: str, timeout: int = 10, min_bytes: int = 64) -> tuple[bytes, str] | None:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": BROWSER_UA,
                "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif,image/svg+xml,image/x-icon,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(6 * 1024 * 1024)
        if len(raw) < min_bytes:
            return None
        ext = _detect_image_ext(raw, url)
        if not ext:
            return None
        return raw, ext
    except Exception:
        return None


def fetch_cached_image(url: str, timeout: int = 10, min_bytes: int = 64) -> Path | None:
    """Download an icon or screenshot URL once into ~/.cache/imagineos/chameleon/images/.

    Validates image magic bytes so HTML error pages / 403 stubs are never cached as images.
    Automatically upgrades domain-favicon URLs to the origin site's own high-res PNG/SVG icon
    when available, and self-heals Flathub AppStream CDN icons via the Flathub v2 API.
    """
    if not url or not url.startswith(("http://", "https://")):
        return None
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    for ext in (".png", ".jpg", ".webp", ".gif", ".svg", ".bmp", ".ico"):
        cand = IMAGE_CACHE_DIR / f"{digest}{ext}"
        if cand.is_file() and cand.stat().st_size >= min_bytes:
            return cand

    got: tuple[bytes, str] | None = None

    # 1. For domain-favicon fallback URLs, prefer the origin website's own high-res PNG/SVG icon first
    if "google.com/s2/favicons" in url:
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            host = (qs.get("domain") or [""])[0].strip()
            if host:
                origin_icon = fetch_origin_site_icon_url(f"https://{host}", timeout=min(timeout, 4))
                if origin_icon:
                    got = _download_image_bytes(origin_icon, timeout=min(timeout, 6), min_bytes=min_bytes)
                if got is None:
                    got = _download_image_bytes(url, timeout=min(timeout, 6), min_bytes=min_bytes)
                if got is None:
                    got = _download_image_bytes(
                        f"https://icons.duckduckgo.com/ip3/{urllib.parse.quote(host)}.ico",
                        timeout=min(timeout, 6),
                        min_bytes=min_bytes,
                    )
        except Exception:
            got = None
    else:
        got = _download_image_bytes(url, timeout=timeout, min_bytes=min_bytes)
        # 2. Self-heal Flathub CDN icon URLs via live Flathub v2 appstream metadata if a static path 404s
        if got is None and "dl.flathub.org/" in url:
            m = re.search(r"/icons/\d+x\d+/([A-Za-z0-9_.-]+)\.png$", url)
            if m:
                fh_id = m.group(1)
                det = fetch_flathub_app_detail(fh_id)
                alt_icon = str((det or {}).get("icon") or "").strip()
                if alt_icon and alt_icon != url:
                    got = _download_image_bytes(alt_icon, timeout=timeout, min_bytes=min_bytes)

    if got is None:
        return None
    raw, ext = got
    try:
        target = IMAGE_CACHE_DIR / f"{digest}{ext}"
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(raw)
        tmp.replace(target)
        return target
    except Exception:
        return None


# ==============================================================================
# Multi-Tier App Screenshot Sourcing Engine (Flathub -> AppImageHub -> GitHub
# README -> Snapcraft -> Official Homepage -> Web Image Search Fallback)
# ==============================================================================
_BAD_SHOT_HOST_SUBSTRS = (
    "shields.io",
    "badgen.net",
    "codecov.io",
    "travis-ci.",
    "circleci.com",
    "coveralls.io",
    "david-dm.org",
    "badge.fury.io",
    "repology.org",
    "buymeacoffee.com",
    "ko-fi.com",
    "patreon.com",
    "opencollective.com",
    "paypal.com",
    "paypalobjects.com",
    "liberapay.com",
    "githubsponsors",
    "avatars.githubusercontent.com",
    "star-history.com",
    "api.star-history.com",
    "contrib.rocks",
    "allcontributors.org",
    "sourcery.ai",
    "codacy.com",
    "deepsource.io",
    "sonarcloud.io",
    "ytimg.com",
    "youtu.be",
    "pinterest.",
    "pinimg.com",
    "shutterstock.com",
    "istockphoto.com",
    "gettyimages.",
    "alamy.com",
    "depositphotos.com",
    "123rf.com",
    "dreamstime.com",
    "vecteezy.com",
    "freepik.com",
    "stock.adobe.com",
    "facebook.com",
    "fbcdn.net",
    "tiktok.com",
    "gravatar.com",
)

_BAD_SHOT_PATH_RE = re.compile(
    r"(?:badge|shield|sponsor|donate|coffee|patreon|favicon|avatar|icon[-_.]?\d*"
    r"|logo[-_.]?(?:mark|small|tiny|mini|badge)|pixel|tracker|1x1|spacer|banner[-_]?ad"
    r"|github-buttons|stargazers|contributors|build[-_]?status|workflow)",
    re.I,
)

_GOOD_SHOT_HINT_RE = re.compile(
    r"(?:screenshot|screen[-_]?shot|preview|capture|demo|interface|mainwindow|window"
    r"|desktop|workspace|editor|player|dashboard|gallery|showcase|overview|splash"
    r"|/ss\d*\.(?:png|jpe?g|webp)|user-attachments/assets|user-images\.githubusercontent\.com)",
    re.I,
)

_GH_USER_AVATAR_RE = re.compile(r"^https?://github\.com/[^/]+\.(?:png|jpe?g)(?:\?.*)?$", re.I)


def _norm_app_token(text: str) -> str:
    s = re.sub(r"\([^)]*\)", "", str(text or "")).strip().lower()
    s = re.sub(r"[-_](?:bin|git|appimage|flatpak|beta|nightly|devel|linux|x86_64|amd64)$", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def _is_usable_screenshot_url(url: str, alt: str = "") -> bool:
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    low = u.lower()
    path_no_q = low.split("?", 1)[0]
    if path_no_q.endswith((".svg", ".ico", ".mp4", ".webm", ".mov", ".pdf", ".zip")):
        return False
    if any(bad in low for bad in _BAD_SHOT_HOST_SUBSTRS):
        return False
    if _GH_USER_AVATAR_RE.match(u):
        return False
    if _BAD_SHOT_PATH_RE.search(path_no_q) or _BAD_SHOT_PATH_RE.search(alt or ""):
        # Allow if the URL or alt explicitly says screenshot/preview
        if not _GOOD_SHOT_HINT_RE.search(path_no_q) and not _GOOD_SHOT_HINT_RE.search(alt or ""):
            return False
    # Reject explicit GitHub workflow badge endpoints
    if "/actions/workflows/" in low or "/badge.svg" in low:
        return False
    return True


def _score_screenshot_candidate(url: str, alt: str = "") -> int:
    score = 10
    low = url.lower()
    alt_low = (alt or "").lower()
    if _GOOD_SHOT_HINT_RE.search(low):
        score += 35
    if _GOOD_SHOT_HINT_RE.search(alt_low):
        score += 25
    if low.split("?", 1)[0].endswith((".png", ".webp", ".jpg", ".jpeg")):
        score += 10
    elif low.split("?", 1)[0].endswith(".gif"):
        score += 4
    if "logo" in low or "icon" in low:
        score -= 22
    if "thumb" in low and "original" not in low:
        score -= 5
    return score


def _extract_github_owner_repo(item: AppItem) -> str:
    for cand in (
        item.extra.get("repo"),
        item.homepage_url,
        item.extra.get("source_url"),
        item.extra.get("github_repo"),
        item.repo_or_remote,
    ):
        s = str(cand or "").strip()
        if not s:
            continue
        m = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", s)
        if m:
            repo = m.group(1).rstrip("/")
            if repo.endswith(".git"):
                repo = repo[:-4]
            return repo
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s) and not s.startswith(("http", "org.", "com.", "io.")):
            return s
    return ""


def _find_flathub_match_screenshots(item: AppItem) -> list[str]:
    """Cross-match a non-Flatpak app (native RPM/pacman/AUR/AppImage) on Flathub for official screenshots."""
    queries = []
    for q in (item.name, item.install_ref):
        q = str(q or "").strip()
        if q and q.lower() not in [x.lower() for x in queries]:
            queries.append(q)
    target_tokens = {_norm_app_token(item.name), _norm_app_token(item.install_ref)}
    target_tokens.discard("")
    if not target_tokens:
        return []

    for q in queries[:2]:
        try:
            data = _post_json(f"{FLATHUB_API}/search", {"query": q, "filters": []}, timeout=6)
            hits = data.get("hits") if isinstance(data, dict) else []
            for h in (hits or [])[:5]:
                if not isinstance(h, dict):
                    continue
                aid = str(h.get("app_id") or "").strip()
                hname = str(h.get("name") or "").strip()
                last_seg = aid.rsplit(".", 1)[-1] if "." in aid else aid
                htokens = {_norm_app_token(hname), _norm_app_token(last_seg)}
                htokens.discard("")
                if target_tokens & htokens and aid:
                    det = fetch_flathub_app_detail(aid)
                    if det and det.get("screenshots"):
                        return list(det["screenshots"])[:5]
        except Exception:
            continue
    return []


def _extract_appimagehub_screenshots(item: AppItem) -> list[str]:
    raw = item.extra.get("screenshots") or item.screenshots or []
    out: list[str] = []
    for sc in raw:
        u = str(sc or "").strip()
        if not u:
            continue
        if not u.startswith(("http://", "https://")):
            u = "https://appimage.github.io/database/" + u.lstrip("/")
        if _is_usable_screenshot_url(u) and u not in out:
            out.append(u)
    return out[:5]


def _extract_github_readme_screenshots(owner_repo: str) -> list[str]:
    """Extract real screenshot images from a GitHub repo's README.md (zero GitHub API quota)."""
    if not owner_repo:
        return []
    md = ""
    branch_used = "HEAD"
    for candidate_path in ("HEAD/README.md", "HEAD/readme.md", "main/README.md", "master/README.md"):
        url = f"https://raw.githubusercontent.com/{owner_repo}/{candidate_path}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
            with urllib.request.urlopen(req, timeout=6) as resp:
                md = resp.read(250_000).decode("utf-8", errors="ignore")
            if md:
                branch_used = candidate_path.split("/", 1)[0]
                break
        except Exception:
            continue
    if not md:
        return []

    raw_base = f"https://raw.githubusercontent.com/{owner_repo}/{branch_used}/"
    candidates: list[tuple[int, str]] = []
    seen: set[str] = set()

    def _add(raw_url: str, alt_text: str = ""):
        u = str(raw_url or "").strip().strip("<>").split()[0] if raw_url else ""
        if not u or u.startswith("data:") or u.startswith("#"):
            return
        if u.startswith("//"):
            u = "https:" + u
        elif not u.startswith(("http://", "https://")):
            u = raw_base + u.lstrip("./").lstrip("/")
        # Convert github.com/owner/repo/blob/branch/path -> raw.githubusercontent.com/...
        m_blob = re.match(r"^https?://github\.com/([^/]+/[^/]+)/blob/(.+)$", u)
        if m_blob:
            u = f"https://raw.githubusercontent.com/{m_blob.group(1)}/{m_blob.group(2)}"
        elif "github.com/" in u and "/raw/" in u:
            u = re.sub(r"^https?://github\.com/([^/]+/[^/]+)/raw/", r"https://raw.githubusercontent.com/\1/", u)
        if u in seen or not _is_usable_screenshot_url(u, alt_text):
            return
        seen.add(u)
        candidates.append((_score_screenshot_candidate(u, alt_text), u))

    # Markdown images: ![alt](url "title")
    for m in re.finditer(r"!\[([^\]]*)\]\(([^)\n]+)\)", md):
        _add(m.group(2), m.group(1))
    # HTML <img> tags
    for m in re.finditer(r"<img\b[^>]*>", md, re.I):
        tag = m.group(0)
        src_m = re.search(r"""src\s*=\s*['"]([^'"]+)['"]""", tag, re.I)
        alt_m = re.search(r"""alt\s*=\s*['"]([^'"]*)['"]""", tag, re.I)
        if src_m:
            _add(src_m.group(1), alt_m.group(1) if alt_m else "")

    # Sort by highest screenshot likelihood, preserving document order on ties
    candidates.sort(key=lambda x: -x[0])
    # Filter out low-scoring logo-only hits unless nothing better exists
    good = [u for sc, u in candidates if sc >= 10]
    return good[:5]


def _fetch_snapcraft_screenshots(item: AppItem) -> list[str]:
    """Query Snapcraft public v2 API for official screenshots when name/slug matches strictly."""
    target_tokens = {_norm_app_token(item.name), _norm_app_token(item.install_ref)}
    target_tokens.discard("")
    if not target_tokens:
        return []
    q = str(item.name or item.install_ref).strip()
    if not q:
        return []
    try:
        url = f"{SNAPCRAFT_API}?q={urllib.parse.quote(q)}&fields=title,media"
        req = urllib.request.Request(
            url,
            headers={"Snap-Device-Series": "16", "User-Agent": BROWSER_UA, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read(200_000).decode("utf-8", errors="replace"))
        for entry in (data.get("results") or [])[:5]:
            if not isinstance(entry, dict):
                continue
            sname = str(entry.get("name") or "")
            snap = entry.get("snap") if isinstance(entry.get("snap"), dict) else {}
            stitle = str(snap.get("title") or "")
            stokens = {_norm_app_token(sname), _norm_app_token(stitle)}
            stokens.discard("")
            if target_tokens & stokens:
                shots = [
                    str(m.get("url") or "").strip()
                    for m in (snap.get("media") or [])
                    if isinstance(m, dict) and m.get("type") == "screenshot" and m.get("url")
                ]
                shots = [u for u in shots if _is_usable_screenshot_url(u)]
                if shots:
                    return shots[:5]
    except Exception:
        pass
    return []


def _fetch_homepage_screenshots(homepage_url: str) -> list[str]:
    """Extract hero/screenshot <img> tags and og:image from an app's official website."""
    u = str(homepage_url or "").strip()
    if not u.startswith(("http://", "https://")) or "github.com/" in u.lower():
        return []
    try:
        req = urllib.request.Request(
            u,
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "html" not in ctype and "xml" not in ctype:
                return []
            html = resp.read(250_000).decode("utf-8", errors="ignore")
    except Exception:
        return []

    candidates: list[tuple[int, str]] = []
    seen: set[str] = set()

    def _add(raw_u: str, alt: str = "", boost: int = 0):
        full = urllib.parse.urljoin(u, str(raw_u or "").strip())
        if full in seen or not _is_usable_screenshot_url(full, alt):
            return
        seen.add(full)
        candidates.append((_score_screenshot_candidate(full, alt) + boost, full))

    for m in re.finditer(r"<img\b[^>]*>", html, re.I):
        tag = m.group(0)
        src_m = re.search(r"""(?:src|data-src)\s*=\s*['"]([^'"]+)['"]""", tag, re.I)
        alt_m = re.search(r"""alt\s*=\s*['"]([^'"]*)['"]""", tag, re.I)
        if src_m:
            src_val = src_m.group(1)
            alt_val = alt_m.group(1) if alt_m else ""
            # Only accept homepage <img> tags that look like screenshots/previews/hero visuals
            if _GOOD_SHOT_HINT_RE.search(src_val) or _GOOD_SHOT_HINT_RE.search(alt_val):
                _add(src_val, alt_val, boost=15)

    for prop in ("og:image", "twitter:image"):
        mm = re.search(
            rf"""<meta[^>]+(?:property|name)\s*=\s*['"]{prop}['"][^>]+content\s*=\s*['"]([^'"]+)['"]""",
            html,
            re.I,
        )
        if not mm:
            mm = re.search(
                rf"""<meta[^>]+content\s*=\s*['"]([^'"]+)['"][^>]+(?:property|name)\s*=\s*['"]{prop}['"]""",
                html,
                re.I,
            )
        if mm:
            _add(mm.group(1), "preview", boost=5)

    candidates.sort(key=lambda x: -x[0])
    return [url for sc, url in candidates if sc >= 15][:4]


def _fetch_web_search_screenshots(app_name: str, summary: str = "") -> list[str]:
    """Web image search fallback (no CAPTCHA) when official repos/homepages have no screenshots."""
    clean_name = re.sub(r"\([^)]*\)", "", str(app_name or "")).strip()
    if len(clean_name) < 2:
        return []
    # Keep query focused on authentic desktop/linux app screenshots
    query = f'"{clean_name}" linux app screenshot'
    url = (
        "https://www.bing.com/images/async?q="
        + urllib.parse.quote(query)
        + "&first=1&count=12&adlt=moderate"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=7) as resp:
            html = resp.read(350_000).decode("utf-8", errors="ignore")
    except Exception:
        return []

    murls = re.findall(r"murl&quot;:&quot;(https?://[^&]+?)&quot;", html)
    out: list[str] = []
    for raw_u in murls:
        u = raw_u.replace("\\/", "/").strip()
        if u in out or not _is_usable_screenshot_url(u):
            continue
        out.append(u)
        if len(out) >= 4:
            break
    return out


def fetch_app_screenshots(
    item: AppItem,
    allow_web_fallback: bool = True,
    max_shots: int = 5,
) -> tuple[list[str], str]:
    """Multi-tier screenshot resolver for ANY app (Flatpak, native repo, AppImage, community).

    Returns (urls, source_label) cached on disk for 72 hours.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_key = f"{item.source_type}|{item.id}|{item.name}|{item.homepage_url}|{int(allow_web_fallback)}"
    digest = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()[:16]
    cache_file = CACHE_DIR / f"shots_{digest}.json"
    if _cache_fresh(cache_file, 72):
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("urls"), list):
                return list(cached["urls"])[:max_shots], str(cached.get("source") or "")
        except Exception:
            pass

    shots: list[str] = []
    source_label = ""

    def _save_and_return(urls: list[str], src: str) -> tuple[list[str], str]:
        cleaned = list(dict.fromkeys(u for u in urls if u))[:max_shots]
        try:
            cache_file.write_text(
                json.dumps({"urls": cleaned, "source": src}),
                encoding="utf-8",
            )
        except Exception:
            pass
        return cleaned, src

    # Tier 1: Existing screenshots (e.g. already fetched from Flathub AppStream)
    if item.screenshots:
        valid = [u for u in item.screenshots if _is_usable_screenshot_url(u)]
        if valid:
            return _save_and_return(valid, item.extra.get("screenshots_source") or "Flathub AppStream")

    # Tier 2: AppImageHub pre-populated screenshots
    hub_shots = _extract_appimagehub_screenshots(item)
    if hub_shots:
        return _save_and_return(hub_shots, "AppImageHub")

    # Tier 1b: Cross-format Flathub lookup (gives official high-res shots for native & AppImage apps!)
    fh_shots = _find_flathub_match_screenshots(item)
    if fh_shots:
        return _save_and_return(fh_shots, "Flathub AppStream")

    # Tier 3: GitHub Repository README screenshots
    gh_repo = _extract_github_owner_repo(item)
    if gh_repo:
        gh_shots = _extract_github_readme_screenshots(gh_repo)
        if gh_shots:
            return _save_and_return(gh_shots, f"GitHub ({gh_repo})")

    # Tier 4: Snapcraft Store API official screenshots
    snap_shots = _fetch_snapcraft_screenshots(item)
    if snap_shots:
        return _save_and_return(snap_shots, "Snapcraft Store")

    # Tier 5: Official Homepage screenshot / OpenGraph preview
    if item.homepage_url:
        hp_shots = _fetch_homepage_screenshots(item.homepage_url)
        if hp_shots:
            return _save_and_return(hp_shots, "Official Website")

    # Tier 6: Web Image Search Fallback (when repo/store/homepage had none)
    if allow_web_fallback:
        web_shots = _fetch_web_search_screenshots(item.name, item.summary)
        if web_shots:
            return _save_and_return(web_shots, "Web Preview")

    return _save_and_return(shots, source_label)
