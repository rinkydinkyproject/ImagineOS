"""Multi-Distro Package Backends for Debian/Ubuntu (APT + Pacstall), Fedora (DNF + COPR),
Gentoo (Portage + GURU), and Slackware (slackpkg + SlackBuilds SBo).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .appimage_engine import USER_AGENT
from .models import CACHE_DIR, AppItem, UpdateItem, get_distro_info, get_system_arch


# ==============================================================================
# A. Debian / Ubuntu (APT + Pacstall)
# ==============================================================================
def _installed_dpkg_set() -> dict[str, str]:
    if not shutil.which("dpkg-query"):
        return {}
    try:
        r = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\n"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = {}
        for line in r.stdout.splitlines():
            if "\t" in line:
                n, v = line.split("\t", 1)
                out[n.strip()] = v.strip()
        return out
    except Exception:
        return {}


def search_apt(query: str, limit: int = 35) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("apt-cache"):
        return []
    installed = _installed_dpkg_set()
    d = get_distro_info()
    items: list[AppItem] = []
    try:
        r = subprocess.run(["apt-cache", "search", q], capture_output=True, text=True, timeout=15)
        qlow = q.lower()
        parsed = []
        for line in r.stdout.splitlines():
            if " - " not in line:
                continue
            pkg, desc = line.split(" - ", 1)
            pkg, desc = pkg.strip(), desc.strip()
            if not pkg or pkg.endswith(("-dev", "-doc", "-dbg", "-dbgsym")):
                continue
            rank = 0 if pkg.lower() == qlow else (1 if pkg.lower().startswith(qlow) else 2)
            parsed.append((rank, pkg, desc))
        parsed.sort(key=lambda x: (x[0], x[1].lower()))
        for _, pkg, desc in parsed[:limit]:
            inst_ver = installed.get(pkg, "")
            items.append(
                AppItem(
                    id=f"apt:{pkg}",
                    name=pkg,
                    summary=desc or f"APT package ({pkg})",
                    version=inst_ver or "APT Repo",
                    source_type="apt",
                    source_label=f"{d['native_label']} · APT",
                    repo_or_remote="APT",
                    install_ref=pkg,
                    installed=bool(inst_ver),
                    icon_name=pkg,
                    downloads_label="Official · APT",
                    verified=True,
                    arch=get_system_arch(),
                )
            )
    except Exception:
        pass
    return items


def list_installed_apt(filter_q: str = "", limit: int = 250) -> list[AppItem]:
    if not shutil.which("dpkg-query"):
        return []
    d = get_distro_info()
    qlow = filter_q.lower().strip()
    items: list[AppItem] = []
    try:
        r = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${binary:Summary}\n"],
            capture_output=True,
            text=True,
            timeout=12,
        )
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            pkg, ver = parts[0].strip(), parts[1].strip()
            desc = parts[2].strip() if len(parts) > 2 else ""
            if qlow and qlow not in pkg.lower() and qlow not in desc.lower():
                continue
            items.append(
                AppItem(
                    id=f"apt:{pkg}",
                    name=pkg,
                    summary=desc or f"Installed APT package ({pkg})",
                    version=ver,
                    source_type="apt",
                    source_label=f"{d['native_label']} · APT",
                    repo_or_remote="APT",
                    install_ref=pkg,
                    installed=True,
                    icon_name=pkg,
                    verified=True,
                )
            )
    except Exception:
        pass
    items.sort(key=lambda x: x.name.lower())
    return items[:limit]


def check_apt_updates() -> list[UpdateItem]:
    if not shutil.which("apt"):
        return []
    updates: list[UpdateItem] = []
    try:
        r = subprocess.run(["apt", "list", "--upgradable"], capture_output=True, text=True, timeout=20)
        for line in r.stdout.splitlines():
            if "/" not in line or "upgradable" not in line:
                continue
            m = re.match(r"^([^/]+)/\S+\s+(\S+).*\[upgradable from:\s*([^\]]+)\]", line)
            if m:
                updates.append(
                    UpdateItem(
                        id=f"apt:{m.group(1)}",
                        name=m.group(1),
                        source_type="apt",
                        source_label="Debian / Ubuntu (APT)",
                        current_version=m.group(3).strip(),
                        new_version=m.group(2).strip(),
                        install_ref=m.group(1),
                    )
                )
    except Exception:
        pass
    return updates


def list_apt_repos() -> list[dict[str, str]]:
    repos: list[dict[str, str]] = []
    sources_files = [Path("/etc/apt/sources.list")]
    sd = Path("/etc/apt/sources.list.d")
    if sd.is_dir():
        sources_files.extend(sorted(sd.glob("*.list")))
        sources_files.extend(sorted(sd.glob("*.sources")))
    for sf in sources_files:
        if not sf.is_file():
            continue
        try:
            for line in sf.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s.startswith("deb "):
                    parts = s.split()
                    url = next((p for p in parts[1:] if p.startswith("http")), "")
                    if url:
                        repos.append({"alias": sf.name, "name": sf.stem, "enabled": True, "priority": "APT", "url": url})
                elif s.startswith("URIs:"):
                    url = s.split(":", 1)[1].strip()
                    repos.append({"alias": sf.name, "name": sf.stem, "enabled": True, "priority": "DEB822", "url": url})
        except Exception:
            pass
    return repos


def get_apt_dependencies(pkg: str) -> tuple[list[str], list[str], str]:
    req, opt = [], []
    if shutil.which("apt-cache"):
        try:
            r = subprocess.run(["apt-cache", "depends", "--no-breaks", "--no-conflicts", "--no-replaces", pkg], capture_output=True, text=True, timeout=8)
            for line in r.stdout.splitlines():
                s = line.strip()
                if s.startswith("Depends:"):
                    req.append(s.split(":", 1)[1].strip())
                elif s.startswith(("Recommends:", "Suggests:")):
                    opt.append(s)
        except Exception:
            pass
    return req[:28], opt[:15], "Native Debian / Ubuntu APT package"


def search_pacstall(query: str, limit: int = 25) -> list[AppItem]:
    """Search Pacstall (AUR-like community package manager for Debian/Ubuntu)."""
    q = query.strip()
    if not q:
        return []
    qlow = q.lower()
    names: list[str] = []

    # 1) Try local pacstall CLI if installed
    if shutil.which("pacstall"):
        try:
            r = subprocess.run(["pacstall", "-S", q], capture_output=True, text=True, timeout=15)
            for line in r.stdout.splitlines():
                clean = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
                m = re.match(r"^([A-Za-z0-9._+-]+)\s*@", clean)
                if m:
                    names.append(m.group(1))
        except Exception:
            pass

    # 2) Fallback / enrichment from cached Pacstall official packagelist
    if not names:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_f = CACHE_DIR / "pacstall-packagelist.txt"
        raw = ""
        if cache_f.is_file() and (time.time() - cache_f.stat().st_mtime) < 86400:
            raw = cache_f.read_text(encoding="utf-8", errors="ignore")
        else:
            try:
                req = urllib.request.Request(
                    "https://raw.githubusercontent.com/pacstall/pacstall-programs/master/packagelist",
                    headers={"User-Agent": USER_AGENT},
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                if raw:
                    cache_f.write_text(raw, encoding="utf-8")
            except Exception:
                raw = ""
        for ln in raw.splitlines():
            p = ln.strip()
            if p and qlow in p.lower():
                names.append(p)

    installed_ps = set()
    if shutil.which("pacstall"):
        try:
            r = subprocess.run(["pacstall", "-L"], capture_output=True, text=True, timeout=8)
            installed_ps = {x.strip() for x in r.stdout.splitlines() if x.strip()}
        except Exception:
            pass

    names = sorted(dict.fromkeys(names), key=lambda n: (0 if n.lower() == qlow else (1 if n.lower().startswith(qlow) else 2), n.lower()))
    items: list[AppItem] = []
    for p in names[:limit]:
        items.append(
            AppItem(
                id=f"pacstall:{p}",
                name=p,
                summary=f"Pacstall community pacscript package ({p}) for Debian/Ubuntu",
                version="Pacstall",
                source_type="pacstall",
                source_label="Pacstall · Community",
                repo_or_remote="Pacstall",
                install_ref=p,
                installed=p in installed_ps,
                homepage_url=f"https://pacstall.dev/packages/{p}",
                icon_name=re.sub(r"-(bin|deb|app|git)$", "", p.lower()),
                rating=4.5,
                downloads_label="Pacstall",
                arch=get_system_arch(),
            )
        )
    return items


def check_pacstall_updates() -> list[UpdateItem]:
    if not shutil.which("pacstall"):
        return []
    updates: list[UpdateItem] = []
    try:
        r = subprocess.run(["pacstall", "-Up", "--dry-run"], capture_output=True, text=True, timeout=20)
        for line in r.stdout.splitlines():
            clean = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
            m = re.match(r"^([A-Za-z0-9._+-]+)\s+.*?(\S+)\s*->\s*(\S+)", clean)
            if m:
                updates.append(
                    UpdateItem(
                        id=f"pacstall:{m.group(1)}",
                        name=m.group(1),
                        source_type="pacstall",
                        source_label="Pacstall (Community)",
                        current_version=m.group(2),
                        new_version=m.group(3),
                        install_ref=m.group(1),
                    )
                )
    except Exception:
        pass
    return updates


# ==============================================================================
# B. Fedora / RHEL / Nobara / Bazzite (DNF / rpm-ostree + COPR)
# ==============================================================================
def _installed_rpm_dict() -> dict[str, str]:
    if not shutil.which("rpm"):
        return {}
    try:
        r = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}\n"], capture_output=True, text=True, timeout=10)
        out = {}
        for line in r.stdout.splitlines():
            if "\t" in line:
                n, v = line.split("\t", 1)
                out[n.strip()] = v.strip()
        return out
    except Exception:
        return {}


def search_dnf(query: str, limit: int = 35) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("dnf"):
        return []
    installed = _installed_rpm_dict()
    d = get_distro_info()
    items: list[AppItem] = []
    seen = set()
    try:
        r = subprocess.run(["dnf", "-q", "search", q], capture_output=True, text=True, timeout=20)
        for line in r.stdout.splitlines():
            s = line.strip()
            if not s or s.startswith(("=", "Matched", "Name ", "Last metadata")) or " : " not in s:
                continue
            left, desc = s.split(" : ", 1)
            pkg = left.strip().rsplit(".", 1)[0]
            if not pkg or pkg in seen or pkg.endswith(("-devel", "-debuginfo", "-debugsource")):
                continue
            seen.add(pkg)
            inst_ver = installed.get(pkg, "")
            items.append(
                AppItem(
                    id=f"dnf:{pkg}",
                    name=pkg,
                    summary=desc.strip() or f"Fedora DNF package ({pkg})",
                    version=inst_ver or "Fedora Repo",
                    source_type="dnf",
                    source_label=f"{d['native_label']} · DNF",
                    repo_or_remote="Fedora",
                    install_ref=pkg,
                    installed=bool(inst_ver),
                    icon_name=pkg,
                    downloads_label="Official · DNF",
                    verified=True,
                    arch=get_system_arch(),
                )
            )
    except Exception:
        pass
    return items[:limit]


def check_dnf_updates() -> list[UpdateItem]:
    if not shutil.which("dnf"):
        return []
    installed = _installed_rpm_dict()
    updates: list[UpdateItem] = []
    try:
        r = subprocess.run(["dnf", "-q", "check-update"], capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 3 and "." in parts[0] and not line.startswith(("Obsoleting", "Security")):
                pkg = parts[0].rsplit(".", 1)[0]
                updates.append(
                    UpdateItem(
                        id=f"dnf:{pkg}",
                        name=pkg,
                        source_type="dnf",
                        source_label=f"Fedora DNF ({parts[2]})",
                        current_version=installed.get(pkg, "installed"),
                        new_version=parts[1],
                        install_ref=pkg,
                    )
                )
    except Exception:
        pass
    return updates


def list_dnf_repos() -> list[dict[str, str]]:
    if not shutil.which("dnf"):
        return []
    repos = []
    try:
        r = subprocess.run(["dnf", "-q", "repolist", "--enabled"], capture_output=True, text=True, timeout=15)
        for line in r.stdout.splitlines()[1:]:
            parts = line.split(None, 1)
            if len(parts) == 2:
                repos.append({"alias": parts[0], "name": parts[1].strip(), "enabled": True, "priority": "DNF", "url": f"dnf:{parts[0]}"})
    except Exception:
        pass
    return repos


def get_dnf_dependencies(pkg: str) -> tuple[list[str], list[str], str]:
    req = []
    if shutil.which("dnf"):
        try:
            r = subprocess.run(["dnf", "-q", "repoquery", "--requires", "--resolve", pkg], capture_output=True, text=True, timeout=12)
            for line in r.stdout.splitlines():
                s = line.strip()
                if s:
                    req.append(s.rsplit("-", 2)[0] if "-" in s else s)
        except Exception:
            pass
    return list(dict.fromkeys(req))[:28], [], "Native Fedora DNF / RPM package"


def search_copr(query: str, limit: int = 20) -> list[AppItem]:
    """Search Fedora COPR community repositories via official COPR API v3."""
    q = query.strip()
    if not q:
        return []
    items: list[AppItem] = []
    try:
        url = f"https://copr.fedorainfracloud.org/api_3/project/search?query={urllib.parse.quote(q)}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for proj in (data.get("items") or [])[:limit]:
            full = str(proj.get("full_name") or "")
            name = str(proj.get("name") or full)
            desc = str(proj.get("description") or f"Fedora COPR repository ({full})").strip()
            if not full:
                continue
            owner = str(proj.get("ownername") or full.split("/")[0])
            hp = str(proj.get("homepage") or "")
            items.append(
                AppItem(
                    id=f"copr:{full}",
                    name=name,
                    summary=desc[:140],
                    version="COPR",
                    source_type="copr",
                    source_label=f"COPR · {full}",
                    repo_or_remote=full,
                    install_ref=full,
                    installed=False,
                    homepage_url=hp or f"https://copr.fedorainfracloud.org/coprs/{full}/",
                    icon_name=name.lower(),
                    developer=owner,
                    rating=4.3,
                    downloads_label="Fedora COPR",
                    arch=get_system_arch(),
                    repo_maintainer=f"{owner} (COPR {full})",
                    owner_mismatch=True,
                    extra={"copr_pkg": name},
                )
            )
    except Exception:
        pass
    return items


# ==============================================================================
# C. Gentoo (Portage + GURU Community Overlay)
# ==============================================================================
def list_installed_portage(filter_q: str = "", limit: int = 250) -> list[AppItem]:
    vdb = Path("/var/db/pkg")
    if not vdb.is_dir():
        return []
    qlow = filter_q.lower().strip()
    items: list[AppItem] = []
    for cat_dir in sorted(vdb.iterdir()):
        if not cat_dir.is_dir():
            continue
        for pkg_dir in sorted(cat_dir.iterdir()):
            if not pkg_dir.is_dir():
                continue
            atom = f"{cat_dir.name}/{pkg_dir.name}"
            if qlow and qlow not in atom.lower():
                continue
            m = re.match(r"^(.+?)-(\d.*)$", pkg_dir.name)
            pname = m.group(1) if m else pkg_dir.name
            pver = m.group(2) if m else "installed"
            desc = ""
            df = pkg_dir / "DESCRIPTION"
            if df.is_file():
                desc = df.read_text(encoding="utf-8", errors="ignore").strip()
            items.append(
                AppItem(
                    id=f"portage:{cat_dir.name}/{pname}",
                    name=pname,
                    summary=desc or f"Gentoo Portage package ({cat_dir.name}/{pname})",
                    version=pver,
                    source_type="portage",
                    source_label=f"Gentoo · {cat_dir.name}",
                    repo_or_remote=cat_dir.name,
                    install_ref=f"{cat_dir.name}/{pname}",
                    installed=True,
                    icon_name=pname,
                    verified=True,
                )
            )
    items.sort(key=lambda x: x.name.lower())
    return items[:limit]


def search_portage(query: str, limit: int = 30) -> list[AppItem]:
    q = query.strip()
    if not q or not (shutil.which("eix") or shutil.which("emerge")):
        return []
    items: list[AppItem] = []
    try:
        if shutil.which("eix"):
            r = subprocess.run(["eix", "--compact", "--nocolor", q], capture_output=True, text=True, timeout=15)
            for line in r.stdout.splitlines():
                m = re.match(r"^\[([IU]?)\]\s+([A-Za-z0-9_+.-]+/[A-Za-z0-9_+.-]+)\s+\(([^)]*)\):\s*(.*)$", line.strip())
                if m:
                    atom = m.group(2)
                    pname = atom.split("/", 1)[1]
                    items.append(
                        AppItem(
                            id=f"portage:{atom}",
                            name=pname,
                            summary=m.group(4).strip() or f"Gentoo package ({atom})",
                            version=m.group(3).split()[0] if m.group(3) else "Portage",
                            source_type="portage",
                            source_label=f"Gentoo · {atom.split('/')[0]}",
                            repo_or_remote=atom.split("/")[0],
                            install_ref=atom,
                            installed=(m.group(1) == "I"),
                            icon_name=pname,
                            verified=True,
                        )
                    )
        else:
            r = subprocess.run(["emerge", "--search", "--nocolor", q], capture_output=True, text=True, timeout=25)
            cur_atom = ""
            cur_ver = ""
            cur_desc = ""
            cur_inst = False
            for line in r.stdout.splitlines():
                if line.startswith("*  "):
                    if cur_atom:
                        pname = cur_atom.split("/", 1)[-1]
                        items.append(
                            AppItem(
                                id=f"portage:{cur_atom}",
                                name=pname,
                                summary=cur_desc or f"Gentoo package ({cur_atom})",
                                version=cur_ver or "Portage",
                                source_type="portage",
                                source_label=f"Gentoo · {cur_atom.split('/')[0]}",
                                repo_or_remote=cur_atom.split("/")[0],
                                install_ref=cur_atom,
                                installed=cur_inst,
                                icon_name=pname,
                                verified=True,
                            )
                        )
                    cur_atom = line[3:].strip().split()[0]
                    cur_ver, cur_desc, cur_inst = "", "", False
                elif "Latest version available:" in line:
                    cur_ver = line.split(":", 1)[1].strip()
                elif "Latest version installed:" in line:
                    cur_inst = "[ Not Installed ]" not in line
                elif "Description:" in line:
                    cur_desc = line.split(":", 1)[1].strip()
    except Exception:
        pass
    return items[:limit]


def search_guru(query: str, limit: int = 20) -> list[AppItem]:
    """Search Gentoo GURU community overlay (via eix or online GitHub GURU mirror index)."""
    q = query.strip()
    if not q:
        return []
    items: list[AppItem] = []
    if shutil.which("eix"):
        try:
            r = subprocess.run(["eix", "--in-overlay", "guru", "--compact", "--nocolor", q], capture_output=True, text=True, timeout=12)
            for line in r.stdout.splitlines():
                m = re.match(r"^\[([IU]?)\]\s+([A-Za-z0-9_+.-]+/[A-Za-z0-9_+.-]+)\s+\(([^)]*)\):\s*(.*)$", line.strip())
                if m:
                    atom = m.group(2)
                    pname = atom.split("/", 1)[1]
                    items.append(
                        AppItem(
                            id=f"guru:{atom}",
                            name=pname,
                            summary=m.group(4).strip() or f"Gentoo GURU community overlay ({atom})",
                            version=m.group(3).split()[0] if m.group(3) else "GURU",
                            source_type="guru",
                            source_label="GURU · Community Overlay",
                            repo_or_remote="guru",
                            install_ref=atom,
                            installed=(m.group(1) == "I"),
                            homepage_url=f"https://gpo.zugaina.org/{atom}",
                            icon_name=pname,
                            rating=4.3,
                            downloads_label="Gentoo GURU",
                        )
                    )
        except Exception:
            pass
    return items[:limit]


def check_portage_updates() -> list[UpdateItem]:
    if not shutil.which("emerge"):
        return []
    updates: list[UpdateItem] = []
    try:
        r = subprocess.run(["emerge", "-puDN", "--color=n", "@world"], capture_output=True, text=True, timeout=45)
        for line in r.stdout.splitlines():
            m = re.match(r"^\[ebuild\s+U[^\]]*\]\s+([A-Za-z0-9_+.-]+/[A-Za-z0-9_+.-]+)-(\d\S*)\s+\[([^\]]+)\]", line.strip())
            if m:
                updates.append(
                    UpdateItem(
                        id=f"portage:{m.group(1)}",
                        name=m.group(1).split("/", 1)[1],
                        source_type="portage",
                        source_label="Gentoo Portage",
                        current_version=m.group(3).split(":")[0],
                        new_version=m.group(2).split(":")[0],
                        install_ref=m.group(1),
                    )
                )
    except Exception:
        pass
    return updates


# ==============================================================================
# D. Slackware (slackpkg + SlackBuilds.org SBo)
# ==============================================================================
def list_installed_slackpkg(filter_q: str = "", limit: int = 250) -> list[AppItem]:
    pkg_dir = Path("/var/log/packages")
    if not pkg_dir.is_dir():
        return []
    qlow = filter_q.lower().strip()
    items: list[AppItem] = []
    for p in sorted(pkg_dir.iterdir()):
        if not p.is_file():
            continue
        parts = p.name.rsplit("-", 3)
        pname = parts[0] if len(parts) >= 4 else p.name
        pver = parts[1] if len(parts) >= 4 else "installed"
        if qlow and qlow not in pname.lower():
            continue
        items.append(
            AppItem(
                id=f"slackpkg:{pname}",
                name=pname,
                summary=f"Installed Slackware package ({p.name})",
                version=pver,
                source_type="slackpkg",
                source_label="Slackware",
                repo_or_remote="Slackware",
                install_ref=pname,
                installed=True,
                icon_name=pname,
                verified=True,
            )
        )
    return items[:limit]


def search_slackpkg(query: str, limit: int = 30) -> list[AppItem]:
    q = query.strip()
    if not q or not shutil.which("slackpkg"):
        return []
    items: list[AppItem] = []
    try:
        r = subprocess.run(["slackpkg", "-batch=on", "search", q], capture_output=True, text=True, timeout=20)
        for line in r.stdout.splitlines():
            m = re.match(r"^\[\s*(installed|uninstalled|upgrade)\s*\]\s*-\s*(\S+)", line.strip(), re.I)
            if m:
                status, full = m.group(1).lower(), m.group(2)
                parts = full.rsplit("-", 3)
                pname = parts[0] if len(parts) >= 4 else full
                pver = parts[1] if len(parts) >= 4 else "Slackware"
                items.append(
                    AppItem(
                        id=f"slackpkg:{pname}",
                        name=pname,
                        summary=f"Official Slackware package ({full})",
                        version=pver,
                        source_type="slackpkg",
                        source_label="Slackware · Official",
                        repo_or_remote="Slackware",
                        install_ref=pname,
                        installed=(status == "installed"),
                        icon_name=pname,
                        verified=True,
                    )
                )
    except Exception:
        pass
    return items[:limit]


def search_sbo(query: str, limit: int = 25) -> list[AppItem]:
    """Search SlackBuilds.org (SBo) community scripts using cached SLACKBUILDS.TXT index."""
    q = query.strip()
    if not q:
        return []
    qlow = q.lower()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_f = CACHE_DIR / "slackbuilds-index.txt"
    raw = ""
    if cache_f.is_file() and (time.time() - cache_f.stat().st_mtime) < 86400:
        raw = cache_f.read_text(encoding="utf-8", errors="ignore")
    else:
        for url in (
            "https://slackbuilds.org/slackbuilds/15.0/SLACKBUILDS.TXT",
            "https://raw.githubusercontent.com/Ponce/slackbuilds/current/SLACKBUILDS.TXT",
        ):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                if raw:
                    cache_f.write_text(raw, encoding="utf-8")
                    break
            except Exception:
                continue

    items: list[AppItem] = []
    if not raw:
        return items
    for block in raw.split("\n\n"):
        rec = {}
        for ln in block.splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                rec[k.strip()] = v.strip()
        name = rec.get("SLACKBUILD NAME", "")
        desc = rec.get("SLACKBUILD SHORT DESCRIPTION", "")
        if not name or (qlow not in name.lower() and qlow not in desc.lower()):
            continue
        ver = rec.get("SLACKBUILD VERSION", "SBo")
        loc = rec.get("SLACKBUILD LOCATION", "").lstrip("./")
        reqs = [x for x in rec.get("SLACKBUILD REQUIRES", "").split() if x and x != "%README%"]
        items.append(
            AppItem(
                id=f"sbo:{name}",
                name=name,
                summary=desc or f"SlackBuilds.org community script ({loc or name})",
                version=ver,
                source_type="sbo",
                source_label="SlackBuilds · SBo",
                repo_or_remote=loc.split("/")[0] if "/" in loc else "SBo",
                install_ref=name,
                installed=False,
                homepage_url=f"https://slackbuilds.org/repository/15.0/{loc}/" if loc else "https://slackbuilds.org/",
                icon_name=name.lower(),
                dependencies=reqs,
                rating=4.4,
                downloads_label="SlackBuilds.org",
            )
        )
        if len(items) >= limit:
            break
    return items
