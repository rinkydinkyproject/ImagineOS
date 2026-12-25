"""Live CVE Security Scoring (OSV.dev + Exact CVSS v3.1) & Known-Issue Advisory Engine.

Features:
  - Queries official Google/OpenSSF OSV.dev API (zero API key, covers Debian, Ubuntu,
    openSUSE/SUSE, Fedora/RedHat, Arch, Gentoo, GitHub Security Advisories).
  - Exact FIRST.org CVSS v3.0 / v3.1 base-score calculator (pure Python, zero deps).
  - Actionable urgency guidance (CRITICAL / HIGH / MEDIUM / LOW / CLEAN).
  - Known-issue & manual-intervention advisory matcher (Arch Linux News RSS + OSV advisories).
  - Local 6-hour disk cache (~/.cache/imagineos/chameleon/cve_cache.json) for instant UI.
"""
from __future__ import annotations

import json
import math
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .appimage_engine import USER_AGENT
from .models import CACHE_DIR, AppItem, detect_distro_family, read_os_release

CVE_CACHE_FILE = CACHE_DIR / "cve_cache.json"
NEWS_CACHE_FILE = CACHE_DIR / "distro_advisories_cache.json"
CVE_CACHE_TTL = 21600  # 6 hours


@dataclass
class CveAdvisory:
    id: str
    cvss: float
    severity: str  # CRITICAL | HIGH | MEDIUM | LOW
    summary: str
    url: str


@dataclass
class SecurityReport:
    package: str
    version: str
    max_cvss: float = 0.0
    severity: str = "NONE"  # CRITICAL | HIGH | MEDIUM | LOW | NONE
    urgency_title: str = "No Known Open CVEs"
    urgency_guidance: str = "No unpatched vulnerabilities matched this package version in OSV.dev."
    cves: list[CveAdvisory] = field(default_factory=list)
    known_issues: list[dict[str, str]] = field(default_factory=list)
    checked: bool = True


# ==============================================================================
# Exact FIRST.org CVSS v3.0 / v3.1 Base Score Calculator (Zero Dependencies)
# ==============================================================================
_CVSS3_WEIGHTS = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.20},
    "AC": {"L": 0.77, "H": 0.44},
    "PR_U": {"N": 0.85, "L": 0.62, "H": 0.27},
    "PR_C": {"N": 0.85, "L": 0.68, "H": 0.50},
    "UI": {"N": 0.85, "R": 0.62},
    "C": {"N": 0.00, "L": 0.22, "H": 0.56},
    "I": {"N": 0.00, "L": 0.22, "H": 0.56},
    "A": {"N": 0.00, "L": 0.22, "H": 0.56},
}


def compute_cvss3_score(vector: str) -> float:
    """Compute exact CVSS v3.0/v3.1 base score (0.0..10.0) from a vector string."""
    if not vector or "AV:" not in vector:
        return 0.0
    metrics: dict[str, str] = {}
    for tok in vector.split("/"):
        if ":" in tok:
            k, v = tok.split(":", 1)
            metrics[k.strip().upper()] = v.strip().upper()
    try:
        av = _CVSS3_WEIGHTS["AV"][metrics["AV"]]
        ac = _CVSS3_WEIGHTS["AC"][metrics["AC"]]
        scope = metrics.get("S", "U")
        pr = _CVSS3_WEIGHTS["PR_C" if scope == "C" else "PR_U"][metrics["PR"]]
        ui = _CVSS3_WEIGHTS["UI"][metrics["UI"]]
        c = _CVSS3_WEIGHTS["C"][metrics["C"]]
        i = _CVSS3_WEIGHTS["I"][metrics["I"]]
        a = _CVSS3_WEIGHTS["A"][metrics["A"]]
    except KeyError:
        return 0.0

    iss = 1.0 - ((1.0 - c) * (1.0 - i) * (1.0 - a))
    if iss <= 0:
        return 0.0
    if scope == "U":
        impact = 6.42 * iss
    else:
        impact = 7.52 * (iss - 0.029) - 3.25 * ((iss - 0.02) ** 15)
    exploitability = 8.22 * av * ac * pr * ui
    if impact <= 0:
        return 0.0
    raw = min((impact + exploitability) if scope == "U" else 1.08 * (impact + exploitability), 10.0)
    # FIRST.org Roundup function (ceil to 1 decimal place)
    return math.ceil(round(raw, 5) * 10.0) / 10.0


def severity_from_cvss(score: float) -> str:
    if score >= 9.0:
        return "CRITICAL"
    if score >= 7.0:
        return "HIGH"
    if score >= 4.0:
        return "MEDIUM"
    if score > 0.0:
        return "LOW"
    return "NONE"


def urgency_guidance_for_severity(severity: str, max_cvss: float, count: int) -> tuple[str, str]:
    if severity == "CRITICAL":
        return (
            f"CRITICAL Risk (CVSS {max_cvss:.1f}) — Update Immediately",
            f"{count} known vulnerability advisory(ies) found (highest CVSS {max_cvss:.1f}/10). "
            "Critical flaws can allow remote code execution or privilege escalation — update right away or review advisories before installing.",
        )
    if severity == "HIGH":
        return (
            f"HIGH Risk (CVSS {max_cvss:.1f}) — Update Soon",
            f"{count} security advisory(ies) matched (highest CVSS {max_cvss:.1f}/10). "
            "Apply the patched release at your earliest convenience.",
        )
    if severity == "MEDIUM":
        return (
            f"MEDIUM Risk (CVSS {max_cvss:.1f}) — Scheduled Update",
            f"{count} moderate-severity advisory(ies) found (highest CVSS {max_cvss:.1f}/10). "
            "Include this package in your regular update cycle.",
        )
    if severity == "LOW":
        return (
            f"LOW Risk (CVSS {max_cvss:.1f}) — Patch When Convenient",
            f"{count} low-severity advisory(ies) noted (highest CVSS {max_cvss:.1f}/10). Low practical impact.",
        )
    return (
        "No Known Open CVEs",
        "No active unpatched vulnerabilities matched this package version in OSV.dev.",
    )


def _score_from_vuln(vuln: dict) -> tuple[float, str]:
    best = 0.0
    for sev in vuln.get("severity") or []:
        if not isinstance(sev, dict):
            continue
        sc = str(sev.get("score") or "")
        if sc.startswith("CVSS:3"):
            best = max(best, compute_cvss3_score(sc))
        else:
            try:
                best = max(best, float(sc))
            except ValueError:
                pass
    if best > 0:
        return best, severity_from_cvss(best)
    # Fallback to text severity from distro tracker (Ubuntu / Debian / RedHat)
    db_sev = str((vuln.get("database_specific") or {}).get("severity") or "").upper()
    if not db_sev:
        for sev in vuln.get("severity") or []:
            if isinstance(sev, dict) and sev.get("score"):
                db_sev = str(sev["score"]).upper()
                break
    text_map = {"CRITICAL": 9.5, "HIGH": 7.8, "IMPORTANT": 7.8, "MEDIUM": 5.5, "MODERATE": 5.5, "LOW": 3.1}
    for k, val in text_map.items():
        if k in db_sev:
            return val, severity_from_cvss(val)
    return 5.0, "MEDIUM"


def _osv_ecosystems_for_system() -> list[str]:
    fam = detect_distro_family()
    osr = read_os_release()
    did = osr.get("ID", "").lower()
    if fam == "debian":
        return ["Ubuntu", "Debian"] if "ubuntu" in did or "pop" in did or "mint" in did else ["Debian", "Ubuntu"]
    if fam == "opensuse":
        return ["openSUSE", "SUSE", "Debian"]
    if fam == "fedora":
        return ["Red Hat", "Debian"]
    if fam == "arch":
        return ["Debian", "Ubuntu"]  # OSV Linux package advisories cross-matched by upstream version
    return ["Debian"]


def _clean_version_for_osv(ver: str) -> str:
    if not ver or ver.lower() in ("latest", "installed", "adopted", "local", "aur", "copr", "pacstall", "portage"):
        return ""
    v = ver.strip()
    # Strip Arch epoch (1:3.0.24-1 -> 3.0.24) and distro pkgrel suffix (-1.1, -8.1)
    if ":" in v:
        v = v.split(":", 1)[1]
    v = re.sub(r"^v(?=\d)", "", v, flags=re.I)
    v = re.sub(r"-\d+(?:\.\d+)*$", "", v)
    return v


def _load_json_cache(path) -> dict:
    try:
        if path.is_file():
            d = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def _save_json_cache(path, data: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def fetch_distro_known_issues(pkg_name: str) -> list[dict[str, str]]:
    """Fetch relevant known-issue / manual-intervention notices (Arch Linux News RSS, etc.)."""
    fam = detect_distro_family()
    if fam != "arch":
        return []
    now = int(time.time())
    cache = _load_json_cache(NEWS_CACHE_FILE)
    news_items: list[dict[str, str]] = []
    if (now - int(cache.get("ts") or 0)) < CVE_CACHE_TTL and isinstance(cache.get("arch_news"), list):
        news_items = cache["arch_news"]
    else:
        try:
            req = urllib.request.Request("https://archlinux.org/feeds/news/", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=8) as resp:
                xml_txt = resp.read().decode("utf-8", errors="replace")
            root = ET.fromstring(xml_txt)
            for item in root.findall(".//item")[:20]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                if title and link:
                    news_items.append({"title": title, "url": link, "date": pub[:16], "source": "Arch Linux News"})
            if news_items:
                cache["ts"] = now
                cache["arch_news"] = news_items
                _save_json_cache(NEWS_CACHE_FILE, cache)
        except Exception:
            pass

    clean = re.sub(r"-(bin|git|appimage|qt|gtk)$", "", pkg_name.lower()).strip()
    if len(clean) < 3:
        return []
    hits = []
    for n in news_items:
        tlow = n["title"].lower()
        if re.search(rf"\b{re.escape(clean)}\b", tlow):
            hits.append(n)
    return hits[:3]


def fetch_security_report(
    pkg_name: str,
    version: str = "",
    use_cache: bool = True,
) -> SecurityReport:
    """Query OSV.dev + distro known issues for a package & return CVSS scores + urgency guidance."""
    clean_pkg = re.sub(r"-(bin|git|appimage|desktop)$", "", pkg_name.lower().strip())
    clean_ver = _clean_version_for_osv(version)
    if not clean_pkg or len(clean_pkg) < 2:
        return SecurityReport(package=pkg_name, version=version, checked=False)

    cache_key = f"{clean_pkg}@{clean_ver or 'any'}"
    now = int(time.time())
    cache = _load_json_cache(CVE_CACHE_FILE) if use_cache else {}
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
        cves = [CveAdvisory(**c) for c in (cached.get("cves") or [])]
        return SecurityReport(
            package=pkg_name,
            version=version,
            max_cvss=float(cached.get("max_cvss") or 0.0),
            severity=str(cached.get("severity") or "NONE"),
            urgency_title=str(cached.get("urgency_title") or "No Known Open CVEs"),
            urgency_guidance=str(cached.get("urgency_guidance") or ""),
            cves=cves,
            known_issues=list(cached.get("known_issues") or []),
            checked=True,
        )

    vulns_raw: list[dict] = []
    ecosystems = _osv_ecosystems_for_system()
    # Only query OSV with a concrete version (avoids false-positive ancient 2005 CVEs!)
    if clean_ver:
        for eco in ecosystems[:2]:
            try:
                payload = {"version": clean_ver, "package": {"name": clean_pkg, "ecosystem": eco}}
                req = urllib.request.Request(
                    "https://api.osv.dev/v1/query",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                found = data.get("vulns") or []
                if found:
                    vulns_raw.extend(found)
                    break
            except Exception:
                continue

    advisories: list[CveAdvisory] = []
    seen_ids: set[str] = set()
    for v in vulns_raw:
        if not isinstance(v, dict):
            continue
        vid = str(v.get("id") or "")
        aliases = [str(a) for a in (v.get("aliases") or []) if str(a).startswith("CVE-")]
        display_id = aliases[0] if aliases else vid
        if not display_id or display_id in seen_ids:
            continue
        seen_ids.add(display_id)
        cvss, sev = _score_from_vuln(v)
        summ = str(v.get("summary") or v.get("details") or "Security vulnerability advisory").strip().splitlines()[0][:150]
        url = f"https://osv.dev/vulnerability/{vid}" if vid else f"https://nvd.nist.gov/vuln/detail/{display_id}"
        for ref in v.get("references") or []:
            if isinstance(ref, dict) and ref.get("type") == "ADVISORY" and ref.get("url"):
                url = str(ref["url"])
                break
        advisories.append(CveAdvisory(id=display_id, cvss=cvss, severity=sev, summary=summ, url=url))

    advisories.sort(key=lambda c: (-c.cvss, c.id))
    top_cves = advisories[:5]
    max_cvss = top_cves[0].cvss if top_cves else 0.0
    max_sev = top_cves[0].severity if top_cves else "NONE"
    u_title, u_guide = urgency_guidance_for_severity(max_sev, max_cvss, len(advisories))
    known_issues = fetch_distro_known_issues(clean_pkg)

    report = SecurityReport(
        package=pkg_name,
        version=version,
        max_cvss=max_cvss,
        severity=max_sev,
        urgency_title=u_title,
        urgency_guidance=u_guide,
        cves=top_cves,
        known_issues=known_issues,
        checked=True,
    )
    if use_cache:
        cache[cache_key] = {
            "ts": now,
            "max_cvss": max_cvss,
            "severity": max_sev,
            "urgency_title": u_title,
            "urgency_guidance": u_guide,
            "cves": [{"id": c.id, "cvss": c.cvss, "severity": c.severity, "summary": c.summary, "url": c.url} for c in top_cves],
            "known_issues": known_issues,
        }
        _save_json_cache(CVE_CACHE_FILE, cache)
    return report


def fetch_security_for_item(item: AppItem) -> SecurityReport:
    pkg = item.install_ref if item.source_type in ("rpm", "pacman", "apt", "dnf", "aur", "pacstall", "slackpkg") else item.name
    if "/" in pkg:
        pkg = pkg.rsplit("/", 1)[-1]
    return fetch_security_report(pkg, item.version)
