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
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .models import USER_DESKTOP_DIR, detect_distro_family, load_config

DEFAULT_FPAK_SUFFIX = "FPAK"
DEFAULT_AIMG_SUFFIX = "AIMG"
DEFAULT_NIX_SUFFIX = "NIX"
DEFAULT_SNAP_SUFFIX = "SNAP"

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


def format_labeled_name(
    name: str,
    kind: str,
    fpak_suffix: str = DEFAULT_FPAK_SUFFIX,
    aimg_suffix: str = DEFAULT_AIMG_SUFFIX,
    nix_suffix: str = DEFAULT_NIX_SUFFIX,
    snap_suffix: str = DEFAULT_SNAP_SUFFIX,
) -> str:
    """Append ' FPAK', ' AIMG', ' NIX', or ' SNAP' cleanly without ever double-tagging."""
    raw = (name or "").strip()
    if not raw:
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
    else:
        suffix = aimg_suffix
        base = _EXISTING_AIMG_RE.sub("", raw).strip()
    if suffix and base.lower().endswith(" " + suffix.lower()):
        base = base[: -(len(suffix) + 1)].strip()
    if not base:
        return raw
    return f"{base} {suffix}"


def strip_format_suffix(name: str, kind: str = "", orig_name: str = "") -> str:
    """Return original clean app name without FPAK / AIMG / NIX / SNAP suffix."""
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
    out = _EXISTING_FPAK_RE.sub("", raw).strip()
    out = _EXISTING_AIMG_RE.sub("", out).strip()
    out = _EXISTING_NIX_RE.sub("", out).strip()
    out = _EXISTING_SNAP_RE.sub("", out).strip()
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
        if k in ("Name", "Exec", "TryExec", "Type", "NoDisplay", "Hidden", "X-Flatpak", "Comment", _TAG_MARKER_KEY, _ORIG_NAME_KEY):
            meta[k] = v.strip()
    return meta


def rewrite_desktop_content(
    text: str,
    kind: str,
    fpak_suffix: str = DEFAULT_FPAK_SUFFIX,
    aimg_suffix: str = DEFAULT_AIMG_SUFFIX,
    nix_suffix: str = DEFAULT_NIX_SUFFIX,
    snap_suffix: str = DEFAULT_SNAP_SUFFIX,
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
        else (nix_suffix if kind == "nix" else (snap_suffix if kind == "snap" else aimg_suffix))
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
                    vs, kind, fpak_suffix=fpak_suffix, aimg_suffix=aimg_suffix, nix_suffix=nix_suffix, snap_suffix=snap_suffix
                )
                out.append(f"Name={new_name}")
                continue
            if ks.startswith("Name[") and ks.endswith("]"):
                loc_new = format_labeled_name(
                    vs, kind, fpak_suffix=fpak_suffix, aimg_suffix=aimg_suffix, nix_suffix=nix_suffix, snap_suffix=snap_suffix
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
        else ("nix" if tag_val.upper() == "NIX" else ("snap" if tag_val.upper() == "SNAP" else ("appimage" if tag_val.upper() == "AIMG" else "")))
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


def _is_flatpak_desktop(meta: dict[str, str]) -> bool:
    if meta.get("X-Flatpak"):
        return True
    ex = (meta.get("Exec") or "").lower()
    return "flatpak run " in ex or "/usr/bin/flatpak run " in ex or "/usr/bin/imagineos-aerion" in ex


def _is_nix_desktop(meta: dict[str, str]) -> bool:
    ex = (meta.get("Exec") or "").lower()
    tex = (meta.get("TryExec") or "").lower()
    return "/nix/store/" in ex or ".nix-profile/" in ex or "/nix/var/nix/" in ex or "/nix/store/" in tex


def _is_snap_desktop(meta: dict[str, str]) -> bool:
    ex = (meta.get("Exec") or "").lower()
    tex = (meta.get("TryExec") or "").lower()
    return "/snap/bin/" in ex or "bamf_desktop_file_hint=/var/lib/snapd/" in ex or "/snap/bin/" in tex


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
            kind = ""
            if _is_appimage_desktop(meta, df.name):
                kind = "appimage"
            elif _is_flatpak_desktop(meta):
                kind = "flatpak"
            elif not is_nixos and _is_nix_desktop(meta):
                kind = "nix"
            elif _is_snap_desktop(meta):
                kind = "snap"
            if not kind:
                continue
            new_name = format_labeled_name(cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s)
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
            kind = ""
            if _is_appimage_desktop(meta, df.name):
                kind = "appimage"
            elif _is_flatpak_desktop(meta):
                kind = "flatpak"
            elif not is_nixos and _is_nix_desktop(meta):
                kind = "nix"
            elif _is_snap_desktop(meta):
                kind = "snap"
            if not kind:
                continue
            new_name = format_labeled_name(cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s)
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
            kind = ""
            if _is_appimage_desktop(meta, df.name):
                kind = "appimage"
            elif _is_flatpak_desktop(meta):
                kind = "flatpak"
            elif not is_nixos and _is_nix_desktop(meta):
                kind = "nix"
            elif _is_snap_desktop(meta):
                kind = "snap"
            if not kind:
                continue
            new_name = format_labeled_name(cur_name, kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s)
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

    order = {"flatpak": 0, "appimage": 1, "nix": 2, "snap": 3}
    candidates.sort(key=lambda c: (order.get(c.kind, 9), c.current_name.lower()))
    return candidates


def apply_shortcut_labels(
    candidates: list[ShortcutCandidate],
    cfg: dict | None = None,
    user_apps_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Apply FPAK / AIMG / NIX / SNAP labels to the selected ShortcutCandidate entries."""
    _, fpak_s, aimg_s = get_label_settings(cfg)
    nix_s = get_nix_suffix(cfg)
    snap_s = get_snap_suffix(cfg)
    u_apps = user_apps_dir if user_apps_dir is not None else USER_DESKTOP_DIR
    updated = 0
    errors = 0

    for c in candidates:
        try:
            src_txt = c.source_path.read_text(encoding="utf-8", errors="ignore")
            new_txt, old_n, new_n, changed = rewrite_desktop_content(
                src_txt, c.kind, fpak_suffix=fpak_s, aimg_suffix=aimg_s, nix_suffix=nix_s, snap_suffix=snap_s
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
