"""Live CVE Security Scoring, Community Repo Security Audits (AUR / OPI / Pacstall),
Universal Ownership/Provenance Verification & Multi-Repo Advisory/News Engine.

Features:
  - Queries official Google/OpenSSF OSV.dev API (zero API key, covers Debian, Ubuntu,
    openSUSE/SUSE, Fedora/RedHat, Arch, Gentoo, GitHub Security Advisories).
  - Exact FIRST.org CVSS v3.0 / v3.1 base-score calculator (pure Python, zero deps).
  - Dedicated community repo security audits for:
      * AUR      : AUR RPC v5 metadata (orphan, out-of-date, submission age, votes,
                   ownership transfer), static PKGBUILD security scan, Arch Security
                   Tracker JSON advisories & current Arch/AUR News RSS items.
      * OPI      : OBS project trust tier (home:* personal repo vs devel:* vs vendor
                   plugin), OBS _meta maintainer/URL inspection & openSUSE News/Advisories.
      * Pacstall : Live .pacscript static security scan (missing hashes, curl|sh, http,
                   root install hooks), maintainer vs upstream check, GitHub commit
                   last-updated lookup & Pacstall Releases + Ubuntu USN / Debian DSA.
  - Universal last-updated date extraction & maintainer-vs-upstream owner mismatch
    detection across ALL supported repos (Native, Flatpak, AppImage, AUR, OPI, Pacstall,
    COPR, GURU, SBo).
  - Repo-native security advisory feeds (Arch Security Tracker + News, openSUSE News,
    Ubuntu USN, Debian DSA, Pacstall Releases, Fedora Bodhi, Gentoo GLSA, Slackware).
  - Local 6-hour disk cache (~/.cache/imagineos/chameleon/) for snappy UI.
"""
from __future__ import annotations

import email.utils
import json
import math
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .appimage_engine import USER_AGENT
from .models import APPIMAGE_REGISTRY, CACHE_DIR, AppItem, detect_distro_family, get_distro_info, read_os_release

CVE_CACHE_FILE = CACHE_DIR / "cve_cache.json"
NEWS_CACHE_FILE = CACHE_DIR / "distro_advisories_cache.json"
REPO_AUDIT_CACHE_FILE = CACHE_DIR / "repo_audit_cache.json"
CVE_CACHE_TTL = 21600  # 6 hours


@dataclass
class CveAdvisory:
    id: str
    cvss: float
    severity: str  # CRITICAL | HIGH | MEDIUM | LOW
    summary: str
    url: str


@dataclass
class RepoSecurityFinding:
    level: str  # CRITICAL | HIGH | MEDIUM | LOW | INFO
    code: str
    title: str
    detail: str
    url: str = ""


@dataclass
class SecurityReport:
    package: str
    version: str
    source_type: str = ""
    max_cvss: float = 0.0
    severity: str = "NONE"  # CRITICAL | HIGH | MEDIUM | LOW | NONE
    urgency_title: str = "No Known Open CVEs"
    urgency_guidance: str = "No unpatched vulnerabilities matched this package version in OSV.dev."
    cves: list[CveAdvisory] = field(default_factory=list)
    known_issues: list[dict[str, str]] = field(default_factory=list)
    repo_news: list[dict[str, str]] = field(default_factory=list)
    repo_findings: list[RepoSecurityFinding] = field(default_factory=list)
    last_updated: str = ""
    last_updated_days: int = -1
    repo_maintainer: str = ""
    upstream_author: str = ""
    ownership_status: str = "unknown"  # verified_upstream | distro_maintained | different_owner | orphaned | unknown
    ownership_note: str = ""
    trust_tier: str = "standard"  # verified | official | community | caution | high_risk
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


def _osv_ecosystems_for_system(source_type: str = "") -> list[str]:
    if source_type in ("opi", "rpm"):
        return ["openSUSE", "SUSE", "Debian"]
    if source_type in ("pacstall", "apt"):
        return ["Ubuntu", "Debian"]
    if source_type in ("dnf", "copr"):
        return ["Red Hat", "Debian"]
    if source_type in ("aur", "pacman"):
        return ["Debian", "Ubuntu"]
    fam = detect_distro_family()
    osr = read_os_release()
    did = osr.get("ID", "").lower()
    if fam == "debian":
        return ["Ubuntu", "Debian"] if any(x in did for x in ("ubuntu", "pop", "mint")) else ["Debian", "Ubuntu"]
    if fam == "opensuse":
        return ["openSUSE", "SUSE", "Debian"]
    if fam == "fedora":
        return ["Red Hat", "Debian"]
    if fam == "arch":
        return ["Debian", "Ubuntu"]
    return ["Debian"]


def _clean_version_for_osv(ver: str) -> str:
    if not ver or ver.lower() in (
        "latest", "installed", "adopted", "local", "aur", "copr", "pacstall", "portage", "opi plugin",
    ):
        return ""
    v = ver.strip()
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


# ==============================================================================
# Universal Timestamp / Last-Updated Normalizer
# ==============================================================================
def parse_timestamp_seconds(val: Any) -> int:
    """Convert UNIX epoch, ISO-8601, RFC-2822, pacman/rpm Build Date, or YYYY-MM-DD to epoch seconds."""
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        iv = int(val)
        return iv if iv > 946684800 else 0  # sanity: after 2000-01-01
    s = str(val).strip()
    if not s:
        return 0
    if re.fullmatch(r"\d{9,11}", s):
        return int(s)
    # Already formatted like "2026-12-22 (3d ago)" -> extract YYYY-MM-DD
    m_ymd = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m_ymd and len(s) <= 28:
        try:
            dt = datetime.strptime(m_ymd.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except Exception:
            pass
    # ISO-8601 (e.g. 2026-12-22T18:45:10Z or +00:00)
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        pass
    # RFC-2822 (RSS pubDate, HTTP Date, Debian changelog)
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
    except Exception:
        pass
    # Pacman / RPM Build Date (e.g. "Tue 22 Dec 2026 04:15:00 PM MST" or "Mon Dec 22 16:15:00 2026")
    # Strip trailing 3-4 letter timezone abbreviation if present
    s_notz = re.sub(r"\s+[A-Z]{2,5}$", "", s)
    for fmt in (
        "%a %d %b %Y %I:%M:%S %p",
        "%a %d %b %Y %H:%M:%S",
        "%a %b %d %H:%M:%S %Y",
        "%Y-%m-%d %H:%M:%S",
        "%d %b %Y",
        "%b %d %Y",
    ):
        try:
            dt = datetime.strptime(s_notz, fmt).replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except Exception:
            continue
    return 0


def format_last_updated(val: Any, now_ts: int | None = None) -> tuple[str, int]:
    """Format any timestamp into ('YYYY-MM-DD (Xd ago)', age_days). Returns ('', -1) if unknown."""
    ts = parse_timestamp_seconds(val)
    if ts <= 0:
        return "", -1
    now = int(now_ts if now_ts is not None else time.time())
    date_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    age_days = max(0, int((now - ts) // 86400))
    if age_days == 0:
        rel = "today"
    elif age_days == 1:
        rel = "1d ago"
    elif age_days < 30:
        rel = f"{age_days}d ago"
    elif age_days < 365:
        rel = f"{age_days // 30}mo ago"
    else:
        yrs = age_days / 365.25
        rel = f"{yrs:.1f}y ago" if yrs < 10 else f"{int(yrs)}y ago"
    return f"{date_str} ({rel})", age_days


# ==============================================================================
# Universal Maintainer vs Upstream Author Ownership Verification
# ==============================================================================
_OFFICIAL_DISTRO_TOKENS = (
    "archlinux.org", "arch linux", "cachyos.org", "cachyos",
    "opensuse.org", "opensuse", "suse.com", "suse llc", "imagineos",
    "fedoraproject.org", "fedora project", "redhat.com", "red hat",
    "ubuntu.com", "ubuntu developers", "canonical", "debian.org", "debian",
    "gentoo.org", "gentoo", "slackware.com", "slackware",
)

_KNOWN_THIRD_PARTY_REPACKAGERS = {
    "ivan-hc", "pkgforge-dev", "pkgforge", "appimagecommunity", "samueru-sama",
    "portable-linux-apps", "prob0n0", "probonopd",
}

_OPI_PLUGIN_VENDORS: dict[str, tuple[str, str]] = {
    "codecs": ("Packman Team", "packman.links2linux.org"),
    "packman": ("Packman Team", "packman.links2linux.org"),
    "vscode": ("Microsoft (Official Vendor Repo)", "microsoft.com"),
    "chrome": ("Google LLC (Official Vendor Repo)", "google.com"),
    "brave": ("Brave Software (Official Vendor Repo)", "brave.com"),
    "vivaldi": ("Vivaldi Technologies (Official Vendor Repo)", "vivaldi.com"),
    "edge": ("Microsoft (Official Vendor Repo)", "microsoft.com"),
    "zoom": ("Zoom Video Communications (Official Vendor Repo)", "zoom.us"),
    "msteams": ("Microsoft (Official Vendor Repo)", "microsoft.com"),
    "skype": ("Microsoft (Official Vendor Repo)", "microsoft.com"),
    "sublime": ("Sublime HQ (Official Vendor Repo)", "sublimetext.com"),
    "anydesk": ("AnyDesk Software (Official Vendor Repo)", "anydesk.com"),
    "plex": ("Plex Inc. (Official Vendor Repo)", "plex.tv"),
    "resilio-sync": ("Resilio Inc. (Official Vendor Repo)", "resilio.com"),
    "yandex-browser": ("Yandex (Official Vendor Repo)", "yandex.com"),
}


def extract_upstream_owner_from_url(url: str) -> str:
    """Extract an upstream organization/owner or registrable domain from a project URL."""
    u = (url or "").strip()
    if not u or not u.startswith(("http://", "https://")):
        return ""
    try:
        parsed = urllib.parse.urlparse(u)
        host = (parsed.hostname or "").lower()
        if not host:
            return ""
        # Skip package repo self-links (not upstream!)
        if any(
            h in host
            for h in ("aur.archlinux.org", "flathub.org", "pacstall.dev", "software.opensuse.org", "build.opensuse.org")
        ):
            return ""
        path_parts = [p for p in parsed.path.split("/") if p]
        if host in ("github.com", "gitlab.com", "codeberg.org", "bitbucket.org", "sr.ht", "git.sr.ht"):
            if path_parts:
                owner = path_parts[0].lstrip("~")
                if owner.lower() not in ("releases", "download", "explore", "topics"):
                    return f"{owner} ({host.split('.')[0].title()})"
        if host.startswith("www."):
            host = host[4:]
        # Collapse deep subdomains like code.visualstudio.com -> visualstudio.com (keep 2 labels unless co.uk)
        labels = host.split(".")
        if len(labels) >= 3 and labels[-2] not in ("co", "org", "com", "gov", "ac"):
            return ".".join(labels[-2:])
        return host
    except Exception:
        return ""


def _owner_tokens(text: str) -> set[str]:
    """Normalize an owner/maintainer/domain string into comparable identity tokens."""
    if not text:
        return set()
    low = text.lower()
    # Extract email domain if present (e.g. "Jane <jane@mozilla.org>" -> "mozilla")
    toks: set[str] = set()
    for em in re.findall(r"[\w.+-]+@([a-z0-9.-]+)", low):
        dom = em.split(".")
        if len(dom) >= 2:
            dom_root = dom[-2]
            if dom_root not in ("gmail", "proton", "protonmail", "outlook", "hotmail", "yahoo", "icloud", "fastmail", "live", "pm", "me", "users", "noreply"):
                toks.add(dom_root)
    # Strip emails and bracketed annotations
    clean = re.sub(r"<[^>]+>", " ", low)
    clean = re.sub(r"\((github|gitlab|codeberg|bitbucket|official vendor repo|unverified)\)", " ", clean)
    for w in re.findall(r"[a-z0-9]{3,}", clean):
        if w not in (
            "com", "org", "net", "dev", "app", "www", "http", "https", "the", "inc", "llc",
            "ltd", "team", "project", "developers", "community", "foundation", "software",
            "linux", "packages", "flathub", "official", "vendor", "repo", "packager", "maintainer",
            "github", "gitlab", "codeberg", "bin", "git", "appimage",
        ):
            toks.add(w)
    return toks


def _is_official_distro_packager(maintainer: str) -> bool:
    low = (maintainer or "").lower()
    return any(tok in low for tok in _OFFICIAL_DISTRO_TOKENS)


def assess_package_ownership(
    source_type: str,
    repo_maintainer: str,
    upstream_author: str,
    homepage_url: str = "",
    repo_or_remote: str = "",
    verified: bool = False,
    pkg_name: str = "",
    source_urls: list[str] | None = None,
) -> tuple[str, bool, str, str, str, list[RepoSecurityFinding]]:
    """Compare repo publisher/maintainer against upstream author across ALL repo types.

    Returns:
      (ownership_status, owner_mismatch, note, resolved_maintainer, resolved_upstream, findings)
    """
    findings: list[RepoSecurityFinding] = []
    maint = (repo_maintainer or "").strip()
    upstream = (upstream_author or "").strip()

    if not upstream and homepage_url:
        upstream = extract_upstream_owner_from_url(homepage_url)
    if not upstream and source_urls:
        for su in source_urls:
            cand = extract_upstream_owner_from_url(su)
            if cand:
                upstream = cand
                break

    # 1. Orphaned AUR package
    if source_type == "aur" and maint.lower() in ("", "none", "orphan", "orphaned", "unmaintained"):
        note = (
            f"Orphaned AUR package (no active maintainer)"
            + (f"; upstream is {upstream}." if upstream else ".")
        )
        findings.append(
            RepoSecurityFinding(
                level="HIGH",
                code="AUR_ORPHANED",
                title="Orphaned AUR Package (No Maintainer)",
                detail="This AUR package currently has no maintainer. Anyone can adopt it and push unreviewed PKGBUILD updates.",
                url=f"https://aur.archlinux.org/packages/{pkg_name}" if pkg_name else "",
            )
        )
        return "orphaned", True, note, "Orphaned (None)", upstream, findings

    # 2. Flatpak / Flathub verification check
    if source_type == "flatpak":
        if verified:
            note = f"Verified on Flathub directly by upstream publisher ({upstream or maint or 'Verified Developer'})."
            return "verified_upstream", False, note, maint or upstream, upstream or maint, findings
        if repo_or_remote.lower() in ("flathub", "flathub-beta", ""):
            note = (
                f"Unverified Flathub package — maintained by community contributors rather than verified directly by upstream"
                + (f" ({upstream})." if upstream else ".")
            )
            findings.append(
                RepoSecurityFinding(
                    level="LOW",
                    code="OWNER_MISMATCH",
                    title="Unverified Community Flatpak Packaging",
                    detail=note,
                    url=homepage_url,
                )
            )
            return "different_owner", True, note, maint or "Flathub Community (Unverified)", upstream, findings

    # 3. AppImage third-party repackage check
    if source_type == "appimage":
        maint_low = maint.lower().split("/")[0].strip()
        if maint_low in _KNOWN_THIRD_PARTY_REPACKAGERS:
            note = (
                f"Community-repackaged AppImage hosted by '{maint}'"
                + (f", different from upstream author ({upstream})." if upstream else " (third-party AppImage repackager).")
            )
            findings.append(
                RepoSecurityFinding(
                    level="MEDIUM",
                    code="OWNER_MISMATCH",
                    title="Different Owner — Third-Party AppImage Repack",
                    detail=note,
                    url=homepage_url,
                )
            )
            return "different_owner", True, note, maint, upstream, findings
        if maint and upstream:
            mt = _owner_tokens(maint)
            ut = _owner_tokens(upstream)
            if mt and ut and (mt & ut):
                note = f"AppImage published directly from upstream repository ({maint})."
                return "verified_upstream", False, note, maint, upstream, findings
            if mt and ut:
                note = f"Different owner: AppImage hosted by '{maint}', which differs from upstream '{upstream}'."
                findings.append(
                    RepoSecurityFinding(
                        level="MEDIUM",
                        code="OWNER_MISMATCH",
                        title="Different Owner / Maintainer vs Upstream",
                        detail=note,
                        url=homepage_url,
                    )
                )
                return "different_owner", True, note, maint, upstream, findings
        if maint:
            return "verified_upstream", False, f"AppImage published by '{maint}'.", maint, upstream or maint, findings
        return "unknown", False, "Local/untracked AppImage — publisher identity unknown.", maint, upstream, findings

    # 4. OPI plugin vendor check
    if source_type == "opi" and pkg_name.lower() in _OPI_PLUGIN_VENDORS:
        v_name, v_dom = _OPI_PLUGIN_VENDORS[pkg_name.lower()]
        if pkg_name.lower() in ("codecs", "packman"):
            note = f"Third-party community repository maintained by {v_name} ({v_dom}), not openSUSE."
            return "different_owner", True, note, v_name, v_dom, findings
        note = f"Configured via OPI using vendor's own repository: {v_name} ({v_dom})."
        return "verified_upstream", False, note, v_name, v_dom, findings

    # 5. Direct token match between repo maintainer and upstream author/domain
    mt = _owner_tokens(maint)
    ut = _owner_tokens(upstream)
    if maint and upstream and mt and ut and (mt & ut):
        note = f"Repo publisher ({maint}) matches upstream owner ({upstream})."
        return "verified_upstream", False, note, maint, upstream, findings

    # 6. Official distro packager on a native repo (pacman, rpm, apt, dnf, portage, slackpkg)
    if source_type in ("rpm", "pacman", "apt", "dnf", "portage", "slackpkg"):
        if maint and _is_official_distro_packager(maint):
            note = (
                f"Official distro package maintained by {maint}"
                + (f" (upstream: {upstream})." if upstream else ".")
            )
            return "distro_maintained", False, note, maint, upstream, findings
        if maint and upstream:
            note = f"Different owner: packaged by '{maint}' (third-party repo '{repo_or_remote or source_type}'), whereas upstream is '{upstream}'."
            findings.append(
                RepoSecurityFinding(
                    level="MEDIUM",
                    code="OWNER_MISMATCH",
                    title="Different Packager vs Upstream Author",
                    detail=note,
                )
            )
            return "different_owner", True, note, maint, upstream, findings
        if maint:
            return "distro_maintained", False, f"Packaged by {maint}.", maint, upstream, findings
        return "unknown", False, "Package publisher metadata was not supplied by this repository.", maint, upstream, findings

    # 7. Community repos (AUR, OPI, Pacstall, COPR, GURU, SBo)
    if source_type in ("aur", "opi", "pacstall", "copr", "guru", "sbo"):
        repo_label = {
            "aur": "AUR",
            "opi": f"OPI / OBS ({repo_or_remote or 'community'})",
            "pacstall": "Pacstall",
            "copr": f"COPR ({repo_or_remote or 'community'})",
            "guru": "Gentoo GURU",
            "sbo": "SlackBuilds (SBo)",
        }.get(source_type, source_type.upper())
        if maint and upstream:
            note = (
                f"Different owner: packaged on {repo_label} by '{maint}', "
                f"which differs from upstream '{upstream}'."
            )
            findings.append(
                RepoSecurityFinding(
                    level="MEDIUM",
                    code="OWNER_MISMATCH",
                    title=f"Different Owner — {repo_label} Maintainer ≠ Upstream",
                    detail=note,
                    url=homepage_url,
                )
            )
            return "different_owner", True, note, maint, upstream, findings
        if maint:
            note = f"Community-packaged on {repo_label} by '{maint}' (unverified against upstream author)."
            findings.append(
                RepoSecurityFinding(
                    level="LOW",
                    code="COMMUNITY_MAINTAINER",
                    title=f"Third-Party {repo_label} Maintainer ({maint})",
                    detail=note,
                )
            )
            return "different_owner", True, note, maint, upstream, findings

    return "unknown", False, "Publisher provenance data not supplied by this repository.", maint, upstream, findings


# ==============================================================================
# Static Build Script Security Scanner (AUR PKGBUILD & Pacstall .pacscript)
# ==============================================================================
def audit_build_script(
    script_text: str,
    kind: str = "PKGBUILD",
    pkg_name: str = "",
) -> tuple[list[RepoSecurityFinding], dict[str, Any]]:
    """Statically audit a PKGBUILD or .pacscript without executing it.

    Returns (findings, extracted_metadata_dict).
    """
    findings: list[RepoSecurityFinding] = []
    meta: dict[str, Any] = {"source_urls": []}
    if not script_text or not script_text.strip():
        return findings, meta

    is_vcs = bool(re.search(r"-(git|hg|svn|bzr|nightly|daily)$", (pkg_name or "").lower()))

    # Extract URLs mentioned in script
    urls = re.findall(r"https?://[^\s\"')>]+", script_text)
    meta["source_urls"] = urls[:12]

    # Parse Pacstall / PKGBUILD metadata variables
    for key in ("pkgname", "pkgver", "homepage", "url", "pkgdesc", "repology"):
        m = re.search(rf"^\s*{key}\s*=\s*(?:\(\s*)?[\"']?([^\"'\n\)]+)", script_text, re.M)
        if m:
            meta[key] = m.group(1).strip()

    # Maintainer parsing (supports Pacstall array `maintainer=("Name <email>")` or scalar)
    m_maint_arr = re.search(r"^\s*maintainer\s*=\s*\((.*?)\)", script_text, re.M | re.S)
    if m_maint_arr:
        raw_m = re.findall(r"[\"']([^\"']+)[\"']", m_maint_arr.group(1))
        if raw_m:
            meta["maintainer"] = ", ".join(x.strip() for x in raw_m[:3])
    if not meta.get("maintainer"):
        m_maint = re.search(r"^\s*maintainer\s*=\s*[\"']?([^\"'\n]+)", script_text, re.M)
        if m_maint:
            meta["maintainer"] = m_maint.group(1).strip()

    # Strip comment-only lines for security regexes so comments don't cause false alarms
    code_lines = [ln for ln in script_text.splitlines() if not ln.lstrip().startswith("#")]
    code = "\n".join(code_lines)

    # 1. Remote pipe-to-shell or obfuscated payload execution (CRITICAL)
    if re.search(r"(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b", code, re.I):
        findings.append(
            RepoSecurityFinding(
                level="CRITICAL",
                code="SCRIPT_REMOTE_PIPE",
                title=f"Remote Pipe-to-Shell Detected in {kind}",
                detail=f"The {kind} pipes a remote curl/wget download directly into a shell. Review the build script carefully before installing!",
            )
        )
    if re.search(r"base64\s+(?:-d|--decode)[^|\n]*\|\s*(?:ba|z)?sh\b|eval\s+[\"']?\$\((?:curl|wget)", code, re.I):
        findings.append(
            RepoSecurityFinding(
                level="CRITICAL",
                code="SCRIPT_OBFUSCATED_EXEC",
                title=f"Obfuscated / Remote Eval Command in {kind}",
                detail=f"The {kind} decodes or evals remote/base64 content at build time. High supply-chain risk — inspect manually.",
            )
        )

    # 2. Dangerous privilege/destructive commands (HIGH)
    if re.search(r"chmod\s+(?:[u+]*s|4[0-7]{3})\b", code):
        findings.append(
            RepoSecurityFinding(
                level="HIGH",
                code="SCRIPT_SUID_BIT",
                title=f"Sets SUID Privilege Bit in {kind}",
                detail=f"This {kind} applies SUID permissions (chmod +s / 4xxx), which grants elevated privileges when executed.",
            )
        )

    # 3. Missing or SKIPped integrity checksums on non-VCS remote downloads (MEDIUM)
    has_remote_url = any(u.startswith(("http://", "https://")) for u in urls)
    if not is_vcs and has_remote_url:
        if kind == "PKGBUILD":
            # Check if sha256sums/sha512sums/b2sums/md5sums contain SKIP for a remote archive
            sums_block = " ".join(re.findall(r"(?:sha256|sha512|sha1|b2|md5)sums(?:_[a-z0-9_]+)?\s*=\s*\([^)]*\)", code, re.S))
            if "'SKIP'" in sums_block or '"SKIP"' in sums_block:
                # Only warn if the remote URL isn't a git+ repo
                if not re.search(r"git\+https?://", code):
                    findings.append(
                        RepoSecurityFinding(
                            level="MEDIUM",
                            code="SCRIPT_SKIP_HASH",
                            title="Checksum Verification Skipped ('SKIP') in PKGBUILD",
                            detail="One or more downloaded files skip SHA256/SHA512 verification ('SKIP'), weakening tamper detection.",
                        )
                    )
        else:
            # Pacstall .pacscript: expects hash= or sha256sums= or sum=
            has_hash = bool(re.search(r"^\s*(?:hash|sha256sums|sha512sums|sum)(?:_[a-z0-9_]+)?\s*=", code, re.M))
            if not has_hash or re.search(r"(?:hash|sha256sums|sum)[^=\n]*=\s*[\"'(]*SKIP", code, re.I):
                findings.append(
                    RepoSecurityFinding(
                        level="MEDIUM",
                        code="PACSTALL_NO_HASH",
                        title="Missing or Skipped Checksum in Pacscript",
                        detail="This Pacstall recipe does not enforce a SHA256 download hash (`hash=` / `sha256sums=`).",
                    )
                )

    # 4. Unencrypted http:// download URLs (LOW)
    http_sources = [
        u for u in urls
        if u.startswith("http://")
        and not any(h in u for h in ("localhost", "127.0.0.1", "schemas.", "www.w3.org", "spdx.org"))
        and re.search(r"\.(?:tar|zip|deb|rpm|appimage|gz|xz|zst|bz2|sh|run|bin)\b", u, re.I)
    ]
    if http_sources:
        findings.append(
            RepoSecurityFinding(
                level="LOW",
                code="SCRIPT_INSECURE_HTTP",
                title=f"Unencrypted HTTP Download in {kind}",
                detail=f"Downloads build artifact over plain http:// ({http_sources[0][:70]}).",
            )
        )

    # 5. Root install hooks note (INFO)
    if kind == "PKGBUILD" and re.search(r"^\s*install\s*=\s*\S+", code, re.M):
        findings.append(
            RepoSecurityFinding(
                level="INFO",
                code="SCRIPT_ROOT_HOOK",
                title="Includes Pacman .install Root Scriptlet",
                detail="This AUR package runs a custom .install script as root during install/upgrade/remove.",
            )
        )
    elif kind == "pacscript" and re.search(r"^\s*(?:pre_install|post_install|pre_upgrade|post_upgrade)\s*\(\)", code, re.M):
        findings.append(
            RepoSecurityFinding(
                level="INFO",
                code="SCRIPT_ROOT_HOOK",
                title="Includes Pacstall Root Install Hook",
                detail="This pacscript defines pre_install()/post_install() shell hooks that execute with root privileges.",
            )
        )

    return findings, meta


# ==============================================================================
# Multi-Repo Security Advisory & Current News Feed Fetchers
# ==============================================================================
def _fetch_rss_or_atom(url: str, source_name: str, limit: int = 20, timeout: int = 8) -> list[dict[str, str]]:
    """Parse standard RSS 2.0, RDF (Debian DSA), or Atom (GitHub/Pacstall) XML feeds."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        xml_txt = resp.read(512 * 1024).decode("utf-8", errors="replace")
    root = ET.fromstring(xml_txt)
    entries: list[dict[str, str]] = []

    # RSS 2.0 or RDF items (namespace-agnostic)
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("item", "entry"):
            title = ""
            link = ""
            date_s = ""
            for ch in elem:
                ctag = ch.tag.split("}")[-1].lower()
                if ctag == "title" and ch.text:
                    title = ch.text.strip()
                elif ctag == "link":
                    href = ch.attrib.get("href", "").strip()
                    if href:
                        link = href
                    elif ch.text and ch.text.strip():
                        link = ch.text.strip()
                elif ctag in ("pubdate", "updated", "published", "date") and ch.text and not date_s:
                    date_s = ch.text.strip()
            if title and link:
                fmt_d, _ = format_last_updated(date_s)
                entries.append(
                    {
                        "title": re.sub(r"\s+", " ", title)[:140],
                        "url": link,
                        "date": fmt_d.split(" ")[0] if fmt_d else date_s[:16],
                        "source": source_name,
                    }
                )
            if len(entries) >= limit:
                break
    return entries


def _cached_feed(cache_key: str, url: str, source_name: str, limit: int = 20) -> list[dict[str, str]]:
    now = int(time.time())
    cache = _load_json_cache(NEWS_CACHE_FILE)
    entry = cache.get(cache_key)
    if isinstance(entry, dict) and (now - int(entry.get("ts") or 0)) < CVE_CACHE_TTL and isinstance(entry.get("items"), list):
        return entry["items"]
    try:
        items = _fetch_rss_or_atom(url, source_name, limit=limit)
        if items:
            cache[cache_key] = {"ts": now, "items": items}
            _save_json_cache(NEWS_CACHE_FILE, cache)
            return items
    except Exception:
        pass
    if isinstance(entry, dict) and isinstance(entry.get("items"), list):
        return entry["items"]
    return []


def _match_feed_for_pkg(feed_items: list[dict[str, str]], pkg_name: str, limit: int = 3) -> list[dict[str, str]]:
    clean = re.sub(r"-(bin|git|appimage|qt|gtk|desktop|deb|rpm)$", "", (pkg_name or "").lower()).strip()
    if len(clean) < 3:
        return []
    hits: list[dict[str, str]] = []
    pat = re.compile(rf"\b{re.escape(clean)}\b", re.I)
    for it in feed_items:
        if pat.search(it.get("title", "")):
            hits.append(it)
            if len(hits) >= limit:
                break
    return hits


def fetch_arch_security_tracker(pkg_name: str) -> tuple[list[CveAdvisory], list[dict[str, str]]]:
    """Query official Arch Linux Security Tracker JSON API for package advisories (AVGs / CVEs)."""
    clean = re.sub(r"-(bin|git|appimage|desktop)$", "", (pkg_name or "").lower().strip())
    if len(clean) < 2:
        return [], []
    now = int(time.time())
    cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
    ckey = f"archsec:{clean}"
    cached = cache.get(ckey)
    data = None
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
        data = cached.get("data")
    else:
        try:
            url = f"https://security.archlinux.org/package/{urllib.parse.quote(clean)}/json"
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            cache[ckey] = {"ts": now, "data": data}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
        except Exception:
            # Cache negative 404 briefly so we don't re-hit for every click
            cache[ckey] = {"ts": now, "data": {}}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
            return [], []

    if not isinstance(data, dict):
        return [], []

    cves: list[CveAdvisory] = []
    notices: list[dict[str, str]] = []
    sev_scores = {"CRITICAL": 9.5, "HIGH": 7.8, "MEDIUM": 5.5, "LOW": 3.1}
    for grp in (data.get("groups") or [])[:5]:
        if not isinstance(grp, dict):
            continue
        status = str(grp.get("status") or "")
        if status.lower() == "fixed":
            continue
        avg_id = str(grp.get("name") or "")
        sev_raw = str(grp.get("severity") or "MEDIUM").upper()
        sc = sev_scores.get(sev_raw, 5.5)
        issues = [str(x) for x in (grp.get("issues") or []) if x]
        issue_lbl = issues[0] if issues else avg_id
        fixed_v = str(grp.get("fixed") or "unfixed")
        url = f"https://security.archlinux.org/{avg_id}" if avg_id else f"https://security.archlinux.org/package/{clean}"
        summ = f"Arch Security {avg_id}: {status or 'Vulnerable'} (fixed in: {fixed_v})"
        cves.append(CveAdvisory(id=issue_lbl, cvss=sc, severity=severity_from_cvss(sc), summary=summ, url=url))
        notices.append(
            {
                "title": f"{avg_id} ({sev_raw} · {status or 'Open'}): {', '.join(issues[:3]) or clean}",
                "url": url,
                "date": "",
                "source": "Arch Security Tracker",
            }
        )
    return cves[:4], notices[:3]


def fetch_fedora_bodhi_advisories(pkg_name: str) -> list[dict[str, str]]:
    """Query Fedora Bodhi for recent security advisories affecting a package."""
    clean = re.sub(r"-(bin|git|appimage)$", "", (pkg_name or "").lower().strip())
    if len(clean) < 2:
        return []
    now = int(time.time())
    cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
    ckey = f"bodhi:{clean}"
    cached = cache.get(ckey)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
        return list(cached.get("items") or [])
    items: list[dict[str, str]] = []
    try:
        url = f"https://bodhi.fedoraproject.org/updates/?packages={urllib.parse.quote(clean)}&type=security&rows_per_page=3"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for upd in (data.get("updates") or [])[:3]:
            if not isinstance(upd, dict):
                continue
            alias = str(upd.get("alias") or "")
            title = str(upd.get("title") or alias)
            sev = str(upd.get("severity") or "security")
            sub = str(upd.get("date_submitted") or "")[:10]
            if alias:
                items.append(
                    {
                        "title": f"{alias} ({sev}): {title[:90]}",
                        "url": f"https://bodhi.fedoraproject.org/updates/{alias}",
                        "date": sub,
                        "source": "Fedora Security Advisory",
                    }
                )
    except Exception:
        pass
    cache[ckey] = {"ts": now, "items": items}
    _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
    return items


def fetch_current_distro_news(source_type: str = "", limit: int = 4) -> list[dict[str, str]]:
    """Return current repo/distro news & advisory headlines (e.g. Arch/AUR News, openSUSE, Pacstall, Ubuntu)."""
    fam = detect_distro_family()
    if source_type == "aur" or (not source_type and fam == "arch") or source_type == "pacman":
        return _cached_feed("arch_news", "https://archlinux.org/feeds/news/", "Arch / AUR News", limit=15)[:limit]
    if source_type == "pacstall":
        ps = _cached_feed("pacstall_releases", "https://github.com/pacstall/pacstall/releases.atom", "Pacstall Releases", limit=10)
        usn = _cached_feed("ubuntu_usn", "https://ubuntu.com/security/notices/rss.xml", "Ubuntu Security Notice", limit=15)
        return (ps[:2] + usn[: max(1, limit - 2)])[:limit]
    if source_type in ("opi", "rpm") or (not source_type and fam == "opensuse"):
        return _cached_feed("opensuse_news", "https://news.opensuse.org/feed.xml", "openSUSE News & Security", limit=15)[:limit]
    if source_type == "apt" or (not source_type and fam == "debian"):
        usn = _cached_feed("ubuntu_usn", "https://ubuntu.com/security/notices/rss.xml", "Ubuntu Security Notice", limit=15)
        return usn[:limit] if usn else _cached_feed("debian_dsa", "https://www.debian.org/security/dsa", "Debian Security Advisory", limit=15)[:limit]
    if source_type in ("portage", "guru") or (not source_type and fam == "gentoo"):
        return _cached_feed("gentoo_glsa", "https://security.gentoo.org/glsa/feed.rss", "Gentoo GLSA", limit=15)[:limit]
    if source_type in ("slackpkg", "sbo") or (not source_type and fam == "slackware"):
        return _cached_feed("slackware_sec", "https://www.slackware.com/security/rss.php", "Slackware Security", limit=15)[:limit]
    return []


def fetch_distro_known_issues(pkg_name: str, source_type: str = "") -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Fetch (package_specific_advisories, current_repo_news_items) for any distro/repo."""
    fam = detect_distro_family()
    eff = source_type or fam
    pkg_hits: list[dict[str, str]] = []
    news: list[dict[str, str]] = []

    if eff in ("aur", "pacman", "arch"):
        arch_feed = _cached_feed("arch_news", "https://archlinux.org/feeds/news/", "Arch / AUR News", limit=20)
        pkg_hits.extend(_match_feed_for_pkg(arch_feed, pkg_name, limit=3))
        news.extend(arch_feed[:4])
    elif eff in ("opi", "rpm", "opensuse"):
        os_feed = _cached_feed("opensuse_news", "https://news.opensuse.org/feed.xml", "openSUSE News & Security", limit=20)
        pkg_hits.extend(_match_feed_for_pkg(os_feed, pkg_name, limit=3))
        news.extend(os_feed[:3])
    elif eff in ("pacstall", "apt", "debian"):
        usn_feed = _cached_feed("ubuntu_usn", "https://ubuntu.com/security/notices/rss.xml", "Ubuntu Security Notice", limit=25)
        dsa_feed = _cached_feed("debian_dsa", "https://www.debian.org/security/dsa", "Debian Security Advisory", limit=25)
        pkg_hits.extend(_match_feed_for_pkg(usn_feed, pkg_name, limit=2))
        pkg_hits.extend(_match_feed_for_pkg(dsa_feed, pkg_name, limit=2))
        if eff == "pacstall":
            ps_feed = _cached_feed("pacstall_releases", "https://github.com/pacstall/pacstall/releases.atom", "Pacstall Releases", limit=10)
            pkg_hits.extend(_match_feed_for_pkg(ps_feed, pkg_name, limit=2))
            news.extend(ps_feed[:2])
        news.extend(usn_feed[:2])
    elif eff in ("dnf", "copr", "fedora"):
        pkg_hits.extend(fetch_fedora_bodhi_advisories(pkg_name))
    elif eff in ("portage", "guru", "gentoo"):
        glsa = _cached_feed("gentoo_glsa", "https://security.gentoo.org/glsa/feed.rss", "Gentoo GLSA", limit=25)
        pkg_hits.extend(_match_feed_for_pkg(glsa, pkg_name, limit=3))
        news.extend(glsa[:3])
    elif eff in ("slackpkg", "sbo", "slackware"):
        ssec = _cached_feed("slackware_sec", "https://www.slackware.com/security/rss.php", "Slackware Security", limit=25)
        pkg_hits.extend(_match_feed_for_pkg(ssec, pkg_name, limit=3))
        news.extend(ssec[:3])

    return pkg_hits[:4], news[:4]


# ==============================================================================
# Community Repo Deep Security Auditors: AUR, OPI & Pacstall
# ==============================================================================
def audit_aur_package(item: AppItem, aur_info_override: dict | None = None, pkgbuild_override: str | None = None) -> dict[str, Any]:
    """Deep security & provenance check for an AUR package (RPC v5 + PKGBUILD + Arch Security Tracker)."""
    pkg = (item.install_ref or item.name).strip()
    out: dict[str, Any] = {
        "findings": [],
        "cves": [],
        "known_issues": [],
        "last_updated": item.last_updated,
        "last_updated_days": -1,
        "repo_maintainer": item.repo_maintainer or item.developer,
        "upstream_author": item.upstream_author,
        "source_urls": [],
    }
    now = int(time.time())
    info: dict[str, Any] | None = aur_info_override

    if info is None:
        cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
        ckey = f"aur_info:{pkg}"
        cached = cache.get(ckey)
        if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL and isinstance(cached.get("data"), dict):
            info = cached["data"]
        else:
            try:
                url = f"https://aur.archlinux.org/rpc/v5/info?arg[]={urllib.parse.quote(pkg)}"
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                res = payload.get("results") or []
                if res and isinstance(res[0], dict):
                    info = res[0]
                    cache[ckey] = {"ts": now, "data": info}
                    _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
            except Exception:
                info = {}

    if isinstance(info, dict) and info:
        maint = str(info.get("Maintainer") or "").strip()
        submitter = str(info.get("Submitter") or "").strip()
        last_mod = int(info.get("LastModified") or 0)
        first_sub = int(info.get("FirstSubmitted") or 0)
        ood_ts = int(info.get("OutOfDate") or 0)
        votes = int(info.get("NumVotes") or 0)
        upstream_url = str(info.get("URL") or "").strip()
        pkgbase = str(info.get("PackageBase") or pkg).strip()

        out["repo_maintainer"] = maint  # empty string means orphaned!
        if upstream_url:
            out["source_urls"].append(upstream_url)
            if not out["upstream_author"]:
                out["upstream_author"] = extract_upstream_owner_from_url(upstream_url)
        if last_mod > 0:
            lu_str, lu_days = format_last_updated(last_mod, now_ts=now)
            out["last_updated"] = lu_str
            out["last_updated_days"] = lu_days
            out["last_updated_ts"] = last_mod
            if lu_days >= 540:
                out["findings"].append(
                    RepoSecurityFinding(
                        level="MEDIUM" if lu_days >= 1095 else "LOW",
                        code="AUR_STALE",
                        title=f"Stale AUR Package (Last Updated {lu_str})",
                        detail="This AUR recipe has not been updated in over 18 months — check if upstream has moved or fixed vulnerabilities.",
                        url=f"https://aur.archlinux.org/packages/{pkg}",
                    )
                )
        if ood_ts > 0:
            ood_str, _ = format_last_updated(ood_ts, now_ts=now)
            out["findings"].append(
                RepoSecurityFinding(
                    level="MEDIUM",
                    code="AUR_OUT_OF_DATE",
                    title=f"Flagged Out-of-Date on AUR ({ood_str})",
                    detail="AUR community members flagged this package out-of-date; it may lack upstream bug or security fixes.",
                    url=f"https://aur.archlinux.org/packages/{pkg}",
                )
            )
        if submitter and maint and submitter.lower() != maint.lower():
            out["findings"].append(
                RepoSecurityFinding(
                    level="INFO",
                    code="AUR_OWNER_TRANSFER",
                    title=f"AUR Maintainer Changed ({submitter} → {maint})",
                    detail=f"Originally submitted by '{submitter}', now maintained by '{maint}'. Ownership transfers on AUR warrant checking recent PKGBUILD commits.",
                    url=f"https://aur.archlinux.org/cgit/aur.git/log/?h={urllib.parse.quote(pkgbase)}",
                )
            )
        if first_sub > 0:
            sub_age_days = max(0, int((now - first_sub) // 86400))
            if sub_age_days <= 14 and votes < 5:
                out["findings"].append(
                    RepoSecurityFinding(
                        level="MEDIUM",
                        code="AUR_VERY_NEW",
                        title=f"Brand-New AUR Submission ({sub_age_days}d old, {votes} votes)",
                        detail="Newly submitted AUR packages with minimal community review carry higher supply-chain risk — inspect the PKGBUILD first.",
                        url=f"https://aur.archlinux.org/cgit/aur.git/tree/PKGBUILD?h={urllib.parse.quote(pkgbase)}",
                    )
                )
        elif votes < 3:
            out["findings"].append(
                RepoSecurityFinding(
                    level="LOW",
                    code="AUR_LOW_VOTES",
                    title=f"Low Community Audit ({votes} AUR vote{'s' if votes != 1 else ''})",
                    detail="Few AUR users have voted for this package — verify the PKGBUILD source URLs before building.",
                    url=f"https://aur.archlinux.org/packages/{pkg}",
                )
            )

        # Static PKGBUILD security scan
        pb_txt = pkgbuild_override
        if pb_txt is None and pkgbase:
            cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
            pb_key = f"aur_pb:{pkgbase}"
            pb_cached = cache.get(pb_key)
            if isinstance(pb_cached, dict) and (now - int(pb_cached.get("ts") or 0)) < CVE_CACHE_TTL:
                pb_txt = str(pb_cached.get("text") or "")
            else:
                try:
                    pb_url = f"https://aur.archlinux.org/cgit/aur.git/plain/PKGBUILD?h={urllib.parse.quote(pkgbase)}"
                    req = urllib.request.Request(pb_url, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req, timeout=7) as resp:
                        pb_txt = resp.read(65536).decode("utf-8", errors="replace")
                    cache[pb_key] = {"ts": now, "text": pb_txt[:24000]}
                    _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
                except Exception:
                    pb_txt = ""
        if pb_txt:
            pb_findings, pb_meta = audit_build_script(pb_txt, kind="PKGBUILD", pkg_name=pkg)
            pb_view_url = f"https://aur.archlinux.org/cgit/aur.git/tree/PKGBUILD?h={urllib.parse.quote(pkgbase)}"
            for f in pb_findings:
                if not f.url:
                    f.url = pb_view_url
            out["findings"].extend(pb_findings)
            out["source_urls"].extend(pb_meta.get("source_urls") or [])
            if not out["upstream_author"] and pb_meta.get("url"):
                out["upstream_author"] = extract_upstream_owner_from_url(pb_meta["url"])

    # Also query Arch Security Tracker when live (skip if override unit test)
    if aur_info_override is None:
        arch_cves, arch_notices = fetch_arch_security_tracker(pkg)
        out["cves"].extend(arch_cves)
        out["known_issues"].extend(arch_notices)

    return out


def audit_opi_package(item: AppItem, obs_meta_xml_override: str | None = None) -> dict[str, Any]:
    """Security & provenance audit for openSUSE OPI / OBS third-party community packages."""
    pkg = (item.install_ref or item.name).strip()
    obs_proj = str(item.extra.get("obs_project") or item.repo_or_remote or "").strip()
    opi_kind = str(item.extra.get("opi_kind") or ("plugin" if obs_proj.lower() == "opi plugin" else "obs"))

    out: dict[str, Any] = {
        "findings": [],
        "last_updated": item.last_updated,
        "last_updated_days": -1,
        "repo_maintainer": item.repo_maintainer or "",
        "upstream_author": item.upstream_author or "",
        "source_urls": [],
    }

    if opi_kind == "plugin" and pkg.lower() in _OPI_PLUGIN_VENDORS:
        v_name, v_dom = _OPI_PLUGIN_VENDORS[pkg.lower()]
        out["repo_maintainer"] = v_name
        out["upstream_author"] = v_dom
        if pkg.lower() in ("codecs", "packman"):
            out["findings"].append(
                RepoSecurityFinding(
                    level="LOW",
                    code="OPI_PACKMAN_REPO",
                    title="Third-Party Packman Repository (OPI Plugin)",
                    detail="Packman is a trusted community multimedia repository, but it is external to openSUSE Factory and can occasionally have transient dependency mismatches during Tumbleweed snapshots.",
                    url="https://packman.links2linux.org/",
                )
            )
        else:
            out["findings"].append(
                RepoSecurityFinding(
                    level="INFO",
                    code="OPI_VENDOR_PLUGIN",
                    title=f"OPI Third-Party Vendor Repository ({v_name})",
                    detail=f"Adds an external signed repository hosted by {v_name} ({v_dom}). External repos are not audited by openSUSE/ImagineOS.",
                    url=f"https://{v_dom}",
                )
            )
        return out

    # OBS community repository tier analysis
    if obs_proj.startswith("home:"):
        parts = obs_proj.split(":")
        obs_user = parts[1] if len(parts) >= 2 else obs_proj
        out["repo_maintainer"] = f"{obs_user} (OBS {obs_proj})"
        out["findings"].append(
            RepoSecurityFinding(
                level="HIGH",
                code="OPI_HOME_PROJECT",
                title=f"Personal OBS Home Repository ({obs_proj})",
                detail=(
                    f"Built in individual user '{obs_user}'s personal Open Build Service home repo. "
                    "Personal home:* projects receive ZERO openSUSE security review and may overwrite core system libraries."
                ),
                url=f"https://build.opensuse.org/project/show/{urllib.parse.quote(obs_proj)}",
            )
        )
    elif obs_proj and not obs_proj.startswith(("openSUSE:Factory", "openSUSE:Tumbleweed", "openSUSE:Leap", "ImagineOS")):
        out["repo_maintainer"] = f"OBS Project {obs_proj}"
        out["findings"].append(
            RepoSecurityFinding(
                level="MEDIUM",
                code="OPI_DEVEL_PROJECT",
                title=f"Unsupported OBS Community Project ({obs_proj})",
                detail=f"Third-party OBS development project '{obs_proj}' is outside official openSUSE QA and can introduce ABI or dependency conflicts.",
                url=f"https://build.opensuse.org/project/show/{urllib.parse.quote(obs_proj)}",
            )
        )

    # Fetch public OBS package _meta XML (maintainers & upstream URL)
    xml_txt = obs_meta_xml_override
    if xml_txt is None and obs_proj and obs_proj.lower() != "opi plugin":
        now = int(time.time())
        cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
        ckey = f"obs_meta:{obs_proj}:{pkg}"
        cached = cache.get(ckey)
        if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
            xml_txt = str(cached.get("xml") or "")
        else:
            try:
                url = f"https://api.opensuse.org/public/source/{urllib.parse.quote(obs_proj)}/{urllib.parse.quote(pkg)}/_meta"
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=7) as resp:
                    xml_txt = resp.read(32768).decode("utf-8", errors="replace")
            except Exception:
                xml_txt = ""
            cache[ckey] = {"ts": now, "xml": xml_txt}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)

    if xml_txt:
        try:
            root = ET.fromstring(xml_txt)
            maintainers = [
                p.attrib.get("userid", "").strip()
                for p in root.findall(".//person")
                if p.attrib.get("role") == "maintainer" and p.attrib.get("userid")
            ]
            if maintainers:
                out["repo_maintainer"] = f"{', '.join(maintainers[:3])} (OBS {obs_proj})" if obs_proj else ", ".join(maintainers[:3])
            u_node = root.find(".//url")
            if u_node is not None and u_node.text and u_node.text.strip():
                u_txt = u_node.text.strip()
                out["source_urls"].append(u_txt)
                out["upstream_author"] = extract_upstream_owner_from_url(u_txt)
        except Exception:
            pass

    return out


def audit_pacstall_package(
    item: AppItem,
    pacscript_override: str | None = None,
    commit_date_override: str | None = None,
) -> dict[str, Any]:
    """Deep security & provenance audit for Pacstall packages via raw .pacscript inspection."""
    pkg = (item.install_ref or item.name).strip()
    out: dict[str, Any] = {
        "findings": [],
        "last_updated": item.last_updated,
        "last_updated_days": -1,
        "repo_maintainer": item.repo_maintainer or "",
        "upstream_author": item.upstream_author or "",
        "source_urls": [],
        "pkgver": "",
        "repology": "",
    }
    now = int(time.time())
    raw_url = f"https://raw.githubusercontent.com/pacstall/pacstall-programs/master/packages/{urllib.parse.quote(pkg)}/{urllib.parse.quote(pkg)}.pacscript"
    web_url = f"https://github.com/pacstall/pacstall-programs/blob/master/packages/{urllib.parse.quote(pkg)}/{urllib.parse.quote(pkg)}.pacscript"

    ps_txt = pacscript_override
    if ps_txt is None:
        cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
        ckey = f"pacscript:{pkg}"
        cached = cache.get(ckey)
        if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
            ps_txt = str(cached.get("text") or "")
        else:
            try:
                req = urllib.request.Request(raw_url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    ps_txt = resp.read(65536).decode("utf-8", errors="replace")
            except Exception:
                ps_txt = ""
            cache[ckey] = {"ts": now, "text": ps_txt[:24000]}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)

    if ps_txt:
        ps_findings, ps_meta = audit_build_script(ps_txt, kind="pacscript", pkg_name=pkg)
        for f in ps_findings:
            if not f.url:
                f.url = web_url
        out["findings"].extend(ps_findings)
        out["source_urls"].extend(ps_meta.get("source_urls") or [])
        if ps_meta.get("maintainer"):
            out["repo_maintainer"] = ps_meta["maintainer"]
        if ps_meta.get("pkgver"):
            out["pkgver"] = ps_meta["pkgver"]
        if ps_meta.get("repology"):
            out["repology"] = ps_meta["repology"]
        hp = ps_meta.get("homepage") or ps_meta.get("url") or ""
        if hp:
            out["source_urls"].insert(0, hp)
            out["upstream_author"] = extract_upstream_owner_from_url(hp)
    else:
        out["findings"].append(
            RepoSecurityFinding(
                level="LOW",
                code="PACSTALL_UNVERIFIED_RECIPE",
                title="Pacstall Community Recipe (Could Not Fetch .pacscript)",
                detail="Pacstall executes community bash build scripts — inspect the recipe via `pacstall -I` before installing.",
                url=f"https://pacstall.dev/packages/{pkg}",
            )
        )

    # Fetch last commit date for this .pacscript (cached 6h, graceful fallback on rate limit)
    cdate = commit_date_override
    if cdate is None and pacscript_override is None:
        cache = _load_json_cache(REPO_AUDIT_CACHE_FILE)
        dkey = f"pacscript_date:{pkg}"
        dcached = cache.get(dkey)
        if isinstance(dcached, dict) and (now - int(dcached.get("ts") or 0)) < CVE_CACHE_TTL:
            cdate = str(dcached.get("date") or "")
        else:
            try:
                api_url = (
                    "https://api.github.com/repos/pacstall/pacstall-programs/commits"
                    f"?path=packages/{urllib.parse.quote(pkg)}/{urllib.parse.quote(pkg)}.pacscript&per_page=1"
                )
                req = urllib.request.Request(api_url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    commits = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(commits, list) and commits:
                    cdate = str(((commits[0].get("commit") or {}).get("committer") or {}).get("date") or "")
            except Exception:
                cdate = ""
            cache[dkey] = {"ts": now, "date": cdate}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)

    if cdate:
        lu_str, lu_days = format_last_updated(cdate, now_ts=now)
        if lu_str:
            out["last_updated"] = lu_str
            out["last_updated_days"] = lu_days
            if lu_days >= 540:
                out["findings"].append(
                    RepoSecurityFinding(
                        level="LOW",
                        code="PACSTALL_STALE",
                        title=f"Stale Pacstall Recipe (Last Updated {lu_str})",
                        detail="This pacscript hasn't been updated in over 18 months — check whether upstream released newer security updates.",
                        url=web_url,
                    )
                )

    return out


# ==============================================================================
# Unified Security Report Builder (OSV.dev + Repo Advisories + Provenance)
# ==============================================================================
def fetch_security_report(
    pkg_name: str,
    version: str = "",
    use_cache: bool = True,
    source_type: str = "",
) -> SecurityReport:
    """Query OSV.dev + repo advisories & news for a package & return CVSS scores + guidance."""
    clean_pkg = re.sub(r"-(bin|git|appimage|desktop|deb|rpm)$", "", pkg_name.lower().strip())
    clean_ver = _clean_version_for_osv(version)
    if not clean_pkg or len(clean_pkg) < 2:
        return SecurityReport(package=pkg_name, version=version, source_type=source_type, checked=False)

    cache_key = f"{source_type or 'any'}:{clean_pkg}@{clean_ver or 'any'}"
    now = int(time.time())
    cache = _load_json_cache(CVE_CACHE_FILE) if use_cache else {}
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL:
        cves = [CveAdvisory(**c) for c in (cached.get("cves") or [])]
        return SecurityReport(
            package=pkg_name,
            version=version,
            source_type=source_type,
            max_cvss=float(cached.get("max_cvss") or 0.0),
            severity=str(cached.get("severity") or "NONE"),
            urgency_title=str(cached.get("urgency_title") or "No Known Open CVEs"),
            urgency_guidance=str(cached.get("urgency_guidance") or ""),
            cves=cves,
            known_issues=list(cached.get("known_issues") or []),
            repo_news=list(cached.get("repo_news") or []),
            checked=True,
        )

    vulns_raw: list[dict] = []
    ecosystems = _osv_ecosystems_for_system(source_type)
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

    # Also merge Arch Security Tracker for native pacman packages
    known_issues, repo_news = fetch_distro_known_issues(clean_pkg, source_type=source_type)
    if source_type == "pacman" or (not source_type and detect_distro_family() == "arch"):
        arch_cves, arch_notices = fetch_arch_security_tracker(clean_pkg)
        for ac in arch_cves:
            if ac.id not in seen_ids:
                seen_ids.add(ac.id)
                advisories.append(ac)
        for an in arch_notices:
            if an not in known_issues:
                known_issues.insert(0, an)

    advisories.sort(key=lambda c: (-c.cvss, c.id))
    top_cves = advisories[:5]
    max_cvss = top_cves[0].cvss if top_cves else 0.0
    max_sev = top_cves[0].severity if top_cves else "NONE"
    u_title, u_guide = urgency_guidance_for_severity(max_sev, max_cvss, len(advisories))

    report = SecurityReport(
        package=pkg_name,
        version=version,
        source_type=source_type,
        max_cvss=max_cvss,
        severity=max_sev,
        urgency_title=u_title,
        urgency_guidance=u_guide,
        cves=top_cves,
        known_issues=known_issues[:4],
        repo_news=repo_news[:4],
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
            "known_issues": known_issues[:4],
            "repo_news": repo_news[:4],
        }
        _save_json_cache(CVE_CACHE_FILE, cache)
    return report


def _compute_trust_tier(report: SecurityReport) -> str:
    levels = {f.level for f in report.repo_findings}
    if report.severity == "CRITICAL" or "CRITICAL" in levels:
        return "high_risk"
    if report.severity == "HIGH" or "HIGH" in levels or report.ownership_status == "orphaned":
        return "caution"
    if report.ownership_status == "verified_upstream" and report.severity in ("NONE", "LOW"):
        return "verified"
    if report.ownership_status == "distro_maintained" and report.severity in ("NONE", "LOW"):
        return "official"
    if report.ownership_status == "different_owner" or "MEDIUM" in levels:
        return "community"
    return "standard"


def fetch_security_for_item(item: AppItem) -> SecurityReport:
    """Run full CVE + Repo Security Audit (AUR/OPI/Pacstall) + Ownership + Last-Updated + News."""
    stype = item.source_type
    pkg = item.install_ref if stype in ("rpm", "pacman", "apt", "dnf", "aur", "pacstall", "slackpkg", "opi") else item.name
    if "/" in pkg:
        pkg = pkg.rsplit("/", 1)[-1]

    # 1. Run community-repo specific audit FIRST so we have exact version/repology/maintainer/last_updated
    audit: dict[str, Any] = {}
    if stype == "aur":
        audit = audit_aur_package(item)
    elif stype == "opi":
        audit = audit_opi_package(item)
    elif stype == "pacstall":
        audit = audit_pacstall_package(item)

    ver_for_osv = audit.get("pkgver") or item.version
    pkg_for_osv = audit.get("repology") or pkg
    report = fetch_security_report(pkg_for_osv, ver_for_osv, source_type=stype)
    report.package = pkg
    report.version = ver_for_osv or item.version
    report.source_type = stype

    # Merge audit CVEs, notices, and findings
    seen_cve = {c.id for c in report.cves}
    for ac in audit.get("cves") or []:
        if ac.id not in seen_cve:
            seen_cve.add(ac.id)
            report.cves.append(ac)
    if report.cves:
        report.cves.sort(key=lambda c: (-c.cvss, c.id))
        report.cves = report.cves[:5]
        report.max_cvss = report.cves[0].cvss
        report.severity = report.cves[0].severity
        report.urgency_title, report.urgency_guidance = urgency_guidance_for_severity(
            report.severity, report.max_cvss, len(report.cves)
        )

    for ki in audit.get("known_issues") or []:
        if ki not in report.known_issues:
            report.known_issues.insert(0, ki)
    report.known_issues = report.known_issues[:4]

    report.repo_findings.extend(audit.get("findings") or [])

    # 2. Resolve Last Updated across ALL repos
    raw_lu = (
        audit.get("last_updated")
        or item.last_updated
        or item.extra.get("last_updated_ts")
        or item.extra.get("build_date")
        or item.extra.get("published_at")
    )
    if raw_lu:
        lu_str, lu_days = format_last_updated(raw_lu)
        if lu_str:
            report.last_updated = lu_str
            report.last_updated_days = lu_days
        elif isinstance(raw_lu, str):
            report.last_updated = raw_lu

    # 3. Universal Owner / Maintainer vs Upstream Author comparison
    repo_maint = (
        audit.get("repo_maintainer")
        if stype == "aur" and "repo_maintainer" in audit
        else (audit.get("repo_maintainer") or item.repo_maintainer or (item.developer if stype in ("aur", "pacstall", "opi") else ""))
    )
    upstream_auth = (
        audit.get("upstream_author")
        or item.upstream_author
        or (item.developer if stype not in ("aur", "pacstall", "opi") else "")
    )
    src_urls = list(audit.get("source_urls") or [])
    if item.extra.get("upstream_homepage"):
        src_urls.insert(0, str(item.extra["upstream_homepage"]))
    if item.homepage_url:
        src_urls.append(item.homepage_url)

    own_status, own_mismatch, own_note, res_maint, res_up, own_findings = assess_package_ownership(
        source_type=stype,
        repo_maintainer=repo_maint,
        upstream_author=upstream_auth,
        homepage_url=str(item.extra.get("upstream_homepage") or item.homepage_url or ""),
        repo_or_remote=item.repo_or_remote,
        verified=item.verified,
        pkg_name=pkg,
        source_urls=src_urls,
    )
    report.ownership_status = own_status
    report.ownership_note = own_note
    report.repo_maintainer = res_maint
    report.upstream_author = res_up

    # Avoid duplicate finding codes
    existing_codes = {f.code for f in report.repo_findings}
    for f in own_findings:
        if f.code not in existing_codes:
            report.repo_findings.append(f)
            existing_codes.add(f.code)

    # Sort findings by severity (CRITICAL -> HIGH -> MEDIUM -> LOW -> INFO)
    lvl_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    report.repo_findings.sort(key=lambda f: lvl_order.get(f.level, 9))

    # Reflect critical/high community-repo script findings in urgency banner if no CVEs matched
    if report.severity == "NONE" and report.repo_findings:
        top_f = report.repo_findings[0]
        if top_f.level == "CRITICAL":
            report.severity = "CRITICAL"
            report.urgency_title = f"CRITICAL Security Warning — {top_f.title}"
            report.urgency_guidance = top_f.detail
        elif top_f.level == "HIGH":
            report.severity = "HIGH"
            report.urgency_title = f"HIGH Caution — {top_f.title}"
            report.urgency_guidance = top_f.detail
        elif top_f.level == "MEDIUM":
            report.severity = "MEDIUM"
            report.urgency_title = f"Caution — {top_f.title}"
            report.urgency_guidance = top_f.detail

    report.trust_tier = _compute_trust_tier(report)

    # Sync normalized metadata back onto the AppItem so UI tiles, header, and TUI show it everywhere!
    if report.last_updated:
        item.last_updated = report.last_updated
    if report.repo_maintainer:
        item.repo_maintainer = report.repo_maintainer
    if report.upstream_author:
        item.upstream_author = report.upstream_author
    item.owner_mismatch = own_mismatch
    if audit.get("pkgver") and item.version in ("", "Latest", "Pacstall"):
        item.version = audit["pkgver"]

    return report


# ==============================================================================
# Installed-System Security Advisories Scanner (Apps + Distro / Base Distro)
# ==============================================================================
@dataclass
class InstalledAdvisory:
    package: str
    display_name: str
    source_type: str  # pacman | aur | rpm | apt | dnf | flatpak | appimage | portage | slackpkg
    installed_version: str
    fixed_version: str = ""
    available_update: str = ""
    update_required: bool = True
    max_cvss: float = 0.0
    severity: str = "MEDIUM"  # CRITICAL | HIGH | MEDIUM | LOW
    cve_ids: list[str] = field(default_factory=list)
    summary: str = ""
    advisory_source: str = ""
    url: str = ""
    install_ref: str = ""


@dataclass
class DistroSecurityAdvisory:
    id: str
    distro_label: str
    severity: str  # CRITICAL | HIGH | MEDIUM | LOW | INFO
    title: str
    matched_installed_pkgs: list[str] = field(default_factory=list)
    fixed_version: str = ""
    date: str = ""
    url: str = ""
    source: str = ""


@dataclass
class SystemSecurityAudit:
    distro_name: str
    base_distro: str
    scanned_packages: int = 0
    installed_advisories: list[InstalledAdvisory] = field(default_factory=list)
    distro_advisories: list[DistroSecurityAdvisory] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0})
    scanned_at: str = ""


_SEV_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4, "NONE": 5}
_SEV_DEFAULT_CVSS = {"CRITICAL": 9.5, "HIGH": 7.8, "MEDIUM": 5.5, "LOW": 3.1, "INFO": 0.0}


def _compare_pkg_versions(v1: str, v2: str) -> int:
    """Return -1 if v1 < v2, 0 if equal, 1 if v1 > v2 (uses vercmp on Arch if available)."""
    a, b = (v1 or "").strip(), (v2 or "").strip()
    if a == b:
        return 0
    if not a:
        return -1
    if not b:
        return 1
    if shutil.which("vercmp"):
        try:
            r = subprocess.run(["vercmp", a, b], capture_output=True, text=True, timeout=2)
            if r.returncode == 0:
                val = int(r.stdout.strip())
                return -1 if val < 0 else (1 if val > 0 else 0)
        except Exception:
            pass

    def _toks(s: str) -> list[tuple[int, Any]]:
        out = []
        for part in re.findall(r"\d+|[a-zA-Z]+", s):
            if part.isdigit():
                out.append((0, int(part)))
            else:
                out.append((1, part.lower()))
        return out

    ta, tb = _toks(a), _toks(b)
    if ta < tb:
        return -1
    if ta > tb:
        return 1
    return 0


def collect_installed_packages_snapshot() -> list[dict[str, str]]:
    """Fast local snapshot of installed native, AUR, Flatpak & tracked AppImage apps."""
    fam = detect_distro_family()
    pkgs: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, ver: str, stype: str, display: str = "", ref: str = "") -> None:
        n = (name or "").strip()
        if not n:
            return
        key = (stype, n.lower())
        if key in seen:
            return
        seen.add(key)
        pkgs.append(
            {
                "name": n,
                "display_name": display or n,
                "version": (ver or "").strip(),
                "source_type": stype,
                "install_ref": ref or n,
            }
        )

    if fam == "arch" and shutil.which("pacman"):
        foreign: set[str] = set()
        try:
            rf = subprocess.run(["pacman", "-Qmq"], capture_output=True, text=True, timeout=8)
            foreign = {ln.strip().lower() for ln in rf.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        try:
            r = subprocess.run(["pacman", "-Q"], capture_output=True, text=True, timeout=10)
            for ln in r.stdout.splitlines():
                parts = ln.split()
                if len(parts) >= 2:
                    nm, ver = parts[0], parts[1]
                    _add(nm, ver, "aur" if nm.lower() in foreign else "pacman")
        except Exception:
            pass
    elif fam in ("opensuse", "fedora") and shutil.which("rpm"):
        stype = "rpm" if fam == "opensuse" else "dnf"
        try:
            r = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\n"], capture_output=True, text=True, timeout=12)
            for ln in r.stdout.splitlines():
                if "\t" in ln:
                    nm, ver = ln.split("\t", 1)
                    _add(nm, ver, stype)
        except Exception:
            pass
    elif fam == "debian" and shutil.which("dpkg-query"):
        try:
            r = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${Version}\n"], capture_output=True, text=True, timeout=12)
            for ln in r.stdout.splitlines():
                if "\t" in ln:
                    nm, ver = ln.split("\t", 1)
                    _add(nm, ver, "apt")
        except Exception:
            pass
    elif fam == "gentoo" and Path("/var/db/pkg").is_dir():
        for cat in Path("/var/db/pkg").iterdir():
            if not cat.is_dir():
                continue
            for pdir in cat.iterdir():
                if not pdir.is_dir():
                    continue
                m = re.match(r"^(.+?)-(\d.*)$", pdir.name)
                if m:
                    _add(m.group(1), m.group(2), "portage", ref=f"{cat.name}/{m.group(1)}")
    elif fam == "slackware" and Path("/var/log/packages").is_dir():
        for pf in Path("/var/log/packages").iterdir():
            parts = pf.name.rsplit("-", 3)
            if len(parts) == 4:
                _add(parts[0], parts[1], "slackpkg")

    # Installed Flatpaks
    if shutil.which("flatpak"):
        try:
            r = subprocess.run(
                ["flatpak", "list", "--app", "--columns=application,version,name"],
                capture_output=True, text=True, timeout=10,
            )
            for ln in r.stdout.splitlines():
                parts = ln.split("\t")
                if parts and parts[0].strip():
                    aid = parts[0].strip()
                    ver = parts[1].strip() if len(parts) > 1 else ""
                    disp = parts[2].strip() if len(parts) > 2 else aid.rsplit(".", 1)[-1]
                    short_n = aid.rsplit(".", 1)[-1].lower()
                    _add(short_n, ver, "flatpak", display=disp, ref=aid)
        except Exception:
            pass

    # Tracked AppImages
    try:
        if APPIMAGE_REGISTRY.is_file():
            reg = json.loads(APPIMAGE_REGISTRY.read_text(encoding="utf-8"))
            for slug, info in (reg.get("apps") or {}).items():
                if isinstance(info, dict):
                    _add(
                        slug,
                        str(info.get("installed_version") or info.get("version") or ""),
                        "appimage",
                        display=str(info.get("name") or slug),
                        ref=slug,
                    )
    except Exception:
        pass

    return pkgs


def _fetch_arch_all_advisories(use_cache: bool = True) -> list[dict]:
    """Fetch Arch Security Tracker active advisory groups (single cached JSON)."""
    now = int(time.time())
    cache = _load_json_cache(REPO_AUDIT_CACHE_FILE) if use_cache else {}
    ckey = "arch_sec_all"
    cached = cache.get(ckey)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL and isinstance(cached.get("groups"), list):
        return cached["groups"]
    try:
        req = urllib.request.Request(
            "https://security.archlinux.org/issues/all.json",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
        if isinstance(raw, list):
            # Keep only non-fixed OR recent 2025/2026 groups to keep cache compact and fast
            kept = [
                g for g in raw
                if isinstance(g, dict) and (
                    str(g.get("status") or "").lower() != "fixed"
                    or any(str(i).startswith(("CVE-2025-", "CVE-2026-", "CVE-2027-")) for i in (g.get("issues") or []))
                )
            ][:600]
            cache[ckey] = {"ts": now, "groups": kept}
            _save_json_cache(REPO_AUDIT_CACHE_FILE, cache)
            return kept
    except Exception:
        pass
    if isinstance(cached, dict) and isinstance(cached.get("groups"), list):
        return cached["groups"]
    return []


def _fetch_osv_vuln_detail(vid: str) -> dict | None:
    if not vid:
        return None
    now = int(time.time())
    cache = _load_json_cache(CVE_CACHE_FILE)
    ckey = f"vuln:{vid}"
    cached = cache.get(ckey)
    if isinstance(cached, dict) and (now - int(cached.get("ts") or 0)) < CVE_CACHE_TTL and isinstance(cached.get("data"), dict):
        return cached["data"]
    try:
        req = urllib.request.Request(
            f"https://api.osv.dev/v1/vulns/{urllib.parse.quote(vid)}",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read(256 * 1024).decode("utf-8", errors="replace"))
        if isinstance(data, dict):
            compact = {
                "id": data.get("id"),
                "aliases": data.get("aliases") or [],
                "summary": (data.get("summary") or data.get("details") or "")[:240],
                "severity": data.get("severity") or [],
                "database_specific": data.get("database_specific") or {},
                "references": (data.get("references") or [])[:4],
            }
            cache[ckey] = {"ts": now, "data": compact}
            _save_json_cache(CVE_CACHE_FILE, cache)
            return compact
    except Exception:
        pass
    return None


def _scan_osv_batch(
    pkg_records: list[dict[str, str]],
    ecosystem: str,
    max_queries: int = 220,
) -> dict[str, list[CveAdvisory]]:
    """Query OSV.dev /v1/querybatch in 1 HTTP call for up to 220 installed packages."""
    queries = []
    idx_to_pkg: list[dict[str, str]] = []
    for rec in pkg_records:
        clean_p = re.sub(r"-(bin|git|appimage|desktop|deb|rpm)$", "", rec["name"].lower().strip())
        clean_v = _clean_version_for_osv(rec.get("version", ""))
        if not clean_p or len(clean_p) < 2 or not clean_v:
            continue
        queries.append({"version": clean_v, "package": {"name": clean_p, "ecosystem": ecosystem}})
        idx_to_pkg.append(rec)
        if len(queries) >= max_queries:
            break
    if not queries:
        return {}

    try:
        req = urllib.request.Request(
            "https://api.osv.dev/v1/querybatch",
            data=json.dumps({"queries": queries}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=14) as resp:
            resp_data = json.loads(resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace"))
    except Exception:
        return {}

    results = resp_data.get("results") or [] if isinstance(resp_data, dict) else []
    hits_by_pkg: dict[str, list[str]] = {}
    unique_vids: list[str] = []
    seen_vids: set[str] = set()
    for rec, res in zip(idx_to_pkg, results):
        vulns = res.get("vulns") or [] if isinstance(res, dict) else []
        if not vulns:
            continue
        vids = []
        for v in vulns[:4]:
            vid = str(v.get("id") or "")
            if vid:
                vids.append(vid)
                if vid not in seen_vids and len(unique_vids) < 40:
                    seen_vids.add(vid)
                    unique_vids.append(vid)
        if vids:
            hits_by_pkg[rec["name"].lower()] = vids

    # Fetch compact vuln details for matched IDs (cached 6h)
    details_map: dict[str, dict] = {}
    for vid in unique_vids:
        det = _fetch_osv_vuln_detail(vid)
        if det:
            details_map[vid] = det

    out: dict[str, list[CveAdvisory]] = {}
    for pkg_k, vids in hits_by_pkg.items():
        advs: list[CveAdvisory] = []
        seen_disp: set[str] = set()
        for vid in vids:
            v = details_map.get(vid) or {"id": vid}
            aliases = [str(a) for a in (v.get("aliases") or []) if str(a).startswith("CVE-")]
            disp_id = aliases[0] if aliases else vid
            if disp_id in seen_disp:
                continue
            seen_disp.add(disp_id)
            cvss, sev = _score_from_vuln(v)
            summ = str(v.get("summary") or "Security vulnerability advisory").strip().splitlines()[0][:150]
            url = f"https://osv.dev/vulnerability/{vid}"
            for ref in v.get("references") or []:
                if isinstance(ref, dict) and ref.get("type") == "ADVISORY" and ref.get("url"):
                    url = str(ref["url"])
                    break
            advs.append(CveAdvisory(id=disp_id, cvss=cvss, severity=sev, summary=summ, url=url))
        if advs:
            advs.sort(key=lambda c: (-c.cvss, c.id))
            out[pkg_k] = advs
    return out


_SECURITY_PRIORITY_PKGS = (
    "linux", "kernel", "openssl", "openssh", "glibc", "systemd", "sudo", "polkit",
    "curl", "git", "python", "firefox", "chromium", "brave", "vivaldi", "google-chrome",
    "thunderbird", "code", "visual-studio-code", "electron", "ffmpeg", "mesa", "xorg",
    "wayland", "kwin", "plasma", "gnome", "vlc", "gimp", "blender", "obs", "docker",
    "podman", "qemu", "libvirt", "nginx", "apache", "postgresql", "mariadb", "sqlite",
    "gnutls", "nss", "libxml2", "zlib", "xz", "gnupg", "flatpak", "pacman", "zypper",
    "apt", "dnf", "rpm", "pipewire", "bluez", "networkmanager", "wpa_supplicant",
)


def scan_installed_security_advisories(
    installed_override: list[dict[str, str]] | None = None,
    pending_updates: list[Any] | None = None,
    arch_groups_override: list[dict] | None = None,
    osv_hits_override: dict[str, list[CveAdvisory]] | None = None,
    distro_feed_override: list[dict[str, str]] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> SystemSecurityAudit:
    """Scan installed apps for CVE advisories requiring updates + distro/base-distro security advisories."""
    dinfo = get_distro_info()
    fam = dinfo["family"]
    distro_name = dinfo["pretty_name"]
    base_distro = dinfo.get("base_distro", fam.title())
    distro_pair = f"{distro_name} (Base: {base_distro})" if base_distro.lower() not in distro_name.lower() else distro_name

    if log_cb:
        log_cb(f"[*] Scanning installed applications & {distro_pair} security advisories…")

    installed = installed_override if installed_override is not None else collect_installed_packages_snapshot()
    inst_by_name: dict[str, dict[str, str]] = {}
    inst_clean_map: dict[str, list[dict[str, str]]] = {}
    for rec in installed:
        nlow = rec["name"].lower()
        inst_by_name[nlow] = rec
        cl = re.sub(r"-(bin|git|appimage|desktop|deb|rpm)$", "", nlow)
        inst_clean_map.setdefault(cl, []).append(rec)

    # Index any known pending updates by package name
    upd_map: dict[str, str] = {}
    for u in pending_updates or []:
        try:
            k = (getattr(u, "install_ref", "") or getattr(u, "name", "")).lower()
            nv = str(getattr(u, "new_version", "") or "")
            if k and nv:
                upd_map[k] = nv
            nk = str(getattr(u, "name", "") or "").lower()
            if nk and nv:
                upd_map[nk] = nv
        except Exception:
            pass

    app_adv_map: dict[str, InstalledAdvisory] = {}
    distro_advs: list[DistroSecurityAdvisory] = []
    seen_dadv: set[str] = set()

    def _merge_app_advisory(
        rec: dict[str, str],
        cves: list[CveAdvisory],
        source_label: str,
        fixed_ver: str = "",
        extra_summary: str = "",
        force_url: str = "",
    ) -> None:
        if not cves:
            return
        key = f"{rec['source_type']}:{rec['name'].lower()}"
        top = sorted(cves, key=lambda c: (-c.cvss, c.id))[0]
        avail_upd = upd_map.get(rec["install_ref"].lower()) or upd_map.get(rec["name"].lower()) or ""
        new_ids = [c.id for c in cves]
        prev = app_adv_map.get(key)
        if prev is None:
            app_adv_map[key] = InstalledAdvisory(
                package=rec["name"],
                display_name=rec.get("display_name") or rec["name"],
                source_type=rec["source_type"],
                installed_version=rec.get("version", ""),
                fixed_version=fixed_ver or avail_upd,
                available_update=avail_upd,
                update_required=(top.cvss >= 4.0 or bool(fixed_ver) or bool(avail_upd)),
                max_cvss=top.cvss,
                severity=top.severity,
                cve_ids=new_ids[:5],
                summary=extra_summary or top.summary,
                advisory_source=source_label,
                url=force_url or top.url,
                install_ref=rec.get("install_ref") or rec["name"],
            )
        else:
            if top.cvss > prev.max_cvss:
                prev.max_cvss = top.cvss
                prev.severity = top.severity
                prev.summary = extra_summary or top.summary
                prev.url = force_url or top.url
                prev.advisory_source = source_label
            if fixed_ver and not prev.fixed_version:
                prev.fixed_version = fixed_ver
            for cid in new_ids:
                if cid not in prev.cve_ids and len(prev.cve_ids) < 6:
                    prev.cve_ids.append(cid)

    # 1. Arch / CachyOS Base-Distro Security Tracker (AVG-* matched directly against installed pacman/AUR packages!)
    if fam == "arch" or arch_groups_override is not None:
        groups = arch_groups_override if arch_groups_override is not None else _fetch_arch_all_advisories()
        for grp in groups:
            if not isinstance(grp, dict):
                continue
            g_pkgs = [str(p).lower() for p in (grp.get("packages") or []) if p]
            matched_recs: list[dict[str, str]] = []
            for gp in g_pkgs:
                if gp in inst_by_name:
                    matched_recs.append(inst_by_name[gp])
                elif gp in inst_clean_map:
                    matched_recs.extend(inst_clean_map[gp])
            if not matched_recs:
                continue

            status = str(grp.get("status") or "")
            fixed_v = str(grp.get("fixed") or "").strip()
            # Filter out advisories where ALL matched installed packages are ALREADY >= fixed version!
            still_affected: list[dict[str, str]] = []
            for mr in matched_recs:
                if status.lower() == "fixed" and fixed_v and mr.get("version"):
                    if _compare_pkg_versions(mr["version"], fixed_v) >= 0:
                        continue
                still_affected.append(mr)
            if not still_affected:
                continue

            avg_id = str(grp.get("name") or "AVG")
            sev_raw = str(grp.get("severity") or "MEDIUM").upper()
            if sev_raw not in _SEV_DEFAULT_CVSS:
                sev_raw = "MEDIUM"
            cvss = _SEV_DEFAULT_CVSS[sev_raw]
            issues = [str(x) for x in (grp.get("issues") or []) if x]
            atype = str(grp.get("type") or "security vulnerability")
            url = f"https://security.archlinux.org/{avg_id}"
            summ = f"{avg_id} ({atype}) — {status or 'Vulnerable'}" + (f", fixed in {fixed_v}" if fixed_v else "")

            cves_for_grp = [
                CveAdvisory(id=iss, cvss=cvss, severity=sev_raw, summary=summ, url=url)
                for iss in (issues[:4] or [avg_id])
            ]
            for mr in still_affected:
                _merge_app_advisory(
                    mr,
                    cves_for_grp,
                    source_label=f"{base_distro} Security Tracker",
                    fixed_ver=fixed_v,
                    extra_summary=summ,
                    force_url=url,
                )
            if avg_id not in seen_dadv:
                seen_dadv.add(avg_id)
                distro_advs.append(
                    DistroSecurityAdvisory(
                        id=avg_id,
                        distro_label=distro_pair,
                        severity=sev_raw,
                        title=f"{avg_id}: {atype} ({', '.join(issues[:3]) or status})",
                        matched_installed_pkgs=sorted({m["name"] for m in still_affected}),
                        fixed_version=fixed_v,
                        date="",
                        url=url,
                        source="Arch Security Tracker",
                    )
                )

    # 2. Local native security patch tools (openSUSE zypper list-patches --category security / Fedora dnf updateinfo)
    if installed_override is None:
        if fam == "opensuse" and shutil.which("zypper"):
            try:
                r = subprocess.run(
                    ["zypper", "--non-interactive", "--no-refresh", "list-patches", "--category", "security"],
                    capture_output=True, text=True, timeout=15,
                )
                for ln in r.stdout.splitlines():
                    parts = [p.strip() for p in ln.split("|")]
                    if len(parts) >= 6 and "openSUSE" in parts[1]:
                        pid, sev_s, summ = parts[1], parts[3].upper(), parts[-1]
                        sev_norm = "CRITICAL" if "CRIT" in sev_s else ("HIGH" if "IMP" in sev_s or "HIGH" in sev_s else ("MEDIUM" if "MOD" in sev_s else "LOW"))
                        if pid not in seen_dadv:
                            seen_dadv.add(pid)
                            distro_advs.append(
                                DistroSecurityAdvisory(
                                    id=pid,
                                    distro_label=distro_pair,
                                    severity=sev_norm,
                                    title=summ or pid,
                                    matched_installed_pkgs=[parts[2] or "openSUSE system"],
                                    url=f"https://lists.opensuse.org/archives/search?q={urllib.parse.quote(pid)}",
                                    source="openSUSE Security Patch (zypper)",
                                )
                            )
            except Exception:
                pass
        elif fam == "fedora" and shutil.which("dnf"):
            try:
                r = subprocess.run(["dnf", "updateinfo", "list", "--security", "-q"], capture_output=True, text=True, timeout=15)
                for ln in r.stdout.splitlines():
                    toks = ln.split()
                    if len(toks) >= 3 and toks[0].startswith("FEDORA-"):
                        fid, fsev, fpkg = toks[0], toks[1].upper(), toks[2]
                        sev_norm = "CRITICAL" if "CRIT" in fsev else ("HIGH" if "IMP" in fsev else ("MEDIUM" if "MOD" in fsev else "LOW"))
                        if fid not in seen_dadv:
                            seen_dadv.add(fid)
                            distro_advs.append(
                                DistroSecurityAdvisory(
                                    id=fid,
                                    distro_label=distro_pair,
                                    severity=sev_norm,
                                    title=f"{fid} ({fsev}) affecting {fpkg}",
                                    matched_installed_pkgs=[fpkg.rsplit("-", 2)[0]],
                                    url=f"https://bodhi.fedoraproject.org/updates/{fid}",
                                    source="Fedora Security Update (dnf)",
                                )
                            )
            except Exception:
                pass

    # 3. Distro / Base-Distro Advisory & Security News Feeds matched to Installed Packages!
    feeds: list[dict[str, str]] = []
    if distro_feed_override is not None:
        feeds = distro_feed_override
    else:
        if fam == "arch":
            feeds.extend(_cached_feed("arch_news", "https://archlinux.org/feeds/news/", "Arch Linux News (Base Distro)", limit=20))
        elif fam == "opensuse":
            feeds.extend(_cached_feed("opensuse_news", "https://news.opensuse.org/feed.xml", "openSUSE News & Security", limit=20))
        elif fam == "debian":
            feeds.extend(_cached_feed("ubuntu_usn", "https://ubuntu.com/security/notices/rss.xml", "Ubuntu Security Notice (USN)", limit=25))
            feeds.extend(_cached_feed("debian_dsa", "https://www.debian.org/security/dsa", "Debian Security Advisory (DSA)", limit=25))
        elif fam == "gentoo":
            feeds.extend(_cached_feed("gentoo_glsa", "https://security.gentoo.org/glsa/feed.rss", "Gentoo GLSA", limit=25))
        elif fam == "slackware":
            feeds.extend(_cached_feed("slackware_sec", "https://www.slackware.com/security/rss.php", "Slackware Security Advisory", limit=25))

    sec_keywords = ("security", "cve", "vulnerab", "advisory", "manual intervention", "critical", "usn-", "dsa-", "glsa", "openssl", "kernel", "glibc", "systemd", "pacman", "keyring")
    for item_f in feeds:
        title = item_f.get("title", "")
        tlow = title.lower()
        matched_names: list[str] = []
        # Match tokens in advisory title against user's installed packages (len >= 4 avoids noise)
        for tok in set(re.findall(r"[a-z0-9][a-z0-9._+-]{3,}", tlow)):
            if tok in inst_clean_map and tok not in ("linux", "security", "update", "notice", "package", "system", "release", "version", "required", "manual", "arch"):
                matched_names.append(tok)
        is_sec_notice = any(k in tlow for k in sec_keywords)
        if matched_names or is_sec_notice:
            did = f"FEED:{item_f.get('url') or title[:48]}"
            if did in seen_dadv:
                continue
            seen_dadv.add(did)
            sev_f = "HIGH" if any(k in tlow for k in ("critical", "remote code", "privilege escalation", "zero-day")) else ("MEDIUM" if matched_names or "cve" in tlow or "usn-" in tlow or "dsa-" in tlow or "glsa" in tlow else "INFO")
            distro_advs.append(
                DistroSecurityAdvisory(
                    id=item_f.get("source", base_distro),
                    distro_label=distro_pair,
                    severity=sev_f,
                    title=title,
                    matched_installed_pkgs=sorted(set(matched_names))[:6],
                    date=item_f.get("date", ""),
                    url=item_f.get("url", ""),
                    source=item_f.get("source", base_distro),
                )
            )

    # 4. Fast Batch OSV.dev CVE Scan across prioritized + updated installed packages (1 HTTP request!)
    prioritized: list[dict[str, str]] = []
    rest: list[dict[str, str]] = []
    for rec in installed:
        nl = rec["name"].lower()
        if (
            nl in upd_map
            or rec["source_type"] in ("flatpak", "appimage", "aur")
            or any(nl == p or nl.startswith(p + "-") for p in _SECURITY_PRIORITY_PKGS)
        ):
            prioritized.append(rec)
        else:
            rest.append(rec)
    scan_pool = (prioritized + rest)[:220]

    ecosystems = _osv_ecosystems_for_system()
    if osv_hits_override is not None:
        osv_hits = osv_hits_override
    else:
        osv_hits = _scan_osv_batch(scan_pool, ecosystems[0], max_queries=220)

    for pkg_k, advs in osv_hits.items():
        rec = inst_by_name.get(pkg_k)
        if not rec and pkg_k in inst_clean_map:
            rec = inst_clean_map[pkg_k][0]
        if rec:
            _merge_app_advisory(rec, advs, source_label=f"OSV.dev ({ecosystems[0]})")

    # Sort installed advisories: CRITICAL/HIGH first, highest CVSS, update-available first
    final_apps = sorted(
        app_adv_map.values(),
        key=lambda a: (_SEV_RANK.get(a.severity, 9), -a.max_cvss, 0 if a.available_update else 1, a.package.lower()),
    )
    # Sort distro advisories: ones directly matching installed packages first, then severity
    final_distro = sorted(
        distro_advs,
        key=lambda d: (0 if d.matched_installed_pkgs else 1, _SEV_RANK.get(d.severity, 9), d.title.lower()),
    )[:40]

    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for a in final_apps:
        if a.severity in counts:
            counts[a.severity] += 1

    if log_cb:
        log_cb(
            f"[+] Security scan complete ({len(installed)} installed apps checked): "
            f"{len(final_apps)} app advisory(ies) ({counts['CRITICAL']} Critical, {counts['HIGH']} High), "
            f"{len(final_distro)} distro/base-distro advisory(ies)."
        )

    return SystemSecurityAudit(
        distro_name=distro_name,
        base_distro=base_distro,
        scanned_packages=len(installed),
        installed_advisories=final_apps,
        distro_advisories=final_distro,
        counts=counts,
        scanned_at=time.strftime("%Y-%m-%d %H:%M"),
    )
