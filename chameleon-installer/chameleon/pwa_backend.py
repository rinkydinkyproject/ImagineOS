"""Unified Progressive Web App (PWA) Engine & Curated Storefront for Chameleon Installer.

Supports installing PWAs from Chameleon's localized/refreshable catalog OR any custom URL
using either of two independent browser backends:
  - **Helium** (Chromium-based): isolated `--user-data-dir` + `--app=<url>` standalone app window
  - **LibreWolf** (Firefox-based): isolated `--no-remote --profile` + chromeless SSB `userChrome.css`

If the chosen backend (Helium or LibreWolf) is not yet installed on the system, Chameleon
automatically installs the required backend dependency BEFORE creating the PWA so every PWA
works seamlessly out of the box on ImagineOS and any other Linux distro.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .appimage_engine import install_appimage
from .metadata import fetch_cached_image, resolve_origin_icon_url
from .models import CACHE_DIR, USER_DESKTOP_DIR, AppItem, detect_distro_family, get_system_arch, load_config

PWA_DATA_DIR = Path(os.path.expanduser("~/.local/share/chameleon-pwas"))
PWA_PROFILES_DIR = PWA_DATA_DIR / "profiles"
PWA_ICONS_DIR = PWA_DATA_DIR / "icons"
PWA_REGISTRY_FILE = PWA_DATA_DIR / "registry.json"

PWA_CATALOG_REMOTE_URL = (
    "https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/chameleon-installer/pwa-catalog.json"
)
PWA_CATALOG_CACHE = CACHE_DIR / "pwa_catalog_remote.json"

_BUILTIN_FALLBACK_PWAS: list[dict[str, Any]] = [
    {"id": "photopea", "name": "Photopea", "url": "https://www.photopea.com/", "category": "create", "summary": "Photoshop-compatible photo & PSD editor in a standalone window", "developer": "Ivan Kutskir", "rating": 4.9, "featured": True},
    {"id": "excalidraw", "name": "Excalidraw", "url": "https://excalidraw.com/", "category": "create", "summary": "Virtual hand-drawn whiteboard & diagramming studio", "developer": "Excalidraw", "rating": 4.8, "featured": True},
    {"id": "geforce-now", "name": "NVIDIA GeForce NOW", "url": "https://play.geforcenow.com/", "category": "play", "summary": "Stream your Steam, Epic & GOG library in high-FPS cloud gaming", "developer": "NVIDIA", "rating": 4.8, "featured": True},
    {"id": "xbox-cloud", "name": "Xbox Cloud Gaming", "url": "https://www.xbox.com/play", "category": "play", "summary": "Play Xbox Game Pass titles in a standalone window", "developer": "Microsoft", "rating": 4.7, "featured": True},
    {"id": "proton-mail", "name": "Proton Mail", "url": "https://mail.proton.me/", "category": "work", "summary": "End-to-end encrypted private email by Proton AG", "developer": "Proton AG", "rating": 4.9, "featured": True},
    {"id": "notion", "name": "Notion", "url": "https://www.notion.so/", "category": "work", "summary": "All-in-one workspace for notes, docs & project boards", "developer": "Notion Labs", "rating": 4.8, "featured": True},
    {"id": "spotify-web", "name": "Spotify", "url": "https://open.spotify.com/", "category": "work", "summary": "Music streaming & podcasts in a standalone window", "developer": "Spotify AB", "rating": 4.8, "featured": True},
    {"id": "github", "name": "GitHub", "url": "https://github.com/", "category": "develop", "summary": "Code hosting, pull requests, Actions & issue tracking", "developer": "GitHub", "rating": 4.9, "featured": True},
    {"id": "devdocs", "name": "DevDocs", "url": "https://devdocs.io/", "category": "develop", "summary": "Fast offline-ready API documentation across 100+ languages", "developer": "freeCodeCamp", "rating": 4.9, "featured": True},
]


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:48] or "webapp"


def _bundled_catalog_path() -> Path | None:
    for cand in (
        Path(__file__).resolve().parent.parent / "pwa-catalog.json",
        Path("/usr/lib/chameleon-installer/pwa-catalog.json"),
    ):
        if cand.is_file():
            return cand
    return None


def load_pwa_catalog(allow_remote: bool = False, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Load localized curated PWA catalog (bundled JSON + optional remote refresh cache)."""
    items: list[dict[str, Any]] = []
    if allow_remote:
        fresh = (
            not force_refresh
            and PWA_CATALOG_CACHE.is_file()
            and (time.time() - PWA_CATALOG_CACHE.stat().st_mtime) < 24 * 3600
        )
        if not fresh:
            try:
                req = urllib.request.Request(
                    PWA_CATALOG_REMOTE_URL,
                    headers={"User-Agent": "ChameleonInstaller/0.9 (+https://imagineos.net)"},
                )
                with urllib.request.urlopen(req, timeout=6) as resp:
                    raw = resp.read(256_000).decode("utf-8", errors="replace")
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and isinstance(parsed.get("pwas"), list) and parsed["pwas"]:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    PWA_CATALOG_CACHE.write_text(raw, encoding="utf-8")
            except Exception:
                pass
    for src_path in (PWA_CATALOG_CACHE, _bundled_catalog_path()):
        if src_path and src_path.is_file():
            try:
                parsed = json.loads(src_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and isinstance(parsed.get("pwas"), list) and parsed["pwas"]:
                    items = [x for x in parsed["pwas"] if isinstance(x, dict) and x.get("url")]
                    break
            except Exception:
                continue
    return items or list(_BUILTIN_FALLBACK_PWAS)


def load_installed_pwa_registry(registry_path: Path | None = None) -> dict[str, dict[str, Any]]:
    p = registry_path or PWA_REGISTRY_FILE
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_installed_pwa_registry(reg: dict[str, dict[str, Any]], registry_path: Path | None = None) -> None:
    p = registry_path or PWA_REGISTRY_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(reg, indent=2) + "\n", encoding="utf-8")


def _find_helium_exec() -> tuple[list[str], str]:
    """Locate Helium browser executable (native binary, /opt, AppImage, or Flatpak)."""
    for name in ("helium", "helium-browser", "imput-helium"):
        found = shutil.which(name)
        if found:
            return [found], found
    for cand in (
        Path("/opt/helium/helium"),
        Path("/opt/helium/chrome"),
        Path("/usr/bin/helium"),
        Path("/usr/local/bin/helium"),
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return [str(cand)], str(cand)
    apps_dir = Path(os.path.expanduser("~/Applications"))
    if apps_dir.is_dir():
        for fp in sorted(apps_dir.glob("*.AppImage")):
            if "helium" in fp.name.lower() and os.access(fp, os.X_OK):
                return [str(fp)], str(fp)
    if shutil.which("flatpak"):
        try:
            r = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True, timeout=5)
            for line in r.stdout.splitlines():
                aid = line.strip()
                if aid.lower() in ("net.imput.helium", "com.imput.helium"):
                    return ["flatpak", "run", aid], f"Flatpak ({aid})"
        except Exception:
            pass
    return [], ""


def _find_librewolf_exec() -> tuple[list[str], str]:
    """Locate LibreWolf browser executable (native binary or Flatpak)."""
    for name in ("librewolf", "librewolf-bin"):
        found = shutil.which(name)
        if found:
            return [found], found
    if shutil.which("flatpak"):
        try:
            r = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True, timeout=5)
            for line in r.stdout.splitlines():
                aid = line.strip()
                if aid == "io.gitlab.librewolf-community":
                    return ["flatpak", "run", aid], f"Flatpak ({aid})"
        except Exception:
            pass
    return [], ""


def detect_pwa_backends() -> dict[str, dict[str, Any]]:
    """Inspect Helium and LibreWolf availability for independent PWA execution."""
    h_cmd, h_src = _find_helium_exec()
    lw_cmd, lw_src = _find_librewolf_exec()
    return {
        "helium": {
            "id": "helium",
            "label": "Helium (Standalone Chromium App Window — Recommended)",
            "installed": bool(h_cmd),
            "exec_cmd": h_cmd,
            "detected_at": h_src or "Not installed (will auto-install Helium AppImage/package first)",
        },
        "librewolf": {
            "id": "librewolf",
            "label": "LibreWolf (Privacy-First Isolated SSB Profile)",
            "installed": bool(lw_cmd),
            "exec_cmd": lw_cmd,
            "detected_at": lw_src or "Not installed (will auto-install LibreWolf Flatpak/package first)",
        },
    }


def ensure_pwa_backend_installed(
    backend: str = "helium",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    run_priv_cb: Callable[..., int] | None = None,
) -> tuple[bool, list[str], str]:
    """Guarantee that the chosen PWA backend (Helium or LibreWolf) is installed before creating a PWA."""
    b = (backend or "helium").strip().lower()
    if b not in ("helium", "librewolf"):
        b = "helium"
    status = detect_pwa_backends()
    if status[b]["installed"]:
        return True, list(status[b]["exec_cmd"]), f"Using installed {b.title()} ({status[b]['detected_at']})."

    if log_cb:
        log_cb(f"[*] Required PWA backend '{b.title()}' is not installed — installing automatically before creating PWA…")
    if pct_cb:
        pct_cb(20)

    if b == "helium":
        # 1. On ImagineOS / openSUSE, try zypper if helium repo is configured
        fam = detect_distro_family()
        if fam == "opensuse" and run_priv_cb is not None and shutil.which("zypper"):
            rc = run_priv_cb(["zypper", "--non-interactive", "install", "helium"], log_cb=log_cb, proc_cb=proc_cb)
            if rc == 0:
                h_cmd, h_src = _find_helium_exec()
                if h_cmd:
                    return True, h_cmd, f"Installed Helium browser ({h_src})."
        # 2. Universal zero-root Helium AppImage from official imputnet/helium-linux release (works on ALL distros!)
        ok, msg = install_appimage("imputnet/helium-linux", display_name="Helium", log_cb=log_cb, pct_cb=pct_cb)
        h_cmd, h_src = _find_helium_exec()
        if ok and h_cmd:
            return True, h_cmd, f"Installed Helium browser automatically ({h_src})."
        return False, [], f"Could not auto-install Helium backend: {msg}"

    # LibreWolf installation: universal Flatpak first, then native distro package manager
    if shutil.which("flatpak"):
        cmd = ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", "io.gitlab.librewolf-community"]
        if log_cb:
            log_cb(f"$ {' '.join(cmd)}")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        if proc_cb:
            proc_cb(p)
        assert p.stdout is not None
        for ln in p.stdout:
            if log_cb and ln.strip():
                log_cb(ln.rstrip())
        if p.wait() == 0:
            lw_cmd, lw_src = _find_librewolf_exec()
            if lw_cmd:
                return True, lw_cmd, f"Installed LibreWolf automatically ({lw_src})."

    fam = detect_distro_family()
    pkg_cmds = {
        "opensuse": ["zypper", "--non-interactive", "install", "librewolf"],
        "arch": ["pacman", "-S", "--noconfirm", "--needed", "librewolf-bin"],
        "debian": ["apt-get", "install", "-y", "librewolf"],
        "fedora": ["dnf", "install", "-y", "librewolf"],
    }
    if fam in pkg_cmds and run_priv_cb is not None:
        rc = run_priv_cb(pkg_cmds[fam], log_cb=log_cb, proc_cb=proc_cb)
        if rc == 0:
            lw_cmd, lw_src = _find_librewolf_exec()
            if lw_cmd:
                return True, lw_cmd, f"Installed LibreWolf automatically ({lw_src})."

    return False, [], "Could not auto-install LibreWolf (install LibreWolf via Chameleon or Flatpak first, or choose Helium)."


SPONSORBLOCK_AMO_URL = "https://addons.mozilla.org/firefox/downloads/latest/sponsorblock/latest.xpi"


def _prepare_librewolf_ssb_profile(profile_dir: Path) -> None:
    """Configure an isolated LibreWolf profile as a clean chromeless standalone web app (SSB).

    Pre-marks SponsorBlock's run-once policy install URL as already handled so SponsorBlock
    only runs on the main LibreWolf browser's first run and never pops up inside PWAs.
    """
    profile_dir.mkdir(parents=True, exist_ok=True)
    chrome_dir = profile_dir / "chrome"
    chrome_dir.mkdir(parents=True, exist_ok=True)
    runonce_json = json.dumps([SPONSORBLOCK_AMO_URL]).replace("\\", "\\\\").replace('"', '\\"')
    (profile_dir / "user.js").write_text(
        'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);\n'
        'user_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("browser.startup.homepage_override.mstone", "ignore");\n'
        'user_pref("browser.tabs.warnOnClose", false);\n'
        'user_pref("privacy.clearOnShutdown.cookies", false);\n'
        'user_pref("privacy.clearOnShutdown.offlineApps", false);\n'
        f'user_pref("browser.policies.runOncePerModification.extensionsInstall", "{runonce_json}");\n'
        'user_pref("extensions.installedDistroAddon.sponsorBlocker@ajay.app", true);\n'
        'user_pref("extensions.autoDisableScopes", 15);\n',
        encoding="utf-8",
    )
    (chrome_dir / "userChrome.css").write_text(
        "/* Chameleon PWA Standalone App Window Mode for LibreWolf */\n"
        "#TabsToolbar, #PersonalToolbar, #nav-bar { visibility: collapse !important; }\n",
        encoding="utf-8",
    )


def suppress_sponsorblock_in_existing_pwas(data_dir: Path | None = None) -> int:
    """Retroactively suppress SponsorBlock & browser extensions in already-installed Chameleon PWAs."""
    root = data_dir or PWA_DATA_DIR
    reg_file = root / "registry.json"
    reg = load_installed_pwa_registry(reg_file)
    if not reg:
        return 0
    updated = 0
    changed_reg = False
    for slug, entry in reg.items():
        backend = str(entry.get("backend") or "helium").lower()
        prof_str = str(entry.get("profile_dir") or "")
        desk_str = str(entry.get("desktop_file") or "")
        if backend == "librewolf" and prof_str:
            prof_p = Path(prof_str)
            if prof_p.is_dir():
                ujs = prof_p / "user.js"
                txt = ujs.read_text(encoding="utf-8", errors="ignore") if ujs.is_file() else ""
                if "runOncePerModification.extensionsInstall" not in txt:
                    _prepare_librewolf_ssb_profile(prof_p)
                    updated += 1
        elif backend == "helium":
            cmd = list(entry.get("exec_cmd") or [])
            if cmd and "--disable-extensions" not in cmd:
                ins = len(cmd) - 1 if cmd[-1].startswith("--app=") else len(cmd)
                cmd.insert(ins, "--disable-extensions")
                entry["exec_cmd"] = cmd
                changed_reg = True
                if desk_str and Path(desk_str).is_file():
                    try:
                        dtxt = Path(desk_str).read_text(encoding="utf-8", errors="ignore")
                        exec_line = "Exec=" + " ".join(shlex.quote(x) for x in cmd)
                        new_dtxt = re.sub(r"^Exec=.*$", exec_line, dtxt, count=1, flags=re.MULTILINE)
                        if new_dtxt != dtxt:
                            Path(desk_str).write_text(new_dtxt, encoding="utf-8")
                    except OSError:
                        pass
                updated += 1
    if changed_reg:
        save_installed_pwa_registry(reg, reg_file)
    return updated


def _cat_to_xdg(category: str) -> str:
    return {
        "create": "Graphics;AudioVideo;Network;",
        "play": "Game;Network;",
        "work": "Office;Network;",
        "develop": "Development;Network;",
    }.get((category or "").lower(), "Network;Utility;")


def install_pwa(
    name: str,
    url: str,
    backend: str = "helium",
    category: str = "work",
    slug: str = "",
    summary: str = "",
    icon_url: str = "",
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
    proc_cb: Callable[[subprocess.Popen], None] | None = None,
    run_priv_cb: Callable[..., int] | None = None,
    cfg: dict[str, Any] | None = None,
    data_dir: Path | None = None,
    user_apps_dir: Path | None = None,
    exec_cmd_override: list[str] | None = None,
) -> tuple[bool, str]:
    """Install a Progressive Web App with isolated profile, icon & desktop shortcut (installing backend if needed)."""
    clean_name = (name or "").strip()
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url
    if not clean_name:
        host = (urllib.parse.urlparse(clean_url).hostname or "WebApp").removeprefix("www.")
        clean_name = host.split(".")[0].title()
    clean_slug = _slugify(slug or clean_name)
    b = (backend or "helium").strip().lower()
    if b not in ("helium", "librewolf"):
        b = "helium"

    if exec_cmd_override is not None:
        exec_cmd = list(exec_cmd_override)
    else:
        ok_b, exec_cmd, msg_b = ensure_pwa_backend_installed(
            backend=b, log_cb=log_cb, pct_cb=pct_cb, proc_cb=proc_cb, run_priv_cb=run_priv_cb
        )
        if log_cb:
            log_cb(f"[{'+' if ok_b else '!'}] {msg_b}")
        if not ok_b or not exec_cmd:
            return False, msg_b

    if pct_cb:
        pct_cb(65)

    root = data_dir or PWA_DATA_DIR
    prof_dir = root / "profiles" / b / clean_slug
    icons_dir = root / "icons"
    reg_file = root / "registry.json"
    u_apps = user_apps_dir or USER_DESKTOP_DIR
    prof_dir.mkdir(parents=True, exist_ok=True)
    icons_dir.mkdir(parents=True, exist_ok=True)
    u_apps.mkdir(parents=True, exist_ok=True)

    wm_class = f"ChameleonPWA-{clean_slug}"
    if b == "librewolf":
        _prepare_librewolf_ssb_profile(prof_dir)
        launch_args = [
            *exec_cmd,
            "--no-remote",
            "--class",
            wm_class,
            "--profile",
            str(prof_dir),
            "--new-window",
            clean_url,
        ]
    else:
        launch_args = [
            *exec_cmd,
            f"--user-data-dir={prof_dir}",
            f"--class={wm_class}",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            f"--app={clean_url}",
        ]

    # Cache origin website icon locally for the desktop shortcut
    eff_icon_url = icon_url or resolve_origin_icon_url(homepage_url=clean_url)
    icon_entry = "applications-internet"
    if eff_icon_url and exec_cmd_override is None:
        cached_ico = fetch_cached_image(eff_icon_url, timeout=6)
        if cached_ico and cached_ico.is_file():
            dst_ico = icons_dir / f"{clean_slug}{cached_ico.suffix}"
            try:
                shutil.copy2(cached_ico, dst_ico)
                icon_entry = str(dst_ico)
            except OSError:
                icon_entry = str(cached_ico)

    c = cfg if cfg is not None else load_config()
    label_en = bool(c.get("label_shortcuts_enabled", True))
    pwa_sfx = str(c.get("shortcut_label_pwa", "PWA") or "PWA").strip()
    display_name = f"{clean_name} {pwa_sfx}" if (label_en and not clean_name.upper().endswith(f" {pwa_sfx.upper()}")) else clean_name

    exec_str = " ".join(shlex.quote(x) for x in launch_args)
    desktop_path = u_apps / f"chameleon-pwa-{clean_slug}.desktop"
    desktop_content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={display_name}\n"
        f"Comment={summary or f'{clean_name} Progressive Web App ({b.title()} backend)'}\n"
        f"Exec={exec_str}\n"
        f"Icon={icon_entry}\n"
        "Terminal=false\n"
        f"Categories={_cat_to_xdg(category)}\n"
        f"StartupWMClass={wm_class}\n"
        "StartupNotify=true\n"
        "X-Chameleon-PWA=true\n"
        f"X-Chameleon-PWA-Backend={b}\n"
        f"X-Chameleon-PWA-URL={clean_url}\n"
    )
    desktop_path.write_text(desktop_content, encoding="utf-8")

    reg = load_installed_pwa_registry(reg_file)
    reg[clean_slug] = {
        "slug": clean_slug,
        "name": clean_name,
        "display_name": display_name,
        "url": clean_url,
        "backend": b,
        "category": category,
        "summary": summary or f"{clean_name} Web App ({b.title()})",
        "icon_url": eff_icon_url,
        "icon_path": icon_entry,
        "desktop_file": str(desktop_path),
        "profile_dir": str(prof_dir),
        "exec_cmd": launch_args,
        "installed_at": time.strftime("%Y-%m-%d"),
    }
    save_installed_pwa_registry(reg, reg_file)

    if shutil.which("update-desktop-database") and exec_cmd_override is None:
        try:
            subprocess.run(["update-desktop-database", str(u_apps)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass
    if pct_cb:
        pct_cb(100)
    if log_cb:
        log_cb(f"[+] Installed PWA '{display_name}' ({b.title()} backend) -> {desktop_path}")
    return True, f"Installed '{display_name}' as an independent {b.title()} Web App!"


def remove_pwa(
    slug_or_name: str,
    log_cb: Callable[[str], None] | None = None,
    data_dir: Path | None = None,
    user_apps_dir: Path | None = None,
) -> tuple[bool, str]:
    root = data_dir or PWA_DATA_DIR
    reg_file = root / "registry.json"
    reg = load_installed_pwa_registry(reg_file)
    slug = _slugify(slug_or_name)
    entry = reg.get(slug)
    if entry is None:
        for k, v in reg.items():
            if v.get("name", "").lower() == slug_or_name.lower() or k == slug_or_name.lower():
                slug, entry = k, v
                break
    if entry is None:
        return False, f"PWA '{slug_or_name}' is not installed."

    for path_key in ("desktop_file", "icon_path"):
        p_str = str(entry.get(path_key) or "")
        if p_str and p_str.startswith("/") and Path(p_str).is_file():
            try:
                Path(p_str).unlink()
            except OSError:
                pass
    prof_str = str(entry.get("profile_dir") or "")
    if prof_str and Path(prof_str).is_dir():
        shutil.rmtree(prof_str, ignore_errors=True)
    reg.pop(slug, None)
    save_installed_pwa_registry(reg, reg_file)
    if log_cb:
        log_cb(f"[+] Removed PWA '{entry.get('name', slug)}' and its isolated profile.")
    return True, f"Removed Web App '{entry.get('name', slug)}'."


def launch_installed_pwa(slug_or_name: str, data_dir: Path | None = None) -> tuple[bool, str]:
    root = data_dir or PWA_DATA_DIR
    reg = load_installed_pwa_registry(root / "registry.json")
    slug = _slugify(slug_or_name)
    entry = reg.get(slug)
    if not entry:
        return False, f"PWA '{slug_or_name}' is not installed."
    cmd = entry.get("exec_cmd") or []
    if not cmd:
        return False, f"Missing launch command for PWA '{slug}'."
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True, f"Launched {entry.get('name', slug)} ({entry.get('backend', 'helium').title()} PWA)."
    except Exception as exc:
        return False, f"Could not launch PWA: {exc}"


def _catalog_entry_to_appitem(entry: dict[str, Any], installed_reg: dict[str, dict[str, Any]]) -> AppItem:
    slug = _slugify(str(entry.get("id") or entry.get("name") or ""))
    name = str(entry.get("name") or slug).strip()
    url = str(entry.get("url") or "").strip()
    cat = str(entry.get("category") or "work").strip().lower()
    inst = installed_reg.get(slug)
    backend_lbl = f"PWA · {inst['backend'].title()}" if inst else "PWA · Helium / LibreWolf"
    return AppItem(
        id=f"pwa:{slug}",
        name=name,
        summary=str(entry.get("summary") or f"Standalone Progressive Web App ({url})"),
        version=f"PWA ({inst['backend'].title()})" if inst else "Web App",
        source_type="pwa",
        source_label=backend_lbl,
        repo_or_remote=urllib.parse.urlparse(url).hostname or "Web",
        install_ref=slug,
        installed=inst is not None,
        homepage_url=url,
        icon_url=resolve_origin_icon_url(homepage_url=url),
        icon_name=(inst.get("icon_path") if inst else "") or slug,
        developer=str(entry.get("developer") or ""),
        rating=float(entry.get("rating") or 4.6),
        downloads_label="Standalone PWA",
        verified=True,
        category=cat.title(),
        arch=get_system_arch(),
        extra={
            "pwa_url": url,
            "pwa_slug": slug,
            "pwa_category": cat,
            "pwa_backend": inst["backend"] if inst else str(load_config().get("pwa_default_backend", "helium")),
        },
    )


def build_pwa_storefront_shelf(section: str = "discover") -> list[AppItem]:
    """Return curated PWA AppItems sorted for Discover, Create, Play, Work & Develop."""
    if not bool(load_config().get("include_pwa_search", True)):
        return []
    cat_list = load_pwa_catalog(allow_remote=False)
    inst = load_installed_pwa_registry()
    sec = (section or "discover").strip().lower()
    if sec == "discover":
        picks = [x for x in cat_list if x.get("featured")]
    else:
        picks = [x for x in cat_list if str(x.get("category") or "").lower() == sec]
    return [_catalog_entry_to_appitem(e, inst) for e in picks[:8]]


def search_pwas(query: str, limit: int = 20) -> list[AppItem]:
    """Search the curated PWA catalog (and support direct https:// URL -> instant installable PWA card!)."""
    q = (query or "").strip()
    if not q:
        return []
    qlow = q.lower()
    inst = load_installed_pwa_registry()
    cat_list = load_pwa_catalog(allow_remote=False)
    out: list[AppItem] = []

    # Direct URL search lets user install ANY website as a PWA right from the search box!
    if qlow.startswith(("http://", "https://")) and "." in qlow:
        host = (urllib.parse.urlparse(q).hostname or "webapp").removeprefix("www.")
        nm = host.split(".")[0].title()
        out.append(
            _catalog_entry_to_appitem(
                {
                    "id": _slugify(host),
                    "name": nm,
                    "url": q,
                    "category": "work",
                    "summary": f"Create standalone Helium/LibreWolf PWA for {q}",
                    "developer": host,
                    "rating": 4.5,
                },
                inst,
            )
        )

    for e in cat_list:
        hay = f"{e.get('name', '')} {e.get('id', '')} {e.get('summary', '')} {e.get('category', '')} {e.get('url', '')}".lower()
        if qlow in hay or qlow == "pwa":
            out.append(_catalog_entry_to_appitem(e, inst))
            if len(out) >= limit:
                break
    return out


def list_installed_pwas(filter_q: str = "", data_dir: Path | None = None) -> list[AppItem]:
    root = data_dir or PWA_DATA_DIR
    reg = load_installed_pwa_registry(root / "registry.json")
    qlow = (filter_q or "").strip().lower()
    out: list[AppItem] = []
    for slug, info in reg.items():
        if qlow and qlow not in info.get("name", "").lower() and qlow not in info.get("url", "").lower():
            continue
        out.append(
            AppItem(
                id=f"pwa:{slug}",
                name=info.get("name", slug),
                summary=info.get("summary") or f"Standalone {info.get('backend', 'helium').title()} Web App",
                version=f"PWA ({info.get('backend', 'helium').title()})",
                source_type="pwa",
                source_label=f"PWA · {info.get('backend', 'helium').title()}",
                repo_or_remote=urllib.parse.urlparse(info.get("url", "")).hostname or "Web",
                install_ref=slug,
                installed=True,
                homepage_url=info.get("url", ""),
                icon_url=info.get("icon_url") or resolve_origin_icon_url(homepage_url=info.get("url", "")),
                icon_name=info.get("icon_path") or slug,
                verified=True,
                arch=get_system_arch(),
                extra={
                    "pwa_url": info.get("url", ""),
                    "pwa_slug": slug,
                    "pwa_backend": info.get("backend", "helium"),
                },
            )
        )
    out.sort(key=lambda x: x.name.lower())
    return out
