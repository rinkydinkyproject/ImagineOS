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

USER_AGENT = "ImagineOS-Chameleon/0.2"
FLATHUB_API = "https://flathub.org/api/v2"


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
        extra={"remotes": "flathub", "scope": inst_info[1] if inst_info else "system"},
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
            rels = app_data.get("releases") or []
            if rels and isinstance(rels[0], dict):
                out["version"] = str(rels[0].get("version") or "")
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


def fetch_cached_image(url: str, timeout: int = 10) -> Path | None:
    """Download an icon or screenshot URL once into ~/.cache/imagineos/chameleon/images/."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    ext = ".svg" if url.lower().split("?")[0].endswith(".svg") else ".png"
    target = IMAGE_CACHE_DIR / f"{digest}{ext}"
    if target.is_file() and target.stat().st_size > 64:
        return target
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(4 * 1024 * 1024)
        if len(raw) < 64:
            return None
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(raw)
        tmp.replace(target)
        return target
    except Exception:
        return None
