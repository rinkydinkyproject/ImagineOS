"""YaST-Inspired Cross-Distro Dependency Preflight Checker & Interactive Resolver.

Runs non-destructive solver dry-runs before installing/updating packages across:
  - openSUSE / ImagineOS (zypper + Packman / OBS / OPI)
  - Arch / CachyOS       (pacman + [multilib] / AUR)
  - Debian / Ubuntu      (apt-get -s + universe/multiverse/non-free / Pacstall)
  - Fedora / RHEL        (dnf --assumeno + RPM Fusion / COPR)
  - Gentoo               (emerge -p + GURU overlay)
  - Slackware            (slackpkg + SlackBuilds SBo REQUIRES tree)

When missing dependencies or conflicts occur, presents safe, YaST-style resolution
strategies including enabling missing verified repositories, installing community
providers, switching to conflict-free Flatpak/AppImage alternates, or safe solver
repair flags — without ever breaking the system.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .appimage_engine import USER_AGENT
from .models import AppItem, detect_aur_helper, detect_distro_family, get_distro_info


@dataclass
class DependencyResolutionOption:
    id: str
    title: str
    description: str
    risk: str = "safe"  # safe | moderate | caution
    recommended: bool = False
    action_kind: str = "cancel"  # enable_repo | community_dep | switch_alternate | repair_flag | proceed | cancel
    action_payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class DependencyCheckResult:
    ok: bool
    summary: str
    missing_deps: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    raw_output: str = ""
    options: list[DependencyResolutionOption] = field(default_factory=list)
    known_issues: list[dict[str, str]] = field(default_factory=list)


# Verified supplemental repositories across all 6 Linux distro families
SUPPLEMENTAL_REPOS: dict[str, list[dict[str, Any]]] = {
    "opensuse": [
        {
            "id": "packman-essentials",
            "name": "Packman Essentials (openSUSE)",
            "description": "Provides multimedia codecs (FFmpeg, H.264/HEVC, Mesa VA-API, VLC codecs) unavailable in default openSUSE OSS.",
            "keywords": ("libav", "ffmpeg", "x264", "x265", "vlc", "codec", "gstreamer", "mesa", "faad", "mp3", "hevc", "obs"),
            "url": "https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/Essentials/",
        },
        {
            "id": "games-tools",
            "name": "openSUSE games:tools Repository",
            "description": "Provides gaming overlays & utilities (MangoHud, GOverlay, GameMode, vkBasalt, ProtonUp).",
            "keywords": ("mangohud", "goverlay", "gamemode", "vkbasalt", "gamescope", "steam", "lutris", "proton"),
            "url": "https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/",
        },
        {
            "id": "multimedia-libs",
            "name": "openSUSE multimedia:libs Repository",
            "description": "Provides up-to-date audio/video libraries (PipeWire plugins, JACK, libavif, libjxl, Blender/Kdenlive libs).",
            "keywords": ("pipewire", "jack", "libavif", "libjxl", "libheif", "ladspa", "lv2", "sndfile", "mlt", "kdenlive"),
            "url": "https://download.opensuse.org/repositories/multimedia:/libs/openSUSE_Tumbleweed/",
        },
    ],
    "arch": [
        {
            "id": "arch-multilib",
            "name": "Arch / CachyOS [multilib] Repository",
            "description": "Enables 32-bit compatibility libraries (lib32-*) required by Steam, Wine, Proton, Lutris, and 32-bit games.",
            "keywords": ("lib32-", "steam", "wine", "proton", "lutris", "dxvk", "vkd3d", "multilib"),
            "url": "/etc/pacman.conf [multilib]",
        },
    ],
    "debian": [
        {
            "id": "ubuntu-universe-multiverse",
            "name": "Ubuntu universe & multiverse / Debian contrib & non-free",
            "description": "Enables community-maintained and non-free firmware/codec/driver packages often required by desktop & gaming apps.",
            "keywords": ("libav", "nvidia", "steam", "wine", "ffmpeg", "firmware", "rar", "unrar", "ttf-", "fonts-", "codec"),
            "url": "APT universe/multiverse/non-free",
        },
    ],
    "fedora": [
        {
            "id": "rpmfusion-free-nonfree",
            "name": "RPM Fusion Free & Nonfree (Fedora)",
            "description": "Official community repo for Fedora multimedia codecs, FFmpeg, Steam, NVIDIA drivers, and VA-API hardware acceleration.",
            "keywords": ("ffmpeg", "libav", "x264", "x265", "vlc", "steam", "nvidia", "mesa-va", "gstreamer", "codec", "obs"),
            "url": "https://rpmfusion.org/Configuration",
        },
    ],
    "gentoo": [
        {
            "id": "gentoo-guru",
            "name": "Gentoo GURU Community Overlay",
            "description": "Enables the official user-maintained Gentoo GURU overlay via eselect repository for newer desktop packages.",
            "keywords": ("",),
            "url": "https://wiki.gentoo.org/wiki/Project:GURU",
        },
    ],
    "slackware": [
        {
            "id": "slackware-sbo",
            "name": "SlackBuilds.org (SBo) Repository",
            "description": "Resolves missing third-party build dependencies via sboinstall/sbopkg from SlackBuilds.org.",
            "keywords": ("",),
            "url": "https://slackbuilds.org/",
        },
    ],
}


def _arch_multilib_enabled() -> bool:
    p = Path("/etc/pacman.conf")
    if not p.is_file():
        return True
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
        return bool(re.search(r"^\s*\[multilib\]", txt, re.M))
    except Exception:
        return True


def _zypper_repo_present(needle: str) -> bool:
    if not shutil.which("zypper"):
        return False
    try:
        r = subprocess.run(["zypper", "--non-interactive", "lr", "-u"], capture_output=True, text=True, timeout=8)
        return needle.lower() in r.stdout.lower()
    except Exception:
        return False


def _fedora_rpmfusion_present() -> bool:
    rd = Path("/etc/yum.repos.d")
    if not rd.is_dir():
        return False
    return any("rpmfusion" in f.name.lower() for f in rd.glob("*.repo"))


def _lookup_obs_provider(dep_name: str) -> list[str]:
    """Query openSUSE Build Service (via OPI proxy) to discover which OBS repo provides a missing dep."""
    clean = re.sub(r"[^A-Za-z0-9_.+-]", "", dep_name.split()[0])
    if len(clean) < 3:
        return []
    try:
        url = (
            "https://opi-proxy.opensuse.org/?obs_api_link=https://api.opensuse.org"
            f"&obs_instance=openSUSE&query={urllib.parse.quote(clean)}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as resp:
            xml_data = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(xml_data)
        projs = []
        for node in root.findall(".//binary"):
            proj = node.attrib.get("project", "").strip()
            if proj and not proj.startswith("home:") and proj not in projs:
                projs.append(proj)
            if len(projs) >= 3:
                break
        return projs
    except Exception:
        return []


def _match_supplemental_repos(family: str, missing_deps: list[str], pkg_name: str) -> list[dict[str, Any]]:
    hay = " ".join([pkg_name] + missing_deps).lower()
    matched = []
    for repo in SUPPLEMENTAL_REPOS.get(family, []):
        rid = repo["id"]
        # Skip repos already enabled on the system
        if rid == "arch-multilib" and _arch_multilib_enabled():
            continue
        if rid == "packman-essentials" and _zypper_repo_present("packman"):
            continue
        if rid == "games-tools" and _zypper_repo_present("games:/tools"):
            continue
        if rid == "rpmfusion-free-nonfree" and _fedora_rpmfusion_present():
            continue
        kws = repo.get("keywords") or ()
        if not kws or any(k == "" or k in hay for k in kws):
            matched.append(repo)
    return matched


def _append_universal_fallback_options(
    item: AppItem,
    family: str,
    missing_deps: list[str],
    conflicts: list[str],
    options: list[DependencyResolutionOption],
) -> None:
    """Add cross-repo, community fallback, Flatpak/AppImage escape hatch, and safe cancel options."""
    # 1. Supplemental repo options (YaST-style repo enablement!)
    for repo in _match_supplemental_repos(family, missing_deps, item.name):
        options.append(
            DependencyResolutionOption(
                id=f"enable_repo:{repo['id']}",
                title=f"Enable {repo['name']} & retry installation",
                description=repo["description"],
                risk="safe",
                recommended=(len(options) == 0),
                action_kind="enable_repo",
                action_payload={"repo_id": repo["id"], "repo_name": repo["name"], "retry_item": item},
            )
        )

    # 2. Live OBS provider lookup on openSUSE when a specific library is missing
    if family == "opensuse" and missing_deps:
        obs_projs = _lookup_obs_provider(missing_deps[0])
        if obs_projs:
            options.append(
                DependencyResolutionOption(
                    id=f"opi_dep:{missing_deps[0]}",
                    title=f"Search OPI / OBS ({obs_projs[0]}) for missing '{missing_deps[0]}'",
                    description=f"Found provider project(s) on openSUSE Build Service: {', '.join(obs_projs)}. Installs via OPI.",
                    risk="moderate",
                    recommended=(len(options) == 0),
                    action_kind="community_dep",
                    action_payload={"dep": missing_deps[0], "provider": obs_projs[0], "source_type": "opi"},
                )
            )

    # 3. Community package manager fallback for missing dep (AUR / Pacstall / SBo)
    if missing_deps:
        dep0 = re.split(r"[<>=:\s]+", missing_deps[0])[0].strip()
        if dep0 and family == "arch":
            aur_h = detect_aur_helper()
            options.append(
                DependencyResolutionOption(
                    id=f"aur_dep:{dep0}",
                    title=f"Build missing dependency '{dep0}' from AUR ({aur_h}) & retry",
                    description=f"Fetches '{dep0}' from the Arch User Repository via {aur_h}, then installs {item.name}.",
                    risk="moderate",
                    recommended=(len(options) == 0),
                    action_kind="community_dep",
                    action_payload={"dep": dep0, "source_type": "aur"},
                )
            )
        elif dep0 and family == "debian":
            options.append(
                DependencyResolutionOption(
                    id=f"pacstall_dep:{dep0}",
                    title=f"Install missing dependency '{dep0}' via Pacstall & retry",
                    description=f"Attempts to resolve '{dep0}' using Pacstall community pacscripts.",
                    risk="moderate",
                    action_kind="community_dep",
                    action_payload={"dep": dep0, "source_type": "pacstall"},
                )
            )
        elif dep0 and family == "slackware":
            options.append(
                DependencyResolutionOption(
                    id=f"sbo_dep:{dep0}",
                    title=f"Recursively build missing SlackBuilds deps ({', '.join(missing_deps[:4])}) via SBo",
                    description="Uses sboinstall -r / sbopkg to build required SlackBuilds dependencies in order before installing.",
                    risk="safe",
                    recommended=(len(options) == 0),
                    action_kind="community_dep",
                    action_payload={"dep": item.install_ref, "source_type": "sbo"},
                )
            )

    # 4. Self-contained Flatpak or AppImage escape hatch (ZERO system dependency conflicts!)
    for alt in item.alternates:
        if alt.source_type in ("flatpak", "appimage"):
            options.append(
                DependencyResolutionOption(
                    id=f"switch_alt:{alt.id}",
                    title=f"Install {item.name} as self-contained {alt.badge_meta['label']} instead (No dependency conflicts!)",
                    description=(
                        f"Bypasses host library conflicts completely by installing the sandboxed/portable "
                        f"{alt.badge_meta['label']} edition ({alt.repo_or_remote or alt.install_ref})."
                    ),
                    risk="safe",
                    recommended=(len(options) == 0),
                    action_kind="switch_alternate",
                    action_payload={"alternate": alt},
                )
            )
            break

    # 5. Distro-specific safe solver repair / vendor-change option (like YaST Solution 2)
    if conflicts or missing_deps:
        repair_map = {
            "opensuse": (
                "Allow vendor change (zypper --allow-vendor-change)",
                "Allows switching conflicting libraries between openSUSE OSS and Packman/third-party repos (standard YaST solution).",
                "rpm-install-vendor",
            ),
            "debian": (
                "Auto-repair broken APT dependencies (apt-get --fix-broken install)",
                "Runs dpkg --configure -a and apt-get -f install before retrying installation.",
                "apt-fix-and-install",
            ),
            "fedora": (
                "Allow replacing conflicting packages (dnf --allowerasing)",
                "Allows DNF to swap conflicting libraries (e.g., ffmpeg-free -> ffmpeg from RPM Fusion).",
                "dnf-install-erasing",
            ),
            "arch": (
                "Sync package databases & retry (pacman -Sy --needed)",
                "Refreshes stale Arch/CachyOS repo sync databases that commonly cause 404 or version-mismatch errors.",
                "pacman-sync-install",
            ),
        }
        if family in repair_map:
            r_title, r_desc, r_act = repair_map[family]
            options.append(
                DependencyResolutionOption(
                    id=f"repair:{r_act}",
                    title=r_title,
                    description=r_desc,
                    risk="caution",
                    action_kind="repair_flag",
                    action_payload={"helper_action": r_act, "pkg": item.install_ref},
                )
            )

    # 6. Always provide a 100% safe cancel option
    options.append(
        DependencyResolutionOption(
            id="cancel",
            title="Cancel installation — leave system untouched",
            description="Makes zero changes to your packages or repositories.",
            risk="safe",
            action_kind="cancel",
        )
    )


def _strip_dep_ver(spec: str) -> str:
    return re.split(r"[<>=:]+", str(spec or "").strip())[0].strip().lower()


def _read_pacman_local_db(local_dir: Path | None = None) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    """Read /var/lib/pacman/local/*/desc rapidly (zero root, ~15ms) for conflict detection."""
    db_root = local_dir or Path("/var/lib/pacman/local")
    installed: dict[str, dict[str, Any]] = {}
    providers: dict[str, list[str]] = {}
    if not db_root.is_dir():
        return installed, providers
    try:
        entries = list(db_root.iterdir())
    except Exception:
        return installed, providers
    for pkg_dir in entries:
        desc_f = pkg_dir / "desc"
        if not desc_f.is_file():
            continue
        try:
            txt = desc_f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        section = ""
        name = ""
        ver = ""
        desc = ""
        provs: list[str] = []
        confs: list[str] = []
        for raw_ln in txt.splitlines():
            ln = raw_ln.strip()
            if not ln:
                section = ""
                continue
            if ln.startswith("%") and ln.endswith("%"):
                section = ln
                continue
            if section == "%NAME%":
                name = ln
            elif section == "%VERSION%":
                ver = ln
            elif section == "%DESC%":
                desc = ln
            elif section == "%PROVIDES%":
                p = _strip_dep_ver(ln)
                if p:
                    provs.append(p)
            elif section == "%CONFLICTS%":
                c = _strip_dep_ver(ln)
                if c:
                    confs.append(c)
        if not name:
            continue
        nlow = name.lower()
        installed[nlow] = {
            "name": name,
            "version": ver,
            "desc": desc,
            "provides": provs,
            "conflicts": confs,
        }
        providers.setdefault(nlow, []).append(nlow)
        for p in provs:
            if nlow not in providers.setdefault(p, []):
                providers[p].append(nlow)
    return installed, providers


def _fetch_aur_pkg_info(pkg: str) -> dict[str, Any]:
    """Fetch AUR RPC v5 metadata (Conflicts, Provides, Replaces, Depends) for preflight."""
    try:
        url = f"https://aur.archlinux.org/rpc/v5/info?arg[]={urllib.parse.quote(pkg)}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read(200_000).decode("utf-8", errors="replace"))
        results = data.get("results") or []
        if results and isinstance(results[0], dict):
            return results[0]
    except Exception:
        pass
    # Offline/fallback via yay/paru -Si
    helper = detect_aur_helper()
    if shutil.which(helper):
        try:
            r = subprocess.run([helper, "-Si", pkg], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout:
                out: dict[str, Any] = {"Name": pkg}
                for key, field_name in (("Conflicts With", "Conflicts"), ("Provides", "Provides"), ("Replaces", "Replaces")):
                    m = re.search(rf"(?m)^{key}\s*:\s*(.+)$", r.stdout)
                    if m and m.group(1).strip().lower() != "none":
                        out[field_name] = [x.strip() for x in m.group(1).split() if x.strip()]
                return out
        except Exception:
            pass
    return {}


def _detect_arch_conflicts(
    item: AppItem,
    local_dir: Path | None = None,
    aur_info_override: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]], list[str], str]:
    """Detect forward & reverse package conflicts on Arch/CachyOS before downloading."""
    pkg = item.install_ref.strip()
    pkg_low = pkg.lower()
    installed, providers = _read_pacman_local_db(local_dir=local_dir)
    if not installed:
        return [], [], ""

    declared_conflicts: list[str] = []
    declared_provides: list[str] = [pkg_low]
    declared_replaces: list[str] = []
    raw_lines: list[str] = []

    if item.source_type == "aur":
        info = aur_info_override if aur_info_override is not None else _fetch_aur_pkg_info(pkg)
        if info:
            declared_conflicts = [_strip_dep_ver(x) for x in (info.get("Conflicts") or []) if _strip_dep_ver(x)]
            declared_provides.extend([_strip_dep_ver(x) for x in (info.get("Provides") or []) if _strip_dep_ver(x)])
            declared_replaces = [_strip_dep_ver(x) for x in (info.get("Replaces") or []) if _strip_dep_ver(x)]
            raw_lines.append(
                f"AUR {info.get('Name', pkg)} {info.get('Version', '')}: "
                f"Conflicts={info.get('Conflicts') or 'None'}, Provides={info.get('Provides') or 'None'}"
            )
    elif item.source_type == "pacman" and shutil.which("pacman"):
        try:
            r = subprocess.run(["pacman", "-Si", pkg], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout:
                for key, target_list in (
                    ("Conflicts With", declared_conflicts),
                    ("Provides", declared_provides),
                    ("Replaces", declared_replaces),
                ):
                    m = re.search(rf"(?m)^{key}\s*:\s*(.+)$", r.stdout)
                    if m and m.group(1).strip().lower() != "none":
                        for tok in m.group(1).split():
                            s = _strip_dep_ver(tok)
                            if s and s not in target_list:
                                target_list.append(s)
        except Exception:
            pass

    found_by_name: dict[str, dict[str, str]] = {}

    def _record(inst_key: str, why: str) -> None:
        if inst_key == pkg_low or inst_key in found_by_name or inst_key not in installed:
            return
        rec = installed[inst_key]
        found_by_name[inst_key] = {
            "installed_pkg": rec["name"],
            "installed_version": rec["version"],
            "installed_desc": rec["desc"],
            "reason": why,
        }

    # 1. Forward conflicts: target declares Conflicts / Replaces matching an installed package or its Provides
    for conf in declared_conflicts + declared_replaces:
        for inst_k in providers.get(conf, []):
            rec = installed.get(inst_k)
            if rec:
                _record(
                    inst_k,
                    f"'{pkg}' conflicts with already-installed '{rec['name']}' ({rec['version']})",
                )

    # 2. Reverse conflicts: an installed package declares Conflicts with target or target's Provides
    prov_set = set(declared_provides)
    for inst_k, rec in installed.items():
        if inst_k == pkg_low:
            continue
        for c in rec.get("conflicts") or []:
            if c in prov_set:
                _record(
                    inst_k,
                    f"Installed package '{rec['name']}' ({rec['version']}) conflicts with '{pkg}'",
                )
                break

    records = list(found_by_name.values())
    for r in records:
        raw_lines.append(f":: {r['reason']} — {r['installed_desc']}")
    return records, [], "\n".join(raw_lines)


def build_conflict_resolution_result(
    item: AppItem,
    conflict_records: list[dict[str, str]],
    raw_output: str = "",
) -> DependencyCheckResult:
    """Build a YaST-style interactive DependencyCheckResult for Arch/AUR package conflicts."""
    conflict_pkgs = [c["installed_pkg"] for c in conflict_records if c.get("installed_pkg")]
    conflict_lines = []
    for c in conflict_records:
        ver_s = f" ({c['installed_version']})" if c.get("installed_version") else ""
        desc_s = f" — {c['installed_desc']}" if c.get("installed_desc") else ""
        conflict_lines.append(f"{c['installed_pkg']}{ver_s}{desc_s}")

    names_str = ", ".join(conflict_pkgs) if conflict_pkgs else "installed conflicting package"
    options: list[DependencyResolutionOption] = [
        DependencyResolutionOption(
            id=f"replace_conflict:{'+'.join(conflict_pkgs)}",
            title=f"Replace installed '{names_str}' with '{item.name}' (Atomic Swap)",
            description=(
                f"Builds/fetches '{item.install_ref}' first, then atomically swaps out '{names_str}' "
                f"in a single pacman transaction (--useask / --ask 4). If the build fails, '{names_str}' stays untouched."
            ),
            risk="safe",
            recommended=True,
            action_kind="replace_conflict",
            action_payload={"conflict_pkgs": conflict_pkgs, "target_item": item},
        ),
    ]

    # Co-exist via sandboxed Flatpak or portable AppImage if an alternate format exists
    for alt in item.alternates:
        if alt.source_type in ("flatpak", "appimage"):
            options.append(
                DependencyResolutionOption(
                    id=f"switch_alt:{alt.id}",
                    title=f"Install {item.name} as {alt.badge_meta['label']} instead (Keep '{names_str}' side-by-side!)",
                    description=(
                        f"Avoids package replacement completely — keeps '{names_str}' installed and runs "
                        f"{item.name} independently as a self-contained {alt.badge_meta['label']}."
                    ),
                    risk="safe",
                    recommended=False,
                    action_kind="switch_alternate",
                    action_payload={"alternate": alt},
                )
            )
            break

    first_desc = conflict_records[0].get("installed_desc", "") if conflict_records else ""
    keep_desc = (
        f"You already have '{names_str}' installed"
        + (f" ({first_desc}). " if first_desc else ". ")
        + "Leaves your current installation untouched."
    )
    options.append(
        DependencyResolutionOption(
            id="keep_existing",
            title=f"Keep existing '{names_str}' — do not install '{item.name}'",
            description=keep_desc,
            risk="safe",
            recommended=False,
            action_kind="keep_existing",
            action_payload={"conflict_pkgs": conflict_pkgs},
        )
    )

    return DependencyCheckResult(
        ok=False,
        summary=(
            f"Package conflict detected: '{item.name}' conflicts with already-installed '{names_str}'. "
            "Choose how you would like Chameleon to resolve it:"
        ),
        missing_deps=[],
        conflicts=conflict_lines,
        raw_output=raw_output,
        options=options,
    )


def preflight_check_install(item: AppItem) -> DependencyCheckResult:
    """Run a non-destructive pre-install dependency & conflict check for any distro package."""
    stype = item.source_type
    # Flatpaks & AppImages are self-contained — no host dependency conflicts!
    if stype in ("flatpak", "appimage"):
        return DependencyCheckResult(ok=True, summary=f"Self-contained {stype} — no host dependency conflicts.")

    family = detect_distro_family()
    pkg = item.install_ref
    missing: list[str] = []
    conflicts: list[str] = []
    raw = ""

    try:
        if stype == "rpm" and shutil.which("zypper"):
            r = subprocess.run(
                ["zypper", "--non-interactive", "--no-refresh", "in", "--dry-run", pkg],
                capture_output=True,
                text=True,
                timeout=25,
            )
            raw = (r.stdout + "\n" + r.stderr).strip()
            if r.returncode != 0:
                for m in re.finditer(r"nothing provides '([^']+)'|nothing provides ([^\n]+?) needed by", raw):
                    dep = (m.group(1) or m.group(2) or "").strip()
                    if dep and dep not in missing:
                        missing.append(dep)
                for m in re.finditer(r"conflicts with ([^\n]+)|Problem:\s*([^\n]+)", raw):
                    c = (m.group(1) or m.group(2) or "").strip()
                    if c and c not in conflicts:
                        conflicts.append(c)
                if "not found in package names" in raw.lower() and pkg not in missing:
                    missing.append(pkg)

        elif stype == "aur" and family == "arch":
            conf_recs, _m, conf_raw = _detect_arch_conflicts(item)
            if conf_recs:
                return build_conflict_resolution_result(item, conf_recs, raw_output=conf_raw)
            return DependencyCheckResult(
                ok=True,
                summary=f"No installed package conflicts detected for AUR package '{pkg}'.",
                raw_output=conf_raw,
            )

        elif stype == "pacman" and shutil.which("pacman"):
            conf_recs, _m, conf_raw = _detect_arch_conflicts(item)
            if conf_recs:
                return build_conflict_resolution_result(item, conf_recs, raw_output=conf_raw)
            r = subprocess.run(
                ["pacman", "-Sp", "--print-format", "%n", pkg],
                capture_output=True,
                text=True,
                timeout=15,
            )
            raw = (r.stdout + "\n" + r.stderr).strip()
            if r.returncode != 0:
                for m in re.finditer(r"target not found:\s*(\S+)|unable to satisfy dependency '([^']+)'|cannot resolve \"([^\"]+)\"", raw):
                    dep = (m.group(1) or m.group(2) or m.group(3) or "").strip()
                    if dep and dep not in missing:
                        missing.append(dep)
                for m in re.finditer(r"are in conflict[^\n]*|breaks dependency[^\n]*", raw):
                    c = m.group(0).strip()
                    if c and c not in conflicts:
                        conflicts.append(c)

        elif stype == "apt" and shutil.which("apt-get"):
            r = subprocess.run(
                ["apt-get", "-s", "install", pkg],
                capture_output=True,
                text=True,
                timeout=20,
            )
            raw = (r.stdout + "\n" + r.stderr).strip()
            if r.returncode != 0:
                for m in re.finditer(r"Unable to locate package (\S+)|Depends:\s*([^\n]+?) but it is not", raw):
                    dep = (m.group(1) or m.group(2) or "").strip()
                    if dep and dep not in missing:
                        missing.append(dep)
                for m in re.finditer(r"(?:Conflicts|Breaks|unmet dependencies|broken packages)[^\n]*", raw, re.I):
                    c = m.group(0).strip()
                    if c and c not in conflicts:
                        conflicts.append(c)

        elif stype == "dnf" and shutil.which("dnf"):
            r = subprocess.run(
                ["dnf", "install", "--assumeno", pkg],
                capture_output=True,
                text=True,
                timeout=25,
            )
            raw = (r.stdout + "\n" + r.stderr).strip()
            # Note: --assumeno exits 1 on normal confirmation prompt; only treat real solver errors as failure!
            has_err = any(
                k in raw.lower()
                for k in ("nothing provides", "conflicting requests", "no match for argument", "problem:", "cannot install")
            )
            if has_err:
                for m in re.finditer(r"nothing provides ([^\n]+?) needed by|No match for argument:\s*(\S+)", raw):
                    dep = (m.group(1) or m.group(2) or "").strip()
                    if dep and dep not in missing:
                        missing.append(dep)
                for m in re.finditer(r"(?:Problem \d+:|conflicting requests|cannot install)[^\n]*", raw, re.I):
                    c = m.group(0).strip()
                    if c and c not in conflicts:
                        conflicts.append(c)

        elif stype in ("portage", "guru") and shutil.which("emerge"):
            r = subprocess.run(
                ["emerge", "-p", "--color=n", pkg],
                capture_output=True,
                text=True,
                timeout=30,
            )
            raw = (r.stdout + "\n" + r.stderr).strip()
            if r.returncode != 0:
                for m in re.finditer(r"there are no ebuilds to satisfy \"([^\"]+)\"", raw):
                    if m.group(1) not in missing:
                        missing.append(m.group(1))
                for m in re.finditer(r"(?:slot conflict|masked by|blocks)[^\n]*", raw, re.I):
                    if m.group(0).strip() not in conflicts:
                        conflicts.append(m.group(0).strip())

        elif stype == "sbo" and item.dependencies:
            inst_dir = Path("/var/log/packages")
            inst_names = set()
            if inst_dir.is_dir():
                for p in inst_dir.iterdir():
                    inst_names.add(p.name.rsplit("-", 3)[0].lower())
            for req in item.dependencies:
                if req.lower() not in inst_names:
                    missing.append(req)
            if missing:
                raw = f"Missing SlackBuilds.org REQUIRES: {', '.join(missing)}"
    except Exception:
        return DependencyCheckResult(ok=True, summary="Dependency preflight skipped (offline or solver busy).")

    if not missing and not conflicts:
        return DependencyCheckResult(ok=True, summary="All dependencies resolved cleanly — ready to install.", raw_output=raw)

    options: list[DependencyResolutionOption] = []
    _append_universal_fallback_options(item, family, missing, conflicts, options)

    parts = []
    if missing:
        parts.append(f"{len(missing)} missing dependency(ies)")
    if conflicts:
        parts.append(f"{len(conflicts)} conflict(s)")
    summary = f"Dependency preflight found {' and '.join(parts)} for {item.name}."
    return DependencyCheckResult(
        ok=False,
        summary=summary,
        missing_deps=missing,
        conflicts=conflicts,
        raw_output=raw,
        options=options,
    )
