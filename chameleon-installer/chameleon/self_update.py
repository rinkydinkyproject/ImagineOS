"""Cross-Distro Self-Update Engine for Chameleon Installer (GUI & TUI).

Works on ANY Linux distribution (Arch/CachyOS, Debian/Ubuntu/Mint, Fedora/RHEL,
openSUSE/ImagineOS, Slackware, Gentoo, or generic Linux):
  1. Discovers the latest `chameleon-v*` release from GitHub Releases using the
     zero-rate-limit Releases Atom feed + `expanded_assets` HTML endpoint (with
     GitHub REST API fallback).
  2. Selects the native package matching the host distro (.pkg.tar.zst, .deb,
     Fedora .rpm, openSUSE .rpm, Slackware .txz, or universal .tar.gz with
     built-in install.sh).
  3. Verifies the downloaded file against `SHA256SUMS.txt` from the same release
     before executing any privileged upgrade.
  4. Upgrades cleanly via `chameleon-pkg-helper self-update-install` using the
     active single-password Auth Session (or direct root install when uid == 0).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .models import (
    CACHE_DIR,
    append_log_file,
    detect_distro_family,
    detect_immutable_environment,
    get_distro_info,
)

GITHUB_REPO = "rinkydinkyproject/ImagineOS"
RELEASES_ATOM_URL = f"https://github.com/{GITHUB_REPO}/releases.atom"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=15"
RELEASE_TAG_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{{tag}}"
RELEASE_EXPANDED_ASSETS_URL = f"https://github.com/{GITHUB_REPO}/releases/expanded_assets/{{tag}}"
RELEASE_TAG_PREFIX = "chameleon-v"
SELF_UPDATE_CACHE_FILE = CACHE_DIR / "chameleon_self_update.json"
IMMUTABLE_NOTICE_FILE = CACHE_DIR / "immutable_update_notice.json"
SILENT_UPDATE_NOTICE_FILE = CACHE_DIR / "silent_update_notice.json"
SELF_UPDATE_CACHE_TTL = 15 * 60  # 15 minutes
USER_AGENT = f"ChameleonInstaller/{__version__} (+https://imagineos.net)"

ASSET_KIND_LABELS = {
    "arch_pkg": "Arch / CachyOS (.pkg.tar.zst)",
    "deb": "Debian / Ubuntu (.deb)",
    "fedora_rpm": "Fedora / RHEL (.rpm)",
    "opensuse_rpm": "openSUSE / ImagineOS (.rpm)",
    "slackware_txz": "Slackware (.txz)",
    "nixos_flake": "NixOS Flake (.tar.gz)",
    "user_overlay": "Zero-Password Live Overlay (.tar.gz · automatic silent update)",
    "tarball": "Universal Linux (.tar.gz)",
}


def get_user_overlay_dir() -> Path:
    """Return per-user overlay directory used for live zero-reboot self-updates on immutable OSes."""
    override = os.environ.get("CHAMELEON_USER_OVERLAY_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".local" / "lib" / "chameleon-installer" / "overlay"


def save_immutable_update_notice(version: str, immutable_label: str) -> None:
    """Persist a one-time notice shown after restart on immutable systems."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        IMMUTABLE_NOTICE_FILE.write_text(
            json.dumps(
                {
                    "version": version,
                    "immutable_label": immutable_label,
                    "timestamp": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def consume_immutable_update_notice() -> dict[str, Any] | None:
    """Read and remove any pending post-update immutable reboot advisory."""
    if not IMMUTABLE_NOTICE_FILE.is_file():
        return None
    try:
        data = json.loads(IMMUTABLE_NOTICE_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = None
    finally:
        try:
            IMMUTABLE_NOTICE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    return data if isinstance(data, dict) else None


def save_silent_update_notice(version: str, immutable_label: str = "") -> None:
    """Persist a lightweight post-restart notice after an unattended silent self-update."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        SILENT_UPDATE_NOTICE_FILE.write_text(
            json.dumps(
                {
                    "version": version,
                    "immutable_label": immutable_label,
                    "timestamp": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def consume_silent_update_notice() -> dict[str, Any] | None:
    """Read and clear any pending silent self-update completion notice."""
    if not SILENT_UPDATE_NOTICE_FILE.is_file():
        return None
    try:
        data = json.loads(SILENT_UPDATE_NOTICE_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = None
    finally:
        try:
            SILENT_UPDATE_NOTICE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    return data if isinstance(data, dict) else None


def install_user_overlay_from_tarball(
    tar_path: Path,
    overlay_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Safely extract a verified Chameleon universal tarball into the user-space overlay."""
    target = overlay_dir or get_user_overlay_dir()
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f"overlay.new.{os.getpid()}.{secrets.token_hex(4)}"
    backup = target.parent / f"overlay.old.{os.getpid()}.{secrets.token_hex(4)}"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tar_path, "r:gz") as tf:
            members = tf.getmembers()
            # Detect single top-level directory prefix inside tarball (e.g. chameleon-installer-0.9.8_beta.../)
            top_dirs = {m.name.split("/", 1)[0] for m in members if m.name and not m.name.startswith(".")}
            strip_prefix = next(iter(top_dirs)) + "/" if len(top_dirs) == 1 else ""
            wanted_roots = ("chameleon/", "bin/", "assets/", "pwa-catalog.json", "repo-catalog.json")
            extracted = 0
            for m in members:
                rel = m.name
                if strip_prefix and rel.startswith(strip_prefix):
                    rel = rel[len(strip_prefix):]
                rel = rel.lstrip("/")
                if not rel or rel.startswith("..") or "/../" in f"/{rel}/":
                    continue
                if not any(rel == r.rstrip("/") or rel.startswith(r) for r in wanted_roots):
                    continue
                if m.issym() or m.islnk() or m.isdev():
                    continue
                dest = (staging / rel).resolve()
                if not str(dest).startswith(str(staging.resolve())):
                    continue
                if m.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    src_fh = tf.extractfile(m)
                    if src_fh is None:
                        continue
                    with src_fh, open(dest, "wb") as out_fh:
                        shutil.copyfileobj(src_fh, out_fh)
                    os.chmod(dest, 0o755 if rel.startswith("bin/") else 0o644)
                    extracted += 1

        if not (staging / "chameleon" / "__init__.py").is_file() or extracted == 0:
            shutil.rmtree(staging, ignore_errors=True)
            return False, "Downloaded tarball did not contain valid Chameleon Python modules."

        # Atomic directory swap
        if target.exists():
            os.replace(target, backup)
        os.replace(staging, target)
        shutil.rmtree(backup, ignore_errors=True)
        if log_cb:
            log_cb(f"[+] Installed live user-space overlay ({extracted} files) -> {target}")
        return True, f"Installed user-space overlay to {target}"
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if not target.exists() and backup.exists():
            try:
                os.replace(backup, target)
            except OSError:
                pass
        return False, f"Failed to extract user-space overlay: {exc}"


def prune_superseded_user_overlay(
    system_lib_dir: Path = Path("/usr/lib/chameleon-installer"),
    overlay_dir: Path | None = None,
) -> bool:
    """Remove ~/.local/lib/chameleon-installer/overlay once the system package is >= overlay version."""
    target = overlay_dir or get_user_overlay_dir()
    ov_init = target / "chameleon" / "__init__.py"
    sys_init = system_lib_dir / "chameleon" / "__init__.py"
    if not ov_init.is_file() or not sys_init.is_file():
        return False
    try:
        m_ov = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', ov_init.read_text(encoding="utf-8", errors="ignore"))
        m_sys = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', sys_init.read_text(encoding="utf-8", errors="ignore"))
        if m_ov and m_sys and parse_chameleon_version(m_sys.group(1)) >= parse_chameleon_version(m_ov.group(1)):
            shutil.rmtree(target, ignore_errors=True)
            return True
    except Exception:
        pass
    return False


@dataclass
class SelfUpdateInfo:
    current_version: str
    latest_version: str
    latest_tag: str
    update_available: bool
    release_url: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_kind: str = "tarball"
    tarball_name: str = ""
    tarball_url: str = ""
    sha256_url: str = ""
    distro_family: str = ""
    release_notes: str = ""
    error: str = ""
    checked_at: float = field(default_factory=time.time)

    @property
    def asset_kind_label(self) -> str:
        return ASSET_KIND_LABELS.get(self.asset_kind, "GitHub Release")

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "latest_tag": self.latest_tag,
            "update_available": self.update_available,
            "release_url": self.release_url,
            "asset_name": self.asset_name,
            "asset_url": self.asset_url,
            "asset_kind": self.asset_kind,
            "tarball_name": self.tarball_name,
            "tarball_url": self.tarball_url,
            "sha256_url": self.sha256_url,
            "distro_family": self.distro_family,
            "release_notes": self.release_notes,
            "error": self.error,
            "checked_at": self.checked_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SelfUpdateInfo":
        return cls(
            current_version=str(d.get("current_version") or __version__),
            latest_version=str(d.get("latest_version") or ""),
            latest_tag=str(d.get("latest_tag") or ""),
            update_available=bool(d.get("update_available", False)),
            release_url=str(d.get("release_url") or ""),
            asset_name=str(d.get("asset_name") or ""),
            asset_url=str(d.get("asset_url") or ""),
            asset_kind=str(d.get("asset_kind") or "tarball"),
            tarball_name=str(d.get("tarball_name") or ""),
            tarball_url=str(d.get("tarball_url") or ""),
            sha256_url=str(d.get("sha256_url") or ""),
            distro_family=str(d.get("distro_family") or ""),
            release_notes=str(d.get("release_notes") or ""),
            error=str(d.get("error") or ""),
            checked_at=float(d.get("checked_at") or 0.0),
        )


def parse_chameleon_version(ver: str) -> tuple[int, int, int, int, int]:
    """Parse Chameleon version strings into a comparable tuple.

    Examples:
      '0.8.2-BETA-20261226'       -> (0, 8, 2, 0, 20261226)
      'chameleon-v0.8.3-BETA-20261226' -> (0, 8, 3, 0, 20261226)
      '0.9.0-20270105'            -> (0, 9, 0, 1, 20270105)
      '1.0.0'                     -> (1, 0, 0, 1, 0)
    """
    s = (ver or "").strip()
    if s.lower().startswith(RELEASE_TAG_PREFIX):
        s = s[len(RELEASE_TAG_PREFIX):]
    elif s.lower().startswith("v"):
        s = s[1:]

    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", s)
    if not m:
        return (0, 0, 0, 0, 0)
    major = int(m.group(1))
    minor = int(m.group(2))
    patch = int(m.group(3) or 0)

    low = s.lower()
    is_prerelease = any(tok in low for tok in ("alpha", "beta", "rc", "dev"))
    stability = 0 if is_prerelease else 1

    # Capture trailing YYYYMMDD build stamp if present
    dm = re.search(r"(20\d{6})", s)
    date_int = int(dm.group(1)) if dm else 0
    return (major, minor, patch, stability, date_int)


def is_newer_version(latest: str, current: str = __version__) -> bool:
    """Return True strictly when `latest` is newer than `current`."""
    lv = parse_chameleon_version(latest)
    cv = parse_chameleon_version(current)
    return lv > cv


def _http_get_text(url: str, timeout: int = 12, accept: str = "*/*") -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_chameleon_tags_from_atom(atom_xml: str) -> list[tuple[str, str]]:
    """Extract (tag_name, release_url) pairs for `chameleon-v*` releases from GitHub's Atom feed."""
    out: list[tuple[str, str]] = []
    if not atom_xml or "<entry" not in atom_xml:
        return out
    try:
        root = ET.fromstring(atom_xml)
    except ET.ParseError:
        return out
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = root.findall("a:entry", ns) or root.findall("entry")
    for entry in entries:
        link_el = entry.find("a:link", ns)
        if link_el is None:
            link_el = entry.find("link")
        href = (link_el.attrib.get("href") if link_el is not None else "") or ""
        if href.startswith("/"):
            href = "https://github.com" + href
        m = re.search(r"/releases/tag/([^/?#]+)", href)
        if not m:
            continue
        tag = urllib.parse.unquote(m.group(1)).strip()
        if tag.lower().startswith(RELEASE_TAG_PREFIX):
            out.append((tag, href))
    return out


def parse_assets_from_expanded_html(html: str, tag: str) -> list[dict[str, str]]:
    """Parse GitHub's zero-rate-limit `/releases/expanded_assets/<tag>` HTML fragment."""
    assets: list[dict[str, str]] = []
    seen: set[str] = set()
    pattern = re.compile(
        r'href="(/' + re.escape(GITHUB_REPO) + r'/releases/download/[^"]+)"',
        re.IGNORECASE,
    )
    for m in pattern.finditer(html or ""):
        rel = m.group(1)
        url = "https://github.com" + rel
        name = urllib.parse.unquote(rel.rsplit("/", 1)[-1])
        if name and name not in seen:
            seen.add(name)
            assets.append({"name": name, "url": url})
    return assets


def select_release_asset_for_distro(
    assets: list[dict[str, str]],
    distro_family: str,
    immutable: bool = False,
) -> tuple[dict[str, str] | None, str, str]:
    """Select the native package asset for `distro_family` + locate `SHA256SUMS.txt`.

    On immutable OSes (ImagineOS Immutable, MicroOS/Aeon/Kalpa, Silverblue/Kinoite/Bazzite,
    SteamOS, Vanilla OS, BlendOS, Endless OS, etc.), selects the universal tarball so Chameleon
    updates live into ~/.local/lib/chameleon-installer/overlay without mutating read-only /usr.

    Returns: (selected_asset_dict_or_None, asset_kind, sha256_url)
    """
    fam = (distro_family or "").lower().strip()
    sha_url = ""
    for a in assets:
        if a.get("name", "").lower() in ("sha256sums.txt", "sha256sums"):
            sha_url = a.get("url", "")
            break

    def _find(pred: Callable[[str], bool]) -> dict[str, str] | None:
        for a in assets:
            n = a.get("name", "")
            if pred(n.lower()):
                return a
        return None

    tarball = _find(
        lambda n: n.startswith("chameleon-installer-")
        and n.endswith(".tar.gz")
        and "nixos-flake" not in n
    )

    if immutable and fam != "nixos" and tarball:
        return tarball, "user_overlay", sha_url

    if fam == "arch":
        a = _find(lambda n: n.endswith(".pkg.tar.zst") or n.endswith(".pkg.tar.xz"))
        if a:
            return a, "arch_pkg", sha_url
    elif fam == "debian":
        a = _find(lambda n: n.endswith(".deb"))
        if a:
            return a, "deb", sha_url
    elif fam == "fedora":
        a = _find(lambda n: "fedora" in n and n.endswith(".rpm"))
        if a:
            return a, "fedora_rpm", sha_url
    elif fam == "opensuse":
        a = _find(lambda n: n.startswith("imagineos-chameleon-") and n.endswith(".rpm"))
        if a:
            return a, "opensuse_rpm", sha_url
    elif fam == "slackware":
        a = _find(lambda n: n.endswith(".txz"))
        if a:
            return a, "slackware_txz", sha_url
    elif fam == "nixos":
        a = _find(lambda n: "nixos-flake" in n and n.endswith(".tar.gz"))
        if a:
            return a, "nixos_flake", sha_url

    if tarball:
        return tarball, "tarball", sha_url
    return None, "tarball", sha_url


def _fetch_latest_release_metadata(timeout: int = 12) -> tuple[str, str, list[dict[str, str]], str]:
    """Fetch (tag, release_url, assets, notes) using zero-rate-limit Atom/HTML first, API fallback."""
    latest_tag = ""
    release_url = ""
    notes = ""
    assets: list[dict[str, str]] = []

    # Tier 1: Zero-rate-limit Releases Atom feed
    try:
        atom = _http_get_text(RELEASES_ATOM_URL, timeout=timeout, accept="application/atom+xml, application/xml")
        tags = parse_chameleon_tags_from_atom(atom)
        if tags:
            tags.sort(key=lambda t: parse_chameleon_version(t[0]), reverse=True)
            latest_tag, release_url = tags[0]
    except Exception:
        pass

    # Tier 2: GitHub REST API fallback if Atom didn't find a chameleon-v* release
    if not latest_tag:
        raw = _http_get_text(RELEASES_API_URL, timeout=timeout, accept="application/vnd.github+json")
        rels = json.loads(raw)
        cand = []
        for r in rels if isinstance(rels, list) else []:
            tag = str(r.get("tag_name") or "")
            if tag.lower().startswith(RELEASE_TAG_PREFIX) and not r.get("draft"):
                cand.append(r)
        if cand:
            cand.sort(key=lambda r: parse_chameleon_version(str(r.get("tag_name") or "")), reverse=True)
            best = cand[0]
            latest_tag = str(best.get("tag_name") or "")
            release_url = str(best.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{latest_tag}")
            notes = str(best.get("body") or "")
            for a in best.get("assets") or []:
                if a.get("name") and a.get("browser_download_url"):
                    assets.append({"name": str(a["name"]), "url": str(a["browser_download_url"])})

    if not latest_tag:
        return "", "", [], ""

    if not release_url:
        release_url = f"https://github.com/{GITHUB_REPO}/releases/tag/{latest_tag}"

    # Fetch asset list via zero-rate-limit expanded_assets HTML if not already populated
    if not assets:
        try:
            exp_url = RELEASE_EXPANDED_ASSETS_URL.format(tag=urllib.parse.quote(latest_tag, safe=""))
            html = _http_get_text(exp_url, timeout=timeout, accept="text/html")
            assets = parse_assets_from_expanded_html(html, latest_tag)
        except Exception:
            pass

    # API fallback for assets & release notes
    if not assets:
        try:
            api_url = RELEASE_TAG_API_URL.format(tag=urllib.parse.quote(latest_tag, safe=""))
            raw = _http_get_text(api_url, timeout=timeout, accept="application/vnd.github+json")
            data = json.loads(raw)
            notes = str(data.get("body") or notes)
            for a in data.get("assets") or []:
                if a.get("name") and a.get("browser_download_url"):
                    assets.append({"name": str(a["name"]), "url": str(a["browser_download_url"])})
        except Exception:
            pass

    return latest_tag, release_url, assets, notes


def check_chameleon_self_update(
    force: bool = False,
    current_version: str = __version__,
    distro_family: str | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> SelfUpdateInfo:
    """Check GitHub Releases for a newer Chameleon Installer & TUI release for this distro."""
    fam = (distro_family or detect_distro_family()).lower()

    if not force and SELF_UPDATE_CACHE_FILE.is_file():
        try:
            cached = json.loads(SELF_UPDATE_CACHE_FILE.read_text(encoding="utf-8"))
            if (
                cached.get("distro_family") == fam
                and cached.get("current_version") == current_version
                and (time.time() - float(cached.get("checked_at", 0))) < SELF_UPDATE_CACHE_TTL
                and cached.get("latest_tag")
                and not cached.get("error")
            ):
                info = SelfUpdateInfo.from_dict(cached)
                info.update_available = is_newer_version(info.latest_version, current_version)
                return info
        except Exception:
            pass

    try:
        tag, rel_url, assets, notes = _fetch_latest_release_metadata()
        if not tag:
            return SelfUpdateInfo(
                current_version=current_version,
                latest_version=current_version,
                latest_tag="",
                update_available=False,
                distro_family=fam,
                error="Could not find any chameleon-v* releases on GitHub.",
            )

        latest_ver = tag[len(RELEASE_TAG_PREFIX):] if tag.lower().startswith(RELEASE_TAG_PREFIX) else tag.lstrip("v")
        imm_env = detect_immutable_environment()
        asset, kind, sha_url = select_release_asset_for_distro(
            assets, fam, immutable=bool(imm_env["is_immutable"])
        )
        # Always locate the universal tarball too so unattended zero-password overlay self-updates work on ANY distro
        tarball_asset = None
        for a in assets:
            an = str(a.get("name") or "").lower()
            if an.startswith("chameleon-installer-") and an.endswith(".tar.gz") and "nixos-flake" not in an:
                tarball_asset = a
                break
        upd_avail = is_newer_version(latest_ver, current_version)
        info = SelfUpdateInfo(
            current_version=current_version,
            latest_version=latest_ver,
            latest_tag=tag,
            update_available=upd_avail,
            release_url=rel_url,
            asset_name=asset["name"] if asset else "",
            asset_url=asset["url"] if asset else "",
            asset_kind=kind,
            tarball_name=tarball_asset["name"] if tarball_asset else "",
            tarball_url=tarball_asset["url"] if tarball_asset else "",
            sha256_url=sha_url,
            distro_family=fam,
            release_notes=notes,
        )
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            SELF_UPDATE_CACHE_FILE.write_text(json.dumps(info.to_dict(), indent=2), encoding="utf-8")
        except Exception:
            pass
        if log_cb and upd_avail:
            log_cb(
                f"[*] Chameleon Installer self-update available: {current_version} -> {latest_ver} "
                f"({info.asset_name or info.asset_kind_label})"
            )
        return info
    except Exception as exc:
        return SelfUpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            latest_tag="",
            update_available=False,
            distro_family=fam,
            error=f"Self-update check failed: {exc}",
        )


def _normalize_asset_name(name: str) -> str:
    """Normalize ~ vs . differences introduced by GitHub Release asset uploads."""
    return name.strip().lower().replace("~", ".")


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse standard sha256sum output into {normalized_filename: hex_digest}."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*([a-fA-F0-9]{64})\s+\*?(.+?)\s*$", line)
        if m:
            digest = m.group(1).lower()
            fname = os.path.basename(m.group(2).strip())
            out[fname] = digest
            out[_normalize_asset_name(fname)] = digest
    return out


def verify_sha256_against_sums(file_path: Path, asset_name: str, sums_text: str) -> tuple[bool, str]:
    """Verify `file_path` SHA-256 digest against `SHA256SUMS.txt` content."""
    table = parse_sha256sums(sums_text)
    expected = table.get(asset_name) or table.get(_normalize_asset_name(asset_name))
    if not expected:
        return False, f"Asset '{asset_name}' not listed in SHA256SUMS.txt."
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected:
        return False, f"SHA-256 mismatch for {asset_name}! Expected {expected[:16]}…, got {actual[:16]}…"
    return True, f"SHA-256 verified ({actual[:16]}…)"


def _download_file(
    url: str,
    dest: Path,
    pct_cb: Callable[[int], None] | None = None,
    pct_start: int = 10,
    pct_end: int = 55,
) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if pct_cb and total > 0:
                    frac = min(1.0, done / total)
                    pct_cb(int(pct_start + frac * (pct_end - pct_start)))


def perform_chameleon_self_update(
    info: SelfUpdateInfo | None = None,
    force_reinstall: bool = False,
    unattended: bool = False,
    prefer_system_pkg: bool = False,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    privileged_runner: Callable[..., int] | None = None,
    pkg_helper_path: str | None = None,
) -> tuple[bool, str, bool]:
    """Download, SHA-256 verify, and install the latest Chameleon Installer & TUI release.

    When `unattended=True` (or when no root/sudo session is active and `prefer_system_pkg=False`),
    installs silently into `~/.local/lib/chameleon-installer/overlay/` using the SHA-256-verified
    universal tarball with ZERO password prompts or user interaction on ANY Linux distro!
    Once the system package later catches up (e.g. during `Update All`), the overlay is pruned automatically.

    Returns: (ok, message, needs_restart)
    """
    def _log(msg: str) -> None:
        append_log_file(msg)
        if log_cb:
            log_cb(msg)

    if pct_cb:
        pct_cb(5)
    if info is None:
        _log("[*] Checking GitHub Releases for the latest Chameleon Installer & TUI build…")
        info = check_chameleon_self_update(force=True, log_cb=log_cb)

    if info.error:
        return False, info.error, False
    if not info.update_available and not force_reinstall:
        return True, f"Chameleon Installer is already up to date (v{info.current_version}).", False

    imm_env = detect_immutable_environment()
    is_imm = bool(imm_env["is_immutable"])

    # Determine whether an active passwordless/unlocked privileged session is already available
    already_authed = os.geteuid() == 0
    if not already_authed and not unattended:
        try:
            from .auth_session import AUTH_SESSION
            already_authed = bool(AUTH_SESSION.is_authenticated())
        except Exception:
            already_authed = False

    has_tarball = bool(info.tarball_url and info.tarball_name) or (
        bool(info.asset_url and info.asset_name) and info.asset_name.lower().endswith(".tar.gz") and "nixos-flake" not in info.asset_name.lower()
    )

    # Use zero-password user-space overlay whenever:
    #   1. Unattended/automatic self-update (NEVER pop up a password prompt!), OR
    #   2. Immutable OS (cannot mutate /usr without reboot), OR
    #   3. Interactive click without an already-unlocked sudo session (unless caller explicitly requested --system).
    use_user_overlay = (
        has_tarball
        and info.distro_family != "nixos"
        and (
            unattended
            or is_imm
            or info.asset_kind == "user_overlay"
            or (not prefer_system_pkg and not already_authed)
        )
    )

    if use_user_overlay:
        dl_name = info.tarball_name or info.asset_name
        dl_url = info.tarball_url or info.asset_url
        dl_kind_lbl = ASSET_KIND_LABELS["user_overlay"]
    else:
        dl_name = info.asset_name
        dl_url = info.asset_url
        dl_kind_lbl = info.asset_kind_label

    if not dl_url or not dl_name:
        return (
            False,
            f"Release {info.latest_tag} was found, but no downloadable package asset matched '{info.distro_family}'. "
            f"Download manually from: {info.release_url}",
            False,
        )

    # Create clean staging directory in /tmp matching chameleon-pkg-helper's strict path guard
    stage_dir = Path(f"/tmp/chameleon-self-update-{os.getpid()}-{secrets.token_hex(4)}")
    stage_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
    safe_name = os.path.basename(dl_name)
    dl_path = stage_dir / safe_name

    try:
        _log(f"[*] Downloading {safe_name} ({dl_kind_lbl}) from GitHub Release {info.latest_tag}…")
        _download_file(dl_url, dl_path, pct_cb=pct_cb, pct_start=12, pct_end=55)
        os.chmod(dl_path, 0o644)

        # Verify SHA-256 against release SHA256SUMS.txt
        if info.sha256_url:
            if pct_cb:
                pct_cb(60)
            _log("[*] Verifying SHA-256 checksum against release SHA256SUMS.txt…")
            sums_text = _http_get_text(info.sha256_url, timeout=15)
            v_ok, v_msg = verify_sha256_against_sums(dl_path, safe_name, sums_text)
            if not v_ok:
                _log(f"[!] Checksum verification FAILED: {v_msg}")
                return False, f"Self-update aborted — {v_msg}", False
            _log(f"[+] {v_msg}")
        else:
            _log("[!] Release has no SHA256SUMS.txt — proceeding with HTTPS-verified GitHub download.")

        if pct_cb:
            pct_cb(68)
        if use_user_overlay and safe_name.endswith(".tar.gz"):
            imm_label = (imm_env.get("label") or f"{info.distro_family.title()} Immutable") if is_imm else ""
            if is_imm:
                _log(
                    f"[*] Immutable system detected ({imm_label}) — installing Chameleon v{info.latest_version} "
                    "into user-space overlay (zero root changes & zero reboot needed for Chameleon itself)…"
                )
            else:
                _log(
                    f"[*] Installing Chameleon v{info.latest_version} silently into user-space live overlay "
                    "(zero password prompt; automatically cleaned when system package catches up)…"
                )
            ok_ov, msg_ov = install_user_overlay_from_tarball(dl_path, log_cb=_log)
            if not ok_ov:
                return False, msg_ov, False
            if is_imm:
                save_immutable_update_notice(info.latest_version, imm_label)
            else:
                save_silent_update_notice(info.latest_version)
            try:
                SELF_UPDATE_CACHE_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            if pct_cb:
                pct_cb(100)
            if is_imm:
                msg = (
                    f"Chameleon updated live to v{info.latest_version} via user-space overlay! "
                    f"Note: any other OS/system package updates on {imm_label} will still require a reboot to activate."
                )
            else:
                msg = f"Chameleon updated automatically to v{info.latest_version}!"
            _log(f"[+] {msg}")
            return True, msg, True

        _log(f"[*] Installing Chameleon Installer v{info.latest_version} for {info.distro_family.title()}…")

        # NixOS installs imperatively via `nix profile` without mutating /usr
        if info.distro_family == "nixos" and info.asset_kind == "nixos_flake":
            from .nix_backend import find_nix_binary
            nix_bin = find_nix_binary("nix")
            if not nix_bin:
                return False, "Nix binary not found on NixOS host.", False
            flake_ref = f"github:{GITHUB_REPO}/{info.latest_tag}?dir=chameleon-installer"
            cmd_nix = [
                nix_bin,
                "--extra-experimental-features",
                "nix-command flakes",
                "profile",
                "install",
                "--refresh",
                flake_ref,
            ]
            _log(f"$ {' '.join(cmd_nix)}")
            proc = subprocess.Popen(cmd_nix, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            if proc_cb:
                proc_cb(proc)
            assert proc.stdout is not None
            for raw in proc.stdout:
                if raw.strip():
                    _log(raw.rstrip())
            rc = proc.wait()
            if rc != 0:
                return (
                    False,
                    f"Nix profile self-update failed (exit {rc}). If installed declaratively in configuration.nix, update your flake input to tag {info.latest_tag}.",
                    False,
                )
            try:
                SELF_UPDATE_CACHE_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            if pct_cb:
                pct_cb(100)
            msg = f"Chameleon Installer & TUI updated to v{info.latest_version} via Nix profile!"
            _log(f"[+] {msg}")
            return True, msg, True

        # Resolve pkg helper and privileged runner lazily to avoid circular imports
        if pkg_helper_path is None or privileged_runner is None:
            from .backends import _run_privileged, find_pkg_helper
            if pkg_helper_path is None:
                pkg_helper_path = find_pkg_helper()
            if privileged_runner is None:
                privileged_runner = _run_privileged

        reboot_flag = [False]
        cmd = [pkg_helper_path, "self-update-install", info.distro_family, str(dl_path)]
        if os.geteuid() == 0:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            if proc_cb:
                proc_cb(proc)
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip()
                if line == "REBOOT_RECOMMENDED=1":
                    reboot_flag[0] = True
                elif line:
                    _log(line)
            rc = proc.wait()
        else:
            rc = privileged_runner(
                cmd,
                log_cb=log_cb,
                pct_cb=pct_cb,
                proc_cb=proc_cb,
                reboot_flag=reboot_flag,
            )

        if rc != 0:
            return False, f"Chameleon self-update install failed (exit {rc}).", False

        # Invalidate cache and prune any older user-space overlay now that system package caught up
        try:
            SELF_UPDATE_CACHE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        prune_superseded_user_overlay()

        if pct_cb:
            pct_cb(100)
        suffix = " (reboot required on immutable system to activate new snapshot)" if reboot_flag[0] else ""
        msg = f"Chameleon Installer & TUI updated to v{info.latest_version}!{suffix}"
        _log(f"[+] {msg}")
        return True, msg, True
    except Exception as exc:
        _log(f"[!] Self-update error: {exc}")
        return False, f"Self-update failed: {exc}", False
    finally:
        try:
            shutil.rmtree(stage_dir, ignore_errors=True)
        except Exception:
            pass
