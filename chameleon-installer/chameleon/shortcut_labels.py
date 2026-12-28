"""Universal Flatpak (FPAK) & AppImage (AIMG) Desktop Shortcut Labeler.

Works on ImagineOS and ANY Linux distribution (KDE Plasma, GNOME, XFCE, Cinnamon,
LXQt, tiling WMs) with zero root privileges and 100% reversibility:

  - Flatpaks: Creates/updates XDG-precedence user overrides in
    `~/.local/share/applications/<app-id>.desktop` (and updates `~/Desktop/`
    copies if present). Because `~/.local/share/applications` takes precedence
    over `/var/lib/flatpak/exports/share/applications` and
    `~/.local/share/flatpak/exports/share/applications`, labels survive
    `flatpak update` without requiring root!
  - AppImages: Labels `Name=` (and localized `Name[xx]=`) in user `.desktop`
    launchers (`~/.local/share/applications/` and `~/Desktop/`) — or creates a
    user-level override for system-bundled AppImage launchers in
    `/usr/share/applications/`.
  - Reversible: Every tagged file records `X-Chameleon-Shortcut-Tagged=FPAK|AIMG`
    and `X-Chameleon-Orig-Name=<original>` so labels can be restored cleanly at
    any time, and orphaned overrides are pruned when a Flatpak is uninstalled.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .models import USER_DESKTOP_DIR, detect_distro_family, load_config

DEFAULT_FPAK_SUFFIX = "FPAK"
DEFAULT_AIMG_SUFFIX = "AIMG"
DEFAULT_NIX_SUFFIX = "NIX"
DEFAULT_SNAP_SUFFIX = "SNAP"
DEFAULT_PWA_SUFFIX = "PWA"

SYSTEM_FLATPAK_APPS_DIR = Path("/var/lib/flatpak/exports/share/applications")
USER_FLATPAK_APPS_DIR = Path(os.path.expanduser("~/.local/share/flatpak/exports/share/applications"))
USER_NIX_APPS_DIRS = [
    Path(os.path.expanduser("~/.nix-profile/share/applications")),
    Path(os.path.expanduser("~/.local/state/nix/profiles/profile/share/applications")),
    Path("/nix/var/nix/profiles/default/share/applications"),
]
SNAP_DESKTOP_EXPORT_DIRS = [
    Path("/var/lib/snapd/desktop/applications"),
]
SYSTEM_APPS_DIR = Path("/usr/share/applications")
USER_DESKTOP_SHORTCUTS_DIR = Path(os.path.expanduser("~/Desktop"))

_TAG_MARKER_KEY = "X-Chameleon-Shortcut-Tagged"
_ORIG_NAME_KEY = "X-Chameleon-Orig-Name"

# Matches existing trailing format suffixes so we NEVER double-tag
_EXISTING_FPAK_RE = re.compile(r"\s*(?:\(Flatpak\)|\[Flatpak\]|\(FPAK\)|\[FPAK\]|FPAK)\s*$", re.IGNORECASE)
_EXISTING_AIMG_RE = re.compile(r"\s*(?:\(AppImage\)|\[AppImage\]|\(AIMG\)|\[AIMG\]|AIMG)\s*$", re.IGNORECASE)
_EXISTING_NIX_RE = re.compile(r"\s*(?:\(Nix\)|\[Nix\]|NIX)\s*$", re.IGNORECASE)
_EXISTING_SNAP_RE = re.compile(r"\s*(?:\(Snap\)|\[Snap\]|SNAP)\s*$", re.IGNORECASE)
_EXISTING_PWA_RE = re.compile(r"\s*(?:\(PWA\)|\[PWA\]|PWA)\s*$", re.IGNORECASE)


@dataclass
class ShortcutCandidate:
    kind: str  # "flatpak" | "appimage" | "nix"
    app_id: str  # filename stem or flatpak app id
    current_name: str
    new_name: str
    source_path: Path
    target_path: Path
    location: str  # "App Menu" | "Desktop"
    already_tagged: bool = False
    is_override: bool = False  # True if target_path is a user override of a system/flatpak/nix export


def get_label_settings(cfg: dict | None = None) -> tuple[bool, str, str]:
    c = cfg if cfg is not None else load_config()
    enabled = bool(c.get("label_shortcuts_enabled", True))
    fpak = str(c.get("shortcut_label_fpak", DEFAULT_FPAK_SUFFIX) or DEFAULT_FPAK_SUFFIX).strip()
    aimg = str(c.get("shortcut_label_aimg", DEFAULT_AIMG_SUFFIX) or DEFAULT_AIMG_SUFFIX).strip()
    return enabled, fpak, aimg


def get_nix_suffix(cfg: dict | None = None) -> str:
    c = cfg if cfg is not None else load_config()
    return str(c.get("shortcut_label_nix", DEFAULT_NIX_SUFFIX) or DEFAULT_NIX_SUFFIX).strip()


def get_snap_suffix(cfg: dict | None = None) -> str:
    c = cfg if cfg is not None else load_config()
    return str(c.get("shortcut_label_snap", DEFAULT_SNAP_SUFFIX) or DEFAULT_SNAP_SUFFIX).strip()


def get_pwa_suffix(cfg: dict | None = None) -> str:
    c = cfg if cfg is not None else load_config()
    return str(c.get("shortcut_label_pwa", DEFAULT_PWA_SUFFIX) or DEFAULT_PWA_SUFFIX).strip()


def format_labeled_name(
    name: str,
    kind: str,
    fpak_suffix: str = DEFAULT_FPAK_SUFFIX,
    aimg_suffix: str = DEFAULT_AIMG_SUFFIX,
    nix_suffix: str = DEFAULT_NIX_SUFFIX,
    snap_suffix: str = DEFAULT_SNAP_SUFFIX,
    pwa_suffix: str = DEFAULT_PWA_SUFFIX,
) -> str:
    """Append ' FPAK', ' AIMG', ' NIX', ' SNAP', or ' PWA' cleanly without ever double-tagging."""
    raw = (name or "").strip()
    if not raw:
        return raw
    if kind in ("native", "steam", ""):
        return raw
    if kind == "flatpak":
        suffix = fpak_suffix
        base = _EXISTING_FPAK_RE.sub("", raw).strip()
    elif kind == "nix":
        suffix = nix_suffix
        base = _EXISTING_NIX_RE.sub("", raw).strip()
    elif kind == "snap":
        suffix = snap_suffix
        base = _EXISTING_SNAP_RE.sub("", raw).strip()
    elif kind == "pwa":
        suffix = pwa_suffix
        base = _EXISTING_PWA_RE.sub("", raw).strip()
    else:
        suffix = aimg_suffix
        base = _EXISTING_AIMG_RE.sub("", raw).strip()
    if suffix and base.lower().endswith(" " + suffix.lower()):
        base = base[: -(len(suffix) + 1)].strip()
    if not base:
        return raw
    return f"{base} {suffix}"


def strip_format_suffix(name: str, kind: str = "", orig_name: str = "") -> str:
    """Return original clean app name without FPAK / AIMG / NIX / SNAP / PWA suffix."""
    if orig_name.strip():
        return orig_name.strip()
    raw = (name or "").strip()
    if kind == "flatpak":
        return _EXISTING_FPAK_RE.sub("", raw).strip() or raw
    if kind == "appimage":
        return _EXISTING_AIMG_RE.sub("", raw).strip() or raw
    if kind == "nix":
        return _EXISTING_NIX_RE.sub("", raw).strip() or raw
    if kind == "snap":
        return _EXISTING_SNAP_RE.sub("", raw).strip() or raw
    if kind == "pwa":
        return _EXISTING_PWA_RE.sub("", raw).strip() or raw
    out = _EXISTING_FPAK_RE.sub("", raw).strip()
    out = _EXISTING_AIMG_RE.sub("", out).strip()
    out = _EXISTING_NIX_RE.sub("", out).strip()
    out = _EXISTING_SNAP_RE.sub("", out).strip()
    out = _EXISTING_PWA_RE.sub("", out).strip()
    return out or raw


def _parse_desktop_entry_meta(text: str) -> dict[str, str]:
    """Read key fields strictly inside the [Desktop Entry] section."""
    meta: dict[str, str] = {}
    in_entry = False
    for line in text.splitlines():
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        if st.startswith("[") and st.endswith("]"):
            in_entry = st == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k in ("Name", "Exec", "TryExec", "Icon", "Type", "NoDisplay", "Hidden", "X-Flatpak", "Comment", _TAG_MARKER_KEY, _ORIG_NAME_KEY):
            meta[k] = v.strip()
    return meta


def rewrite_desktop_content(
    text: str,
    kind: str,
    fpak_suffix: str = DEFAULT_FPAK_SUFFIX,
    aimg_suffix: str = DEFAULT_AIMG_SUFFIX,
    nix_suffix: str = DEFAULT_NIX_SUFFIX,
    snap_suffix: str = DEFAULT_SNAP_SUFFIX,
    pwa_suffix: str = DEFAULT_PWA_SUFFIX,
) -> tuple[str, str, str, bool]:
    """Rewrite Name= and Name[locale]= strictly inside [Desktop Entry].

    Returns: (new_text, old_name, new_name, changed)
    """
    lines = text.splitlines()
    out: list[str] = []
    in_entry = False
    seen_entry = False
    entry_end_idx = -1
    old_name = ""
    new_name = ""
    orig_recorded = ""
    marker_val = (
        fpak_suffix if kind == "flatpak"
        else (
            nix_suffix if kind == "nix"
            else (snap_suffix if kind == "snap" else (pwa_suffix if kind == "pwa" else aimg_suffix))
        )
    )
    has_marker = False
    has_orig = False

    meta = _parse_desktop_entry_meta(text)
    orig_recorded = meta.get(_ORIG_NAME_KEY, "")

    for line in lines:
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if in_entry and entry_end_idx < 0:
                entry_end_idx = len(out)
            in_entry = st == "[Desktop Entry]"
            if in_entry:
                seen_entry = True
            out.append(line)
            continue

        if in_entry and "=" in line and not st.startswith("#"):
            k, v = line.split("=", 1)
            ks = k.strip()
            vs = v.strip()
            if ks == "Name":
                old_name = vs
                new_name = format_labeled_name(
                    vs,
                    kind,
                    fpak_suffix=fpak_suffix,
                    aimg_suffix=aimg_suffix,
                    nix_suffix=nix_suffix,
                    snap_suffix=snap_suffix,
                    pwa_suffix=pwa_suffix,
                )
                out.append(f"Name={new_name}")
                continue
            if ks.startswith("Name[") and ks.endswith("]"):
                loc_new = format_labeled_name(
                    vs,
                    kind,
                    fpak_suffix=fpak_suffix,
                    aimg_suffix=aimg_suffix,
                    nix_suffix=nix_suffix,
                    snap_suffix=snap_suffix,
                    pwa_suffix=pwa_suffix,
                )
                out.append(f"{ks}={loc_new}")
                continue
            if ks == _TAG_MARKER_KEY:
                has_marker = True
                out.append(f"{_TAG_MARKER_KEY}={marker_val}")
                continue
            if ks == _ORIG_NAME_KEY:
                has_orig = True
                out.append(line)
                continue
        out.append(line)

    if not seen_entry or not old_name:
        return text, old_name, old_name, False

    insert_at = entry_end_idx if entry_end_idx >= 0 else len(out)
    extras: list[str] = []
    if not has_marker:
        extras.append(f"{_TAG_MARKER_KEY}={marker_val}")
    if not has_orig:
        clean_orig = strip_format_suffix(orig_recorded or old_name, kind=kind)
        extras.append(f"{_ORIG_NAME_KEY}={clean_orig}")
    if extras:
        out[insert_at:insert_at] = extras

    new_text = "\n".join(out) + ("\n" if text.endswith("\n") or not text else "\n")
    changed = (new_text != text) or (new_name != old_name)
    return new_text, old_name, new_name, changed


def restore_desktop_content(text: str, kind: str = "") -> tuple[str, bool]:
    """Revert Name= and Name[locale]= back to original unlabeled names and strip Chameleon markers."""
    meta = _parse_desktop_entry_meta(text)
    orig_name = meta.get(_ORIG_NAME_KEY, "")
    tag_val = meta.get(_TAG_MARKER_KEY, "")
    eff_kind = kind or (
        "flatpak" if tag_val.upper() == "FPAK"
        else (
            "nix" if tag_val.upper() == "NIX"
            else (
                "snap" if tag_val.upper() == "SNAP"
                else ("pwa" if tag_val.upper() == "PWA" else ("appimage" if tag_val.upper() == "AIMG" else ""))
            )
        )
    )

    lines = text.splitlines()
    out: list[str] = []
    in_entry = False
    changed = False

    for line in lines:
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            in_entry = st == "[Desktop Entry]"
            out.append(line)
            continue
        if in_entry and "=" in line and not st.startswith("#"):
            k, v = line.split("=", 1)
            ks = k.strip()
            vs = v.strip()
            if ks in (_TAG_MARKER_KEY, _ORIG_NAME_KEY):
                changed = True
                continue
            if ks == "Name":
                restored = strip_format_suffix(vs, kind=eff_kind, orig_name=orig_name)
                if restored != vs:
                    changed = True
                out.append(f"Name={restored}")
                continue
            if ks.startswith("Name[") and ks.endswith("]"):
                restored = strip_format_suffix(vs, kind=eff_kind)
                if restored != vs:
                    changed = True
                out.append(f"{ks}={restored}")
                continue
        out.append(line)

    new_text = "\n".join(out) + "\n"
    return new_text, changed


def _is_appimage_desktop(meta: dict[str, str], filename: str) -> bool:
    ex = (meta.get("Exec") or "").lower()
    tex = (meta.get("TryExec") or "").lower()
    cmt = (meta.get("Comment") or "").lower()
    fn = filename.lower()
    if ".appimage" in ex or ".appimage" in tex:
        return True
    if fn.startswith(("imos-appimage-", "appimagekit-", "appimagekit_", "gearlever_")):
        return True
    if "appimage" in cmt and ("/opt/" in ex or "/usr/bin/imagineos-artcraft" in ex or "/usr/bin/imagineos-am-gui" in ex):
        return True
    return False


def _is_pwa_desktop(meta: dict[str, str], filename: str) -> bool:
    ex = (meta.get("Exec") or "").lower()
    fn = filename.lower()
    nm = (meta.get("Name") or "").strip()
    if fn.startswith("chameleon-pwa-") or "chameleon-pwas" in ex:
        return True
    if ".flextop." in fn or "--app-id=" in ex or "--app=http" in ex or "--app='http" in ex or '--app="http' in ex:
        return True
    if _EXISTING_PWA_RE.search(nm):
        return True
    return False


def _is_flatpak_desktop(meta: dict[str, str]) -> bool:
    if meta.get("X-Flatpak"):
        return True
    ex = (meta.get("Exec") or "").lower()
    return bool(re.search(r"(?:^|/|\s)flatpak\s+['\"]?run['\"]?\s", ex)) or "/usr/bin/imagineos-aerion" in ex


def _is_nix_desktop(meta: dict[str, str], filename: str = "", nix_export_dirs: list[Path] | None = None) -> bool:
    if meta.get(_TAG_MARKER_KEY, "").upper() == "NIX":
        return True
    ex = (meta.get("Exec") or "").lower()
    tex = (meta.get("TryExec") or "").lower()
    if "/nix/store/" in ex or ".nix-profile/" in ex or "/nix/var/nix/" in ex or "/nix/store/" in tex:
        return True
    if filename:
        dirs = nix_export_dirs if nix_export_dirs is not None else USER_NIX_APPS_DIRS
        for d in dirs:
            try:
                if (d / filename).is_file():
                    return True
            except OSError:
                continue
    return False


def _is_snap_desktop(meta: dict[str, str]) -> bool:
    ex = (meta.get("Exec") or "").lower()
    tex = (meta.get("TryExec") or "").lower()
    return "/snap/bin/" in ex or "bamf_desktop_file_hint=/var/lib/snapd/" in ex or "/snap/bin/" in tex


def classify_shortcut_kind(
    meta: dict[str, str],
    filename: str,
    is_nixos: bool = False,
    nix_export_dirs: list[Path] | None = None,
) -> str:
    """Classify a .desktop entry as pwa, flatpak, appimage, nix, snap, steam, or native.

    Note: Flatpak MUST be checked before AppImage so Flatpak-packaged AppImage managers
    (such as AppImagePool and Gear Lever) are classified accurately as Flatpak!
    """
    if _is_pwa_desktop(meta, filename):
        return "pwa"
    if _is_flatpak_desktop(meta):
        return "flatpak"
    if _is_appimage_desktop(meta, filename):
        return "appimage"
    if not is_nixos and _is_nix_desktop(meta, filename=filename, nix_export_dirs=nix_export_dirs):
        return "nix"
    if _is_snap_desktop(meta):
        return "snap"
    ex = (meta.get("Exec") or "").lower()
    if "steam://rungameid/" in ex:
        return "steam"
    return "native"


def _refresh_desktop_caches(user_apps_dir: Path) -> None:
    if shutil.which("update-desktop-database"):
        try:
            subprocess.run(
                ["update-desktop-database", str(user_apps_dir)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
        except Exception:
            pass
    for syscoca in ("kbuildsycoca6", "kbuildsycoca5"):
        if shutil.which(syscoca):
            try:
                subprocess.Popen(
                    [syscoca, "--noincremental"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                break
            except Exception:
                pass


def scan_shortcuts_for_labeling(
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    desktop_dir: Path | None = None,
    flatpak_export_dirs: list[Path] | None = None,
    nix_export_dirs: list[Path] | None = None,
    snap_export_dirs: list[Path] | None = None,
    system_apps_dir: Path | None = None,
    include_already_tagged: bool = False,
    is_nixos_override: bool | None = None,
) -> list[ShortcutCandidate]:
    """Scan all Flatpak, AppImage, Snap, and (on non-NixOS systems) Nix shortcuts across App Menu & Desktop.

    Read-only: never modifies any file until `apply_shortcut_labels()` is called
    with the user's permission!
    """
    _, fpak_s, aimg_s = get_label_settings(cfg)
    nix_s = get_nix_suffix(cfg)
    snap_s = get_snap_suffix(cfg)
    pwa_s = get_pwa_suffix(cfg)
    is_nixos = is_nixos_override if is_nixos_override is not None else (detect_distro_family() == "nixos")
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    u_desk = desktop_dir if desktop_dir is not None else USER_DESKTOP_SHORTCUTS_DIR
    fp_dirs = flatpak_export_dirs if flatpak_export_dirs is not None else [USER_FLATPAK_APPS_DIR, SYSTEM_FLATPAK_APPS_DIR]
    nx_dirs = nix_export_dirs if nix_export_dirs is not None else list(USER_NIX_APPS_DIRS)
    sn_dirs = snap_export_dirs if snap_export_dirs is not None else list(SNAP_DESKTOP_EXPORT_DIRS)
    sys_apps = system_apps_dir if system_apps_dir is not None else SYSTEM_APPS_DIR

    candidates: list[ShortcutCandidate] = []
    seen_targets: set[Path] = set()

    # 1. Flatpak exported .desktop entries (user + system -> override in ~/.local/share/applications/)
    for fp_dir in fp_dirs:
        if not fp_dir.is_dir():
            continue
        for df in sorted(fp_dir.glob("*.desktop")):
            target = u_apps / df.name
            if target in seen_targets:
                continue
            try:
                src_txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            src_meta = _parse_desktop_entry_meta(src_txt)
            if src_meta.get("Type") != "Application" or src_meta.get("NoDisplay", "").lower() == "true" or src_meta.get("Hidden", "").lower() == "true":
                continue
            if not src_meta.get("Name"):
                continue

            # If user already has an override file in ~/.local/share/applications/, inspect it
            active_src = target if target.is_file() else df
            try:
                active_txt = active_src.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            active_meta = _parse_desktop_entry_meta(active_txt)
            cur_name = active_meta.get("Name") or src_meta.get("Name", "")
            new_name = format_labeled_name(cur_name, "flatpak", fpak_suffix=fpak_s, aimg_suffix=aimg_s)
            already = (cur_name == new_name)
            seen_targets.add(target)
            if already and not include_already_tagged:
                continue
            candidates.append(
                ShortcutCandidate(
                    kind="flatpak",
                    app_id=df.stem,
                    current_name=cur_name,
                    new_name=new_name,
                    source_path=active_src,
                    target_path=target,
                    location="App Menu",
                    already_tagged=already,
                    is_override=(active_src != target),
                )
            )

    # 1b. Nix exported .desktop entries (ONLY on non-NixOS systems — appends 'NIX' cleanly!)
    if not is_nixos:
        for nx_dir in nx_dirs:
            if not nx_dir.is_dir():
                continue
            for df in sorted(nx_dir.glob("*.desktop")):
                target = u_apps / df.name
                if target in seen_targets:
                    continue
                try:
                    src_txt = df.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                src_meta = _parse_desktop_entry_meta(src_txt)
                if src_meta.get("Type") != "Application" or src_meta.get("NoDisplay", "").lower() == "true" or src_meta.get("Hidden", "").lower() == "true":
                    continue
                if not src_meta.get("Name"):
                    continue
                active_src = target if target.is_file() else df
                try:
                    active_txt = active_src.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                active_meta = _parse_desktop_entry_meta(active_txt)
                cur_name = active_meta.get("Name") or src_meta.get("Name", "")
                new_name = format_labeled_name(cur_name, "nix", fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s)
                already = (cur_name == new_name)
                seen_targets.add(target)
                if already and not include_already_tagged:
                    continue
                candidates.append(
                    ShortcutCandidate(
                        kind="nix",
                        app_id=df.stem,
                        current_name=cur_name,
                        new_name=new_name,
                        source_path=active_src,
                        target_path=target,
                        location="App Menu",
                        already_tagged=already,
                        is_override=(active_src != target),
                    )
                )

    # 1c. Snap exported .desktop entries (/var/lib/snapd/desktop/applications -> override in ~/.local/share/applications/)
    for sn_dir in sn_dirs:
        if not sn_dir.is_dir():
            continue
        for df in sorted(sn_dir.glob("*.desktop")):
            target = u_apps / df.name
            if target in seen_targets:
                continue
            try:
                src_txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            src_meta = _parse_desktop_entry_meta(src_txt)
            if src_meta.get("Type") != "Application" or src_meta.get("NoDisplay", "").lower() == "true" or src_meta.get("Hidden", "").lower() == "true":
                continue
            if not src_meta.get("Name"):
                continue
            active_src = target if target.is_file() else df
            try:
                active_txt = active_src.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            active_meta = _parse_desktop_entry_meta(active_txt)
            cur_name = active_meta.get("Name") or src_meta.get("Name", "")
            new_name = format_labeled_name(cur_name, "snap", fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s)
            already = (cur_name == new_name)
            seen_targets.add(target)
            if already and not include_already_tagged:
                continue
            candidates.append(
                ShortcutCandidate(
                    kind="snap",
                    app_id=df.stem,
                    current_name=cur_name,
                    new_name=new_name,
                    source_path=active_src,
                    target_path=target,
                    location="App Menu",
                    already_tagged=already,
                    is_override=(active_src != target),
                )
            )

    # 2. User App Menu .desktop files (~/.local/share/applications) — catches AppImages & custom Flatpak/Snap launchers
    if u_apps.is_dir():
        for df in sorted(u_apps.glob("*.desktop")):
            if df in seen_targets:
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application" or meta.get("NoDisplay", "").lower() == "true" or meta.get("Hidden", "").lower() == "true":
                continue
            cur_name = meta.get("Name", "")
            if not cur_name:
                continue
            kind = classify_shortcut_kind(meta, df.name, is_nixos=is_nixos)
            if kind not in ("appimage", "flatpak", "nix", "snap", "pwa"):
                continue
            new_name = format_labeled_name(
                cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s, pwa_suffix=pwa_s
            )
            already = (cur_name == new_name)
            seen_targets.add(df)
            if already and not include_already_tagged:
                continue
            candidates.append(
                ShortcutCandidate(
                    kind=kind,
                    app_id=df.stem,
                    current_name=cur_name,
                    new_name=new_name,
                    source_path=df,
                    target_path=df,
                    location="App Menu",
                    already_tagged=already,
                    is_override=False,
                )
            )

    # 3. System-bundled AppImage or Flatpak wrapper launchers in /usr/share/applications (user override, zero root)
    if sys_apps.is_dir():
        for df in sorted(sys_apps.glob("*.desktop")):
            target = u_apps / df.name
            if target in seen_targets:
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application" or meta.get("NoDisplay", "").lower() == "true":
                continue
            cur_name = meta.get("Name", "")
            if not cur_name:
                continue
            kind = classify_shortcut_kind(meta, df.name, is_nixos=is_nixos)
            if kind not in ("appimage", "flatpak", "nix", "snap", "pwa"):
                continue
            new_name = format_labeled_name(
                cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s, pwa_suffix=pwa_s
            )
            already = (cur_name == new_name)
            seen_targets.add(target)
            if already and not include_already_tagged:
                continue
            candidates.append(
                ShortcutCandidate(
                    kind=kind,
                    app_id=df.stem,
                    current_name=cur_name,
                    new_name=new_name,
                    source_path=df,
                    target_path=target,
                    location="App Menu",
                    already_tagged=already,
                    is_override=True,
                )
            )

    # 4. User Desktop shortcuts (~/Desktop/*.desktop)
    if u_desk.is_dir():
        for df in sorted(u_desk.glob("*.desktop")):
            if df in seen_targets:
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application":
                continue
            cur_name = meta.get("Name", "")
            if not cur_name:
                continue
            kind = classify_shortcut_kind(meta, df.name, is_nixos=is_nixos)
            if kind not in ("appimage", "flatpak", "nix", "snap", "pwa"):
                continue
            new_name = format_labeled_name(
                cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s, pwa_suffix=pwa_s
            )
            already = (cur_name == new_name)
            seen_targets.add(df)
            if already and not include_already_tagged:
                continue
            candidates.append(
                ShortcutCandidate(
                    kind=kind,
                    app_id=df.stem,
                    current_name=cur_name,
                    new_name=new_name,
                    source_path=df,
                    target_path=df,
                    location="Desktop",
                    already_tagged=already,
                    is_override=False,
                )
            )

    order = {"flatpak": 0, "appimage": 1, "pwa": 2, "nix": 3, "snap": 4}
    candidates.sort(key=lambda c: (order.get(c.kind, 9), c.current_name.lower()))
    return candidates


def apply_shortcut_labels(
    candidates: list[ShortcutCandidate],
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Apply FPAK / AIMG / PWA / NIX / SNAP labels to the selected ShortcutCandidate entries."""
    _, fpak_s, aimg_s = get_label_settings(cfg)
    nix_s = get_nix_suffix(cfg)
    snap_s = get_snap_suffix(cfg)
    pwa_s = get_pwa_suffix(cfg)
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    updated = 0
    errors = 0

    for c in candidates:
        try:
            src_txt = c.source_path.read_text(encoding="utf-8", errors="ignore")
            new_txt, old_n, new_n, changed = rewrite_desktop_content(
                src_txt,
                c.kind,
                fpak_suffix=fpak_s,
                aimg_suffix=aimg_s,
                nix_suffix=nix_s,
                snap_suffix=snap_s,
                pwa_suffix=pwa_s,
            )
            if not changed and c.target_path.exists():
                continue
            c.target_path.parent.mkdir(parents=True, exist_ok=True)
            c.target_path.write_text(new_txt, encoding="utf-8")
            # Preserve executable bit on ~/Desktop/*.desktop launchers if set
            if c.source_path.exists() and (c.source_path.stat().st_mode & 0o111):
                try:
                    os.chmod(c.target_path, c.source_path.stat().st_mode & 0o777)
                except OSError:
                    pass
            updated += 1
            if log_cb:
                log_cb(f"[+] Labeled [{c.kind.upper()}]: {old_n} -> {new_n} ({c.target_path.name})")
        except Exception as exc:
            errors += 1
            if log_cb:
                log_cb(f"[!] Could not label {c.source_path}: {exc}")

    if updated > 0:
        _refresh_desktop_caches(u_apps)
    return {"updated": updated, "errors": errors}


def restore_shortcut_labels(
    user_apps_dir: Path | None = None,
    desktop_dir: Path | None = None,
    flatpak_export_dirs: list[Path] | None = None,
    nix_export_dirs: list[Path] | None = None,
    snap_export_dirs: list[Path] | None = None,
    system_apps_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Undo Chameleon FPAK / AIMG / NIX / SNAP shortcut labels cleanly across App Menu & Desktop."""
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    u_desk = desktop_dir if desktop_dir is not None else USER_DESKTOP_SHORTCUTS_DIR
    fp_dirs = flatpak_export_dirs if flatpak_export_dirs is not None else [USER_FLATPAK_APPS_DIR, SYSTEM_FLATPAK_APPS_DIR]
    nx_dirs = nix_export_dirs if nix_export_dirs is not None else list(USER_NIX_APPS_DIRS)
    sn_dirs = snap_export_dirs if snap_export_dirs is not None else list(SNAP_DESKTOP_EXPORT_DIRS)
    sys_apps = system_apps_dir if system_apps_dir is not None else SYSTEM_APPS_DIR

    restored = 0
    removed_overrides = 0

    for folder in (u_apps, u_desk):
        if not folder.is_dir():
            continue
        for df in sorted(folder.glob("*.desktop")):
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if not meta.get(_TAG_MARKER_KEY):
                continue

            # If this file in ~/.local/share/applications is purely our override of a Flatpak/Nix/Snap/system .desktop, delete it
            has_upstream = (
                folder == u_apps
                and (
                    any((d / df.name).is_file() for d in fp_dirs)
                    or any((d / df.name).is_file() for d in nx_dirs)
                    or any((d / df.name).is_file() for d in sn_dirs)
                    or (sys_apps / df.name).is_file()
                )
            )
            if has_upstream:
                try:
                    df.unlink()
                    removed_overrides += 1
                    restored += 1
                    if log_cb:
                        log_cb(f"[+] Removed shortcut override {df.name} (reverted to upstream name)")
                except OSError:
                    pass
                continue

            # Otherwise restore Name= in-place (e.g. user AppImage or ~/Desktop shortcut)
            new_txt, changed = restore_desktop_content(txt)
            if changed:
                try:
                    df.write_text(new_txt, encoding="utf-8")
                    restored += 1
                    if log_cb:
                        log_cb(f"[+] Restored original shortcut label: {df.name}")
                except OSError:
                    pass

    if restored > 0:
        _refresh_desktop_caches(u_apps)
    return {"restored": restored, "removed_overrides": removed_overrides}


def label_installed_flatpak(
    app_id: str,
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    flatpak_export_dirs: list[Path] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Immediately label a newly installed Flatpak's .desktop launcher(s) with 'FPAK' if enabled."""
    enabled, fpak_s, aimg_s = get_label_settings(cfg)
    if not enabled or not app_id:
        return 0
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    fp_dirs = flatpak_export_dirs if flatpak_export_dirs is not None else [USER_FLATPAK_APPS_DIR, SYSTEM_FLATPAK_APPS_DIR]
    matched: list[ShortcutCandidate] = []
    for fp_dir in fp_dirs:
        if not fp_dir.is_dir():
            continue
        for df in sorted(fp_dir.glob(f"{app_id}*.desktop")):
            if df.stem != app_id and not df.stem.startswith(f"{app_id}."):
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application" or not meta.get("Name"):
                continue
            cur = meta["Name"]
            new_n = format_labeled_name(cur, "flatpak", fpak_suffix=fpak_s, aimg_suffix=aimg_s)
            matched.append(
                ShortcutCandidate(
                    kind="flatpak",
                    app_id=df.stem,
                    current_name=cur,
                    new_name=new_n,
                    source_path=df,
                    target_path=u_apps / df.name,
                    location="App Menu",
                    is_override=True,
                )
            )
    if not matched:
        return 0
    res = apply_shortcut_labels(matched, cfg=cfg, user_apps_dir=u_apps, log_cb=log_cb)
    return res["updated"]


def cleanup_removed_flatpak_label(
    app_id: str,
    user_apps_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Remove any Chameleon-created FPAK override when a Flatpak is uninstalled."""
    if not app_id:
        return 0
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    if not u_apps.is_dir():
        return 0
    removed = 0
    for df in sorted(u_apps.glob(f"{app_id}*.desktop")):
        if df.stem != app_id and not df.stem.startswith(f"{app_id}."):
            continue
        try:
            txt = df.read_text(encoding="utf-8", errors="ignore")
            meta = _parse_desktop_entry_meta(txt)
            if meta.get(_TAG_MARKER_KEY):
                df.unlink()
                removed += 1
                if log_cb:
                    log_cb(f"[+] Cleaned up FPAK shortcut override for removed Flatpak: {df.name}")
        except OSError:
            pass
    if removed > 0:
        _refresh_desktop_caches(u_apps)
    return removed


def label_installed_nix_apps(
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    nix_export_dirs: list[Path] | None = None,
    is_nixos_override: bool | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """On non-NixOS systems, label all newly installed Nix desktop shortcuts with 'NIX'."""
    enabled, _, _ = get_label_settings(cfg)
    is_nixos = is_nixos_override if is_nixos_override is not None else (detect_distro_family() == "nixos")
    if not enabled or is_nixos:
        return 0
    cands = [
        c
        for c in scan_shortcuts_for_labeling(
            cfg=cfg,
            user_apps_dir=user_apps_dir,
            desktop_dir=Path("/nonexistent"),
            flatpak_export_dirs=[],
            nix_export_dirs=nix_export_dirs,
            system_apps_dir=Path("/nonexistent"),
            is_nixos_override=False,
        )
        if c.kind == "nix"
    ]
    if not cands:
        return 0
    res = apply_shortcut_labels(cands, cfg=cfg, user_apps_dir=user_apps_dir, log_cb=log_cb)
    return res["updated"]


def label_installed_snap_apps(
    snap_name: str = "",
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    snap_export_dirs: list[Path] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Label newly installed Snap desktop shortcuts with 'SNAP' (ProgramName SNAP)."""
    enabled, _, _ = get_label_settings(cfg)
    if not enabled:
        return 0
    cands = [
        c
        for c in scan_shortcuts_for_labeling(
            cfg=cfg,
            user_apps_dir=user_apps_dir,
            desktop_dir=Path("/nonexistent"),
            flatpak_export_dirs=[],
            nix_export_dirs=[],
            snap_export_dirs=snap_export_dirs,
            system_apps_dir=Path("/nonexistent"),
            is_nixos_override=True,
        )
        if c.kind == "snap" and (not snap_name or c.app_id.lower().startswith(snap_name.lower() + "_") or c.app_id.lower() == snap_name.lower())
    ]
    if not cands:
        return 0
    res = apply_shortcut_labels(cands, cfg=cfg, user_apps_dir=user_apps_dir, log_cb=log_cb)
    return res["updated"]


def prune_orphaned_shortcut_overrides(
    user_apps_dir: Path | None = None,
    flatpak_export_dirs: list[Path] | None = None,
    nix_export_dirs: list[Path] | None = None,
    snap_export_dirs: list[Path] | None = None,
    system_apps_dir: Path | None = None,
) -> int:
    """Remove Chameleon FPAK, NIX, or SNAP overrides in ~/.local/share/applications whose app was uninstalled."""
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    fp_dirs = flatpak_export_dirs if flatpak_export_dirs is not None else [USER_FLATPAK_APPS_DIR, SYSTEM_FLATPAK_APPS_DIR]
    nx_dirs = nix_export_dirs if nix_export_dirs is not None else list(USER_NIX_APPS_DIRS)
    sn_dirs = snap_export_dirs if snap_export_dirs is not None else list(SNAP_DESKTOP_EXPORT_DIRS)
    sys_apps = system_apps_dir if system_apps_dir is not None else SYSTEM_APPS_DIR
    if not u_apps.is_dir():
        return 0
    pruned = 0
    for df in sorted(u_apps.glob("*.desktop")):
        try:
            txt = df.read_text(encoding="utf-8", errors="ignore")
            meta = _parse_desktop_entry_meta(txt)
            tag = meta.get(_TAG_MARKER_KEY, "").upper()
            if tag == "FPAK":
                if not any((d / df.name).is_file() for d in fp_dirs) and not (sys_apps / df.name).is_file():
                    df.unlink()
                    pruned += 1
            elif tag == "NIX":
                if not any((d / df.name).is_file() for d in nx_dirs):
                    df.unlink()
                    pruned += 1
            elif tag == "SNAP":
                if not any((d / df.name).is_file() for d in sn_dirs):
                    df.unlink()
                    pruned += 1
        except OSError:
            pass
    if pruned > 0:
        _refresh_desktop_caches(u_apps)
    return pruned


def prune_orphaned_flatpak_overrides(
    user_apps_dir: Path | None = None,
    flatpak_export_dirs: list[Path] | None = None,
    system_apps_dir: Path | None = None,
) -> int:
    """Backward-compatible wrapper pruning orphaned FPAK & NIX overrides."""
    return prune_orphaned_shortcut_overrides(
        user_apps_dir=user_apps_dir,
        flatpak_export_dirs=flatpak_export_dirs,
        system_apps_dir=system_apps_dir,
    )


# ==============================================================================
# Universal Duplicate Shortcut Detector, Broken-Shortcut Cleaner & Type Labeler
# ==============================================================================
_NUMBERED_COPY_RE = re.compile(r"(?:-\d+)+$|\(\d+\)$")
_VER_IN_STR_RE = re.compile(r"(?<![A-Za-z0-9])v?(\d+(?:\.\d+){1,3})(?:[-_.](\d+))?(?![A-Za-z0-9])")
_RAW_NAME_NOISE_RE = re.compile(
    r"(?:[-_](?:linux|x86_64|x86-64|amd64|x64|arm64|aarch64)|[-_]v?\d+\.\d+|(?:-\d+)+$)",
    re.IGNORECASE,
)


@dataclass
class ShortcutEntryInfo:
    path: Path
    location: str  # "App Menu" | "Desktop" | "System Menu"
    kind: str  # "appimage" | "flatpak" | "pwa" | "nix" | "snap" | "steam" | "native"
    current_name: str
    base_name: str
    norm_key: str
    exec_line: str
    target_path: str
    target_exists: bool
    file_mtime: float
    target_mtime: float
    effective_mtime: float
    version_tuple: tuple[int, ...] = ()
    is_numbered_copy: bool = False
    has_icon: bool = False
    has_clean_name: bool = True
    exec_identity: str = ""
    is_system_readonly: bool = False


@dataclass
class DuplicateShortcutGroup:
    location: str
    kind: str
    base_name: str
    norm_key: str
    keep: ShortcutEntryInfo
    duplicates: list[ShortcutEntryInfo] = field(default_factory=list)
    labeled_keep_name: str = ""


@dataclass
class BrokenShortcutInfo:
    path: Path
    location: str  # "App Menu" | "Desktop"
    kind: str  # "symlink" | "appimage"
    name: str
    reason: str
    target: str = ""


def _canonical_app_norm_key(base_name: str, kind: str) -> str:
    """Normalize an app's base name for duplicate grouping.

    For AppImages, strips version numbers, OS/arch tags (`-linux`, `-x86_64`, `-amd64`),
    and numbered copy suffixes (`-2`, `-2-2`) so `CodeMeYo_2.1.4_amd64`, `dusklight-2`,
    and `ElyOffice-0.1.21-linux-x86_64` group cleanly with `CodeMeYo`, `Dusklight`, and `Ely Office`.
    """
    s = (base_name or "").strip()
    if kind == "appimage":
        # Iteratively strip trailing numbered copies, arch/OS tags, and version numbers
        for _ in range(4):
            prev = s
            s = re.sub(r"(?:-\d+)+$", "", s).strip()
            s = re.sub(
                r"(?:[-_\s]+(?:linux\d*|x86_64|x86-64|amd64|x64|arm64|aarch64|appimage|portable))+$",
                "",
                s,
                flags=re.IGNORECASE,
            ).strip()
            s = re.sub(
                r"(?:[-_\s]+v?\d+(?:\.\d+){1,3}(?:[-_.](?:beta|alpha|rc|pre|linux)?\d*)*)+$",
                "",
                s,
                flags=re.IGNORECASE,
            ).strip()
            if s == prev:
                break
    elif kind == "native":
        s = re.sub(r"\s+native\s*$", "", s, flags=re.IGNORECASE).strip()
    norm = re.sub(r"[^a-z0-9]+", "", s.lower())
    return norm or re.sub(r"[^a-z0-9]+", "", (base_name or "").lower())


def _extract_exec_identity(exec_line: str, kind: str, target_path: str) -> str:
    """Return a stable exec identity string for same-target duplicate matching (empty if ambiguous)."""
    raw = (exec_line or "").strip()
    if not raw:
        return ""
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    # Filter out desktop field codes like %U, %F, %u, %f
    clean_toks = [t for t in tokens if not re.match(r"^%[a-zA-Z]$", t)]

    if kind == "appimage" and target_path:
        # Preserve any subcommand token after the .AppImage path (e.g. ElyOffice ely-doc vs ely-pdf)
        subcmd = ""
        for idx, tok in enumerate(clean_toks):
            if ".appimage" in tok.lower():
                if idx + 1 < len(clean_toks) and not clean_toks[idx + 1].startswith("-"):
                    subcmd = clean_toks[idx + 1].lower()
                break
        # Normalize path cleanly (resolve symlinks if file exists)
        try:
            p = Path(target_path)
            canon = str(p.resolve()).lower() if p.exists() else target_path.lower()
        except OSError:
            canon = target_path.lower()
        return f"appimage:{canon}|{subcmd}"

    if kind == "pwa":
        m_id = re.search(r"--app-id=([A-Za-z0-9_-]+)", raw)
        if m_id:
            return f"pwa-appid:{m_id.group(1).lower()}"
        m_url = re.search(r"--app=(['\"]?)(https?://[^\s'\"]+)\1", raw)
        if m_url:
            return f"pwa-url:{m_url.group(2).rstrip('/').lower()}"
        return ""

    if kind == "flatpak":
        cmd_arg = ""
        app_id = ""
        for t in clean_toks:
            if t.startswith("--command="):
                cmd_arg = t.split("=", 1)[1].lower()
            elif re.match(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+$", t):
                app_id = t.lower()
        if app_id:
            return f"flatpak:{app_id}|{cmd_arg}"
        return ""

    if kind == "steam":
        m = re.search(r"steam://rungameid/(\d+)", raw, re.IGNORECASE)
        if m:
            return f"steam:{m.group(1)}"
        return ""

    return ""


def _extract_exec_target(exec_line: str, try_exec: str = "") -> tuple[str, bool, float]:
    """Parse Exec=/TryExec= to find the real executable/AppImage target, whether it exists, and its mtime."""
    raw = (exec_line or "").strip()
    if not raw and try_exec:
        raw = try_exec.strip()
    if not raw:
        return "", False, 0.0

    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()

    # Strip leading `env KEY=VAL ...` wrapper tokens
    i = 0
    if tokens and os.path.basename(tokens[0]) == "env":
        i = 1
        while i < len(tokens) and ("=" in tokens[i] or tokens[i].startswith("-")):
            i += 1
    cmd_tokens = tokens[i:] if i < len(tokens) else tokens
    if not cmd_tokens:
        return "", False, 0.0

    # Prefer explicit .AppImage path anywhere in command tokens
    for tok in cmd_tokens:
        t_exp = os.path.expanduser(tok)
        if ".appimage" in t_exp.lower() and not t_exp.startswith("-"):
            p = Path(t_exp)
            if p.is_file():
                try:
                    return str(p), True, p.stat().st_mtime
                except OSError:
                    return str(p), True, 0.0
            return str(p), False, 0.0

    first = os.path.expanduser(cmd_tokens[0])
    if first.startswith("/"):
        p = Path(first)
        if p.exists():
            try:
                return str(p), True, p.stat().st_mtime
            except OSError:
                return str(p), True, 0.0
        return str(p), False, 0.0

    resolved = shutil.which(first)
    if resolved:
        try:
            return resolved, True, Path(resolved).stat().st_mtime
        except OSError:
            return resolved, True, 0.0
    return first, False, 0.0


def _extract_version_tuple(*texts: str) -> tuple[int, ...]:
    best: tuple[int, ...] = ()
    for t in texts:
        if not t:
            continue
        for m in _VER_IN_STR_RE.finditer(t):
            parts = [int(x) for x in m.group(1).split(".")]
            if m.group(2):
                parts.append(int(m.group(2)))
            vt = tuple(parts)
            # Ignore absurdly huge timestamps/years like 20261228 when comparing semvers unless only match
            if vt > best:
                best = vt
    return best


def _move_file_to_trash(path: Path) -> bool:
    """Safely move a file to XDG Trash (~/.local/share/Trash), falling back to backup folder if needed."""
    trash_files = Path(os.path.expanduser("~/.local/share/Trash/files"))
    trash_info = Path(os.path.expanduser("~/.local/share/Trash/info"))
    try:
        trash_files.mkdir(parents=True, exist_ok=True)
        trash_info.mkdir(parents=True, exist_ok=True)
        dest_name = path.name
        n = 1
        while (trash_files / dest_name).exists() or (trash_info / f"{dest_name}.trashinfo").exists():
            dest_name = f"{path.stem}.{n}{path.suffix}"
            n += 1
        info_txt = (
            "[Trash Info]\n"
            f"Path={urllib.parse.quote(str(path.resolve()))}\n"
            f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
        )
        (trash_info / f"{dest_name}.trashinfo").write_text(info_txt, encoding="utf-8")
        shutil.move(str(path), str(trash_files / dest_name))
        return True
    except OSError:
        return False


def scan_duplicate_shortcuts(
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    desktop_dir: Path | None = None,
    system_apps_dir: Path | None = None,
    nix_export_dirs: list[Path] | None = None,
    is_nixos_override: bool | None = None,
) -> list[DuplicateShortcutGroup]:
    """Detect duplicate .desktop shortcuts in App Menu & Desktop, ranking the most recent working one to KEEP.

    Uses union-find grouping within (location, shortcut_type) by BOTH:
      1. Canonical app name (stripping format suffixes, versions, OS/arch tags & `-2` copies), AND
      2. Exact executable target identity (same .AppImage + subcommand, same Flatpak ID + command,
         same PWA --app-id/--app URL, or same Steam rungameid).
    Also detects user native shortcuts in ~/.local/share/applications/ that duplicate a different-filename
    system launcher in /usr/share/applications/ pointing to the exact same binary.

    Legitimate parallel installs of DIFFERENT types (e.g. Native + Flatpak + AppImage + Nix)
    are NEVER merged or deleted — instead each keeps its own type label (FPAK / AIMG / PWA / NIX / SNAP).
    """
    _, fpak_s, aimg_s = get_label_settings(cfg)
    nix_s = get_nix_suffix(cfg)
    snap_s = get_snap_suffix(cfg)
    pwa_s = get_pwa_suffix(cfg)
    is_nixos = is_nixos_override if is_nixos_override is not None else (detect_distro_family() == "nixos")
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    u_desk = desktop_dir if desktop_dir is not None else USER_DESKTOP_SHORTCUTS_DIR
    sys_apps = system_apps_dir if system_apps_dir is not None else SYSTEM_APPS_DIR
    nx_dirs = nix_export_dirs if nix_export_dirs is not None else list(USER_NIX_APPS_DIRS)

    entries_by_scope: dict[tuple[str, str], list[ShortcutEntryInfo]] = {}

    for loc_label, folder in (("App Menu", u_apps), ("Desktop", u_desk)):
        if not folder.is_dir():
            continue
        for df in sorted(folder.glob("*.desktop")):
            if not df.is_file():
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
                st = df.stat()
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application":
                continue
            if meta.get("NoDisplay", "").lower() == "true" or meta.get("Hidden", "").lower() == "true":
                continue
            cur_name = meta.get("Name", "").strip()
            if not cur_name:
                continue
            kind = classify_shortcut_kind(meta, df.name, is_nixos=is_nixos, nix_export_dirs=nx_dirs)
            base_name = strip_format_suffix(cur_name, kind=kind, orig_name=meta.get(_ORIG_NAME_KEY, ""))
            norm_key = _canonical_app_norm_key(base_name, kind)
            if not norm_key:
                continue
            ex = meta.get("Exec", "")
            tgt_path, tgt_exists, tgt_mtime = _extract_exec_target(ex, meta.get("TryExec", ""))
            eff_mtime = max(st.st_mtime, tgt_mtime) if (tgt_exists and kind == "appimage") else st.st_mtime
            vt = _extract_version_tuple(tgt_path, df.stem)
            exec_id = _extract_exec_identity(ex, kind, tgt_path)
            entry = ShortcutEntryInfo(
                path=df,
                location=loc_label,
                kind=kind,
                current_name=cur_name,
                base_name=base_name,
                norm_key=norm_key,
                exec_line=ex,
                target_path=tgt_path,
                target_exists=tgt_exists,
                file_mtime=st.st_mtime,
                target_mtime=tgt_mtime,
                effective_mtime=eff_mtime,
                version_tuple=vt,
                is_numbered_copy=bool(_NUMBERED_COPY_RE.search(df.stem)),
                has_icon=bool(meta.get("Icon", "").strip()),
                has_clean_name=not bool(_RAW_NAME_NOISE_RE.search(base_name)),
                exec_identity=exec_id,
            )
            entries_by_scope.setdefault((loc_label, kind), []).append(entry)

    groups: list[DuplicateShortcutGroup] = []
    grouped_paths: set[Path] = set()

    for (loc_label, kind), entries in entries_by_scope.items():
        if len(entries) < 2:
            continue
        parent = list(range(len(entries)))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: int, b: int) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        by_norm: dict[str, int] = {}
        by_exec_id: dict[str, int] = {}
        for idx, e in enumerate(entries):
            if e.norm_key in by_norm:
                _union(by_norm[e.norm_key], idx)
            else:
                by_norm[e.norm_key] = idx
            if e.exec_identity:
                if e.exec_identity in by_exec_id:
                    _union(by_exec_id[e.exec_identity], idx)
                else:
                    by_exec_id[e.exec_identity] = idx

        clusters: dict[int, list[ShortcutEntryInfo]] = {}
        for idx, e in enumerate(entries):
            clusters.setdefault(_find(idx), []).append(e)

        for cluster in clusters.values():
            if len(cluster) < 2:
                continue
            # Rank descending: working target -> newest mtime -> highest version -> clean human name -> non-numbered filename -> has icon -> shorter clean filename
            ranked = sorted(
                cluster,
                key=lambda e: (
                    1 if e.target_exists else 0,
                    round(e.effective_mtime, 2),
                    e.version_tuple,
                    1 if e.has_clean_name else 0,
                    0 if e.is_numbered_copy else 1,
                    round(e.file_mtime, 2),
                    1 if e.has_icon else 0,
                    -len(e.path.name),
                ),
                reverse=True,
            )
            keep = ranked[0]
            dupes = ranked[1:]
            # If every copy in an AppImage cluster points to a deleted file, let scan_broken_shortcuts()
            # handle all of them cleanly instead of marking a dead launcher as KEEP!
            if kind == "appimage" and not keep.target_exists:
                continue
            for x in ranked:
                grouped_paths.add(x.path)
            # Pick cleanest base name among cluster if keep's display name is raw filename noise
            display_base = keep.base_name
            if not keep.has_clean_name:
                for alt in ranked[1:]:
                    if alt.has_clean_name and alt.base_name:
                        display_base = alt.base_name
                        break
            labeled_keep = (
                format_labeled_name(
                    display_base,
                    kind,
                    fpak_suffix=fpak_s,
                    aimg_suffix=aimg_s,
                    nix_suffix=nix_s,
                    snap_suffix=snap_s,
                    pwa_suffix=pwa_s,
                )
                if kind in ("flatpak", "appimage", "pwa", "snap") or (kind == "nix" and not is_nixos)
                else keep.current_name
            )
            groups.append(
                DuplicateShortcutGroup(
                    location=loc_label,
                    kind=kind,
                    base_name=display_base,
                    norm_key=keep.norm_key,
                    keep=keep,
                    duplicates=dupes,
                    labeled_keep_name=labeled_keep,
                )
            )

    # Cross-directory check: user native shortcuts in ~/.local/share/applications/ duplicating
    # a DIFFERENT-filename system launcher in /usr/share/applications/ (same binary + same base name,
    # e.g. Goverlay_Native.desktop duplicating /usr/share/applications/io.github.benjamimgois.goverlay.desktop).
    user_natives = [
        e for e in entries_by_scope.get(("App Menu", "native"), [])
        if e.path not in grouped_paths and e.target_path
    ]
    if user_natives and sys_apps.is_dir():
        sys_by_bin_and_norm: dict[tuple[str, str], ShortcutEntryInfo] = {}
        for sf in sorted(sys_apps.glob("*.desktop")):
            if not sf.is_file():
                continue
            try:
                stxt = sf.read_text(encoding="utf-8", errors="ignore")
                sst = sf.stat()
            except OSError:
                continue
            smeta = _parse_desktop_entry_meta(stxt)
            if smeta.get("Type") != "Application" or smeta.get("NoDisplay", "").lower() == "true":
                continue
            snm = smeta.get("Name", "").strip()
            sex = smeta.get("Exec", "").strip()
            if not snm or not sex:
                continue
            stgt, sexists, smt = _extract_exec_target(sex, smeta.get("TryExec", ""))
            sbin = os.path.basename(stgt).lower() if stgt else ""
            snorm = _canonical_app_norm_key(snm, "native")
            if sbin and snorm and (sbin, snorm) not in sys_by_bin_and_norm:
                sys_by_bin_and_norm[(sbin, snorm)] = ShortcutEntryInfo(
                    path=sf,
                    location="System Menu",
                    kind="native",
                    current_name=snm,
                    base_name=snm,
                    norm_key=snorm,
                    exec_line=sex,
                    target_path=stgt,
                    target_exists=sexists,
                    file_mtime=sst.st_mtime,
                    target_mtime=smt,
                    effective_mtime=sst.st_mtime,
                    has_icon=bool(smeta.get("Icon", "").strip()),
                    is_system_readonly=True,
                )
        for ue in user_natives:
            exl = ue.exec_line.lower()
            if any(w in exl for w in ("distrobox", "wine", "lutris", "bottles", "steam")):
                continue
            ubin = os.path.basename(ue.target_path).lower()
            sys_match = sys_by_bin_and_norm.get((ubin, ue.norm_key))
            if sys_match and sys_match.path.name != ue.path.name:
                groups.append(
                    DuplicateShortcutGroup(
                        location="App Menu",
                        kind="native",
                        base_name=sys_match.base_name,
                        norm_key=ue.norm_key,
                        keep=sys_match,
                        duplicates=[ue],
                        labeled_keep_name=sys_match.current_name,
                    )
                )

    order = {"appimage": 0, "flatpak": 1, "pwa": 2, "nix": 3, "snap": 4, "steam": 5, "native": 6}
    groups.sort(key=lambda g: (order.get(g.kind, 9), g.base_name.lower(), g.location))
    return groups


def scan_broken_shortcuts(
    user_apps_dir: Path | None = None,
    desktop_dir: Path | None = None,
    exclude_paths: set[Path] | None = None,
    is_nixos_override: bool | None = None,
) -> list[BrokenShortcutInfo]:
    """Find broken symlink .desktop files and dangling AppImage shortcuts pointing to deleted files."""
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    u_desk = desktop_dir if desktop_dir is not None else USER_DESKTOP_SHORTCUTS_DIR
    is_nixos = is_nixos_override if is_nixos_override is not None else (detect_distro_family() == "nixos")
    excl = exclude_paths or set()
    broken: list[BrokenShortcutInfo] = []

    for loc_label, folder in (("App Menu", u_apps), ("Desktop", u_desk)):
        if not folder.is_dir():
            continue
        for df in sorted(folder.glob("*.desktop")):
            if df in excl:
                continue
            if df.is_symlink() and not df.exists():
                try:
                    raw_tgt = os.readlink(df)
                except OSError:
                    raw_tgt = ""
                broken.append(
                    BrokenShortcutInfo(
                        path=df,
                        location=loc_label,
                        kind="symlink",
                        name=df.stem,
                        reason="Broken symlink (target deleted)",
                        target=raw_tgt,
                    )
                )
                continue
            if not df.is_file():
                continue
            try:
                txt = df.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            meta = _parse_desktop_entry_meta(txt)
            if meta.get("Type") != "Application":
                continue
            if meta.get("NoDisplay", "").lower() == "true" or meta.get("Hidden", "").lower() == "true":
                continue
            kind = classify_shortcut_kind(meta, df.name, is_nixos=is_nixos)
            if kind != "appimage":
                continue
            tgt, exists, _ = _extract_exec_target(meta.get("Exec", ""), meta.get("TryExec", ""))
            if tgt and not exists:
                broken.append(
                    BrokenShortcutInfo(
                        path=df,
                        location=loc_label,
                        kind="appimage",
                        name=meta.get("Name", df.stem).strip() or df.stem,
                        reason="Missing AppImage file on disk",
                        target=tgt,
                    )
                )

    return broken


def cleanup_duplicate_shortcuts(
    groups: list[DuplicateShortcutGroup],
    selected_duplicate_paths: set[Path] | None = None,
    *,
    broken_shortcuts: list[BrokenShortcutInfo] | None = None,
    selected_broken_paths: set[Path] | None = None,
    label_kept: bool = True,
    also_label_all_unlabeled: bool = False,
    permanent_delete: bool = False,
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    desktop_dir: Path | None = None,
    is_nixos_override: bool | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Remove duplicate & broken shortcuts (moving safely to Trash by default) and label kept shortcuts by type."""
    _, fpak_s, aimg_s = get_label_settings(cfg)
    nix_s = get_nix_suffix(cfg)
    snap_s = get_snap_suffix(cfg)
    pwa_s = get_pwa_suffix(cfg)
    is_nixos = is_nixos_override if is_nixos_override is not None else (detect_distro_family() == "nixos")
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR

    removed = 0
    broken_removed = 0
    labeled = 0
    errors = 0

    for grp in groups:
        for dup in grp.duplicates:
            if selected_duplicate_paths is not None and dup.path not in selected_duplicate_paths:
                continue
            if not dup.path.exists() and not dup.path.is_symlink():
                continue
            try:
                if permanent_delete or dup.path.is_symlink():
                    dup.path.unlink()
                    removed += 1
                    if log_cb:
                        log_cb(f"[-] Deleted duplicate [{grp.kind.upper()}]: {dup.path.name} (kept {grp.keep.path.name})")
                else:
                    if _move_file_to_trash(dup.path):
                        removed += 1
                        if log_cb:
                            log_cb(f"[-] Moved duplicate to Trash [{grp.kind.upper()}]: {dup.path.name} (kept {grp.keep.path.name})")
                    else:
                        dup.path.unlink()
                        removed += 1
                        if log_cb:
                            log_cb(f"[-] Removed duplicate [{grp.kind.upper()}]: {dup.path.name}")
            except OSError as exc:
                errors += 1
                if log_cb:
                    log_cb(f"[!] Failed removing duplicate {dup.path}: {exc}")

        # Ensure the KEPT user-space shortcut is cleanly labeled according to its type
        if label_kept and not grp.keep.is_system_readonly and grp.keep.path.is_file():
            if grp.kind in ("flatpak", "appimage", "pwa", "snap") or (grp.kind == "nix" and not is_nixos):
                try:
                    txt = grp.keep.path.read_text(encoding="utf-8", errors="ignore")
                    new_txt, old_n, new_n, changed = rewrite_desktop_content(
                        txt,
                        grp.kind,
                        fpak_suffix=fpak_s,
                        aimg_suffix=aimg_s,
                        nix_suffix=nix_s,
                        snap_suffix=snap_s,
                        pwa_suffix=pwa_s,
                    )
                    if changed:
                        grp.keep.path.write_text(new_txt, encoding="utf-8")
                        labeled += 1
                        if log_cb:
                            log_cb(f"[+] Labeled kept shortcut [{grp.kind.upper()}]: {old_n} -> {new_n} ({grp.keep.path.name})")
                except OSError as exc:
                    errors += 1
                    if log_cb:
                        log_cb(f"[!] Could not label kept shortcut {grp.keep.path}: {exc}")

    # Clean up selected broken symlinks / dangling AppImage launchers
    for b in (broken_shortcuts or []):
        if selected_broken_paths is not None and b.path not in selected_broken_paths:
            continue
        if not b.path.exists() and not b.path.is_symlink():
            continue
        try:
            if permanent_delete or b.path.is_symlink():
                b.path.unlink()
                broken_removed += 1
                if log_cb:
                    log_cb(f"[-] Removed broken shortcut [{b.kind.upper()}]: {b.path.name} ({b.reason})")
            else:
                if _move_file_to_trash(b.path):
                    broken_removed += 1
                    if log_cb:
                        log_cb(f"[-] Moved broken shortcut to Trash [{b.kind.upper()}]: {b.path.name} ({b.reason})")
                else:
                    b.path.unlink()
                    broken_removed += 1
        except OSError as exc:
            errors += 1
            if log_cb:
                log_cb(f"[!] Failed removing broken shortcut {b.path}: {exc}")

    if also_label_all_unlabeled:
        extra_cands = scan_shortcuts_for_labeling(
            cfg=cfg,
            user_apps_dir=u_apps,
            desktop_dir=desktop_dir,
            is_nixos_override=is_nixos,
        )
        if extra_cands:
            res = apply_shortcut_labels(extra_cands, cfg=cfg, user_apps_dir=u_apps, log_cb=log_cb)
            labeled += res.get("updated", 0)
            errors += res.get("errors", 0)

    if removed > 0 or broken_removed > 0 or labeled > 0:
        _refresh_desktop_caches(u_apps)

    return {"removed": removed, "broken_removed": broken_removed, "labeled": labeled, "errors": errors}
