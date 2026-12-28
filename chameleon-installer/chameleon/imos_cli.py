"""Cross-Distro `imos` Unified CLI Wrapper powered by Chameleon Installer.

Gives users on ANY Linux distro (ImagineOS, openSUSE, Arch/CachyOS, Debian/Ubuntu,
Fedora, Gentoo, Slackware, NixOS) the exact same `imos` command-line workflow using
Chameleon's full multi-source search, install, remove, update, security & TUI engine:

  imos search <query> [--source all|native|flatpak|appimage|nix|snap|community]
  imos install <pkg|id|github-url> [--source <type>]
  imos remove <pkg|id>
  imos update
  imos status
  imos tui / imos gui / imos updater / imos tray
  imos security
  imos label-shortcuts [--apply|--restore]
  imos set-default [--restore] [--replace-updater]
  imos setup-nix [--native|--official|--single]
  imos setup-snap [--desktop|--custom-url <url>|--sideload]
  imos hide-snaps / imos show-snaps
  imos self-update [--force]
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __app_name__, __version__
from .backends import (
    apply_selected_updates,
    execute_app_action,
    list_installed_appimages,
    list_installed_flatpaks,
    list_installed_native,
    unified_search,
)
from .backup_migration import (
    MIGRATION_CAVEATS,
    BackupOptions,
    ImportOptions,
    export_migration_bundle,
    import_migration_bundle,
    inspect_migration_bundle,
)
from .default_manager import (
    get_default_manager_status,
    launch_tray_daemon,
    set_chameleon_as_default_package_manager,
    set_replace_native_updater,
)
from .models import AppItem, get_distro_info, get_edition_summary, load_config, save_config
from .nix_backend import detect_nix_status
from .security_cve import scan_installed_security_advisories
from .self_update import perform_chameleon_self_update
from .shortcut_labels import (
    apply_shortcut_labels,
    cleanup_duplicate_shortcuts,
    prune_orphaned_shortcut_overrides,
    restore_shortcut_labels,
    scan_broken_shortcuts,
    scan_duplicate_shortcuts,
    scan_shortcuts_for_labeling,
)
from .snap_backend import detect_snap_status, should_show_snaps

PURPLE = "\033[1;35m"
CYAN = "\033[1;36m"
GREEN = "\033[1;32m"
YELLOW = "\033[1;33m"
RED = "\033[1;31m"
DIM = "\033[2m"
RESET = "\033[0m"


def _active_sources(source_filter: str = "all") -> set[str]:
    d = get_distro_info()
    cfg = load_config()
    sf = (source_filter or "all").strip().lower()
    if sf == "native":
        return {d["native_type"]}
    if sf == "community":
        return {d["community_type"]}
    if sf in ("flatpak", "appimage", "nix", "snap", "pwa"):
        return {sf}
    srcs = {d["native_type"], "flatpak", "appimage"}
    if bool(cfg.get("include_pwa_search", True)):
        srcs.add("pwa")
    if bool(cfg.get("include_nix_search", True)) or d["family"] == "nixos":
        srcs.add("nix")
    if should_show_snaps(cfg=cfg):
        srcs.add("snap")
    comm_key = f"{d['community_type']}_search_enabled"
    if bool(cfg.get(comm_key, False)):
        srcs.add(d["community_type"])
    return srcs


def _print_help() -> None:
    d = get_distro_info()
    print(f"{PURPLE}imos (Chameleon CLI v{__version__}){RESET} — Unified Cross-Distro Package & App Store CLI")
    print(f"{DIM}System: {get_edition_summary()}{RESET}\n")
    print("Usage: imos <command> [args]\n")
    print("Commands:")
    print(f"  {CYAN}imos search <query> [--source all|native|flatpak|appimage|nix|snap|community]{RESET}")
    print("      Search across native repos, Flatpak, AppImage, Nixpkgs/Flakes, Snap & community repos")
    print(f"  {CYAN}imos install <app|id|owner/repo> [--source <type>]{RESET}")
    print("      Install from any Chameleon source (auto-labels FPAK / AIMG / NIX / SNAP shortcuts)")
    print(f"  {CYAN}imos remove <app|id>{RESET}                  Remove an installed native, Flatpak, AppImage, Nix, or Snap app")
    print(f"  {CYAN}imos update{RESET}                           Update System, Flatpaks, AppImages, Nix, Snaps & Chameleon")
    print(f"  {CYAN}imos status{RESET}                           Show fastfetch + distro/backend/updater status")
    print(f"  {CYAN}imos tui{RESET}                              Launch Chameleon-TUI interactive terminal app store")
    print(f"  {CYAN}imos gui | imos updater{RESET}               Launch Chameleon GUI (or directly to System Updater)")
    print(f"  {CYAN}imos tray{RESET}                             Launch Chameleon taskbar update & CVE notifier")
    print(f"  {CYAN}imos security{RESET}                         Run installed-app CVE & distro security advisory audit")
    print(f"  {CYAN}imos label-shortcuts [--apply|--restore]{RESET}  Label/restore FPAK, AIMG, NIX & SNAP shortcuts")
    print(f"  {CYAN}imos set-default [--restore] [--replace-updater]{RESET}  Set Chameleon as default pkgmgr & tray updater")
    print(f"  {CYAN}imos setup-nix [--native|--official|--single]{RESET}     Install Nix package manager on any distro")
    print(f"  {CYAN}imos setup-snap [--desktop|--custom-url <url>|--sideload]{RESET}  Set up snapd or 3rd-party Snap backend")
    print(f"  {CYAN}imos hide-snaps | imos show-snaps{RESET}     Completely hide or restore Snap visibility")
    print(f"  {CYAN}imos backup [out.tar.gz] [--no-binaries] [--include-configs]{RESET}")
    print("      Export Flatpaks, AppImages, PWAs, Nix, Snaps, Native apps & data for cross-PC migration")
    print(f"  {CYAN}imos import <bundle.tar.gz> [--dry-run] [--no-native]{RESET}")
    print("      Verify & import a Chameleon migration bundle onto this computer")
    print(f"  {CYAN}imos inspect-backup <bundle.tar.gz>{RESET}   Inspect bundle inventory & migration caveats")
    print(f"  {CYAN}imos self-update [--force]{RESET}            Update Chameleon Installer, TUI & imos CLI")


def _cmd_search(args: list[str]) -> int:
    source_filter = "all"
    q_parts: list[str] = []
    i = 0
    while i < len(args):
        if args[i] in ("--source", "-s") and i + 1 < len(args):
            source_filter = args[i + 1]
            i += 2
            continue
        if args[i] == "--community":
            source_filter = "community"
            i += 1
            continue
        q_parts.append(args[i])
        i += 1
    query = " ".join(q_parts).strip()
    if not query:
        print(f"{RED}[!] Usage: imos search <query> [--source all|native|flatpak|appimage|nix|snap|community]{RESET}", file=sys.stderr)
        return 2

    srcs = _active_sources(source_filter)
    print(f"{PURPLE}[*] Searching ({', '.join(sorted(srcs))}) for '{query}'…{RESET}")
    hits = unified_search(query, sources=srcs, include_community=(source_filter == "community"))
    if not hits:
        print(f"{YELLOW}[!] No results matched '{query}'.{RESET}")
        return 0
    for idx, it in enumerate(hits[:35], 1):
        inst_mark = f" {GREEN}[installed]{RESET}" if it.installed else ""
        src_tag = it.badge_meta.get("short") or it.source_type
        ver = (it.version or "")[:18]
        summ = (it.summary or "")[:64]
        print(f"  {CYAN}{idx:2d}.{RESET} [{PURPLE}{src_tag:9s}{RESET}] {it.name} ({ver}){inst_mark}")
        print(f"      {DIM}ref: {it.install_ref or it.id}  ·  {summ}{RESET}")
    print(f"\n{DIM}Install any match with: imos install <ref> [--source <type>]  |  Or browse visually: imos tui{RESET}")
    return 0


def _pick_best_item(query: str, source_filter: str) -> AppItem | None:
    d = get_distro_info()
    # Direct GitHub URL or owner/repo -> AppImage install directly!
    if query.startswith(("https://github.com/", "http://github.com/")) or (
        "/" in query and not query.startswith("/") and len(query.split("/")) == 2 and source_filter in ("all", "appimage")
    ):
        return AppItem(
            id=f"appimage:{query}",
            name=query.rstrip("/").split("/")[-1],
            summary=f"AppImage from {query}",
            version="Latest",
            source_type="appimage",
            source_label="AppImage",
            install_ref=query,
        )
    srcs = _active_sources(source_filter)
    hits = unified_search(query, sources=srcs, include_community=(source_filter == "community"))
    if not hits:
        return None
    qlow = query.lower()
    for it in hits:
        if (it.install_ref or "").lower() == qlow or it.name.lower() == qlow or it.id.lower() == qlow:
            return it
    return hits[0]


def _cmd_install(args: list[str]) -> int:
    source_filter = "all"
    targets: list[str] = []
    i = 0
    while i < len(args):
        if args[i] in ("--source", "-s") and i + 1 < len(args):
            source_filter = args[i + 1]
            i += 2
            continue
        targets.append(args[i])
        i += 1
    if not targets:
        print(f"{RED}[!] Usage: imos install <pkg|id|owner/repo> [--source native|flatpak|appimage|nix|snap]{RESET}", file=sys.stderr)
        return 2
    cfg = load_config()
    rc_all = 0
    for tgt in targets:
        item = _pick_best_item(tgt, source_filter)
        if item is None:
            print(f"{RED}[!] Package '{tgt}' not found across active Chameleon sources.{RESET}", file=sys.stderr)
            rc_all = 1
            continue
        print(f"{PURPLE}[*] Installing {item.name} [{item.source_label}] ({item.install_ref or item.id})…{RESET}")
        ok, msg, reboot = execute_app_action("install", item, cfg, log_cb=print)
        print(f"{GREEN if ok else RED}[{'+' if ok else '!'}] {msg}{RESET}")
        if reboot:
            print(f"{YELLOW}[*] Reboot recommended to activate the new system snapshot.{RESET}")
        if not ok:
            rc_all = 1
    return rc_all


def _cmd_remove(args: list[str]) -> int:
    if not args:
        print(f"{RED}[!] Usage: imos remove <pkg|id>{RESET}", file=sys.stderr)
        return 2
    cfg = load_config()
    installed = list_installed_appimages() + list_installed_flatpaks() + list_installed_native()
    rc_all = 0
    for tgt in args:
        tlow = tgt.lower()
        match = next(
            (
                it for it in installed
                if (it.install_ref or "").lower() == tlow or it.name.lower() == tlow or it.id.lower() == tlow
            ),
            None,
        )
        if match is None:
            # Fallback to native package removal
            d = get_distro_info()
            match = AppItem(
                id=f"{d['native_type']}:{tgt}",
                name=tgt,
                summary="",
                version="",
                source_type=d["native_type"],
                source_label=d["native_label"],
                install_ref=tgt,
                installed=True,
            )
        print(f"{PURPLE}[*] Removing {match.name} [{match.source_label}]…{RESET}")
        ok, msg, _ = execute_app_action("remove", match, cfg, log_cb=print)
        print(f"{GREEN if ok else RED}[{'+' if ok else '!'}] {msg}{RESET}")
        if not ok:
            rc_all = 1
    return rc_all


def _cmd_status() -> int:
    if shutil.which("fastfetch"):
        subprocess.run(["fastfetch"], check=False)
        print("")
    d = get_distro_info()
    dm = get_default_manager_status()
    nx = detect_nix_status()
    sn = detect_snap_status()
    print(f"{PURPLE}imos · Chameleon Cross-Distro Status (v{__version__}){RESET}")
    print(f"  {CYAN}System:{RESET}          {get_edition_summary()}")
    print(f"  {CYAN}Default PkgMgr:{RESET}  {'Yes' if dm['is_default_pkgmgr'] else 'No'}  |  Tray Notifier: {'Enabled' if dm['tray_autostart'] else 'Off'}")
    print(f"  {CYAN}Nixpkgs:{RESET}         {'Active (' + (nx['version'] or 'installed') + ')' if nx['installed'] else 'Optional (imos setup-nix)'}")
    print(f"  {CYAN}Snap / snapd:{RESET}    {'Hidden' if sn['hide_snaps'] else ('Active (' + (sn['version'] or 'installed') + ')' if sn['installed'] else 'Optional (imos setup-snap)')}")
    print(f"  {CYAN}Quick Tools:{RESET}     imos search <app> · imos install <app> · imos update · imos tui · imos gui")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        _print_help()
        return 0

    cmd = args[0].lower()
    rest = args[1:]

    if cmd in ("search", "se", "find"):
        return _cmd_search(rest)
    if cmd in ("install", "in", "add"):
        return _cmd_install(rest)
    if cmd in ("remove", "rm", "uninstall"):
        return _cmd_remove(rest)
    if cmd in ("update", "up", "upgrade"):
        ok, msg, reboot = apply_selected_updates("all", log_cb=print)
        print(f"{GREEN if ok else RED}[{'+' if ok else '!'}] {msg}{RESET}")
        if reboot:
            print(f"{YELLOW}[*] Reboot recommended to apply system updates.{RESET}")
        return 0 if ok else 1
    if cmd == "status":
        return _cmd_status()
    if cmd == "tui":
        from .tui import main as tui_main
        return tui_main(rest)
    if cmd in ("gui", "store", "chameleon"):
        from .ui import main as gui_main
        return gui_main(rest)
    if cmd in ("updater", "updates"):
        from .ui import main as gui_main
        return gui_main(["--updates", *rest])
    if cmd == "tray":
        ok = launch_tray_daemon()
        print("[+] Launched Chameleon Taskbar Update Notifier." if ok else "[!] Could not start chameleon-tray.")
        return 0 if ok else 1
    if cmd in ("security", "audit", "cve"):
        audit = scan_installed_security_advisories(log_cb=print)
        print(f"\n{PURPLE}=== Security Advisories — {audit.distro_name} ==={RESET}")
        print(f"Scanned {audit.scanned_packages} packages | CRIT: {audit.counts['CRITICAL']} | HIGH: {audit.counts['HIGH']} | MED: {audit.counts['MEDIUM']} | LOW: {audit.counts['LOW']}")
        for adv in audit.installed_advisories[:20]:
            print(f"  [{adv.severity} {adv.max_cvss:.1f}] {adv.display_name} ({adv.source_type}): {', '.join(adv.cve_ids[:2])} — {adv.summary}")
        return 0
    if cmd == "backup":
        import platform as _plat
        import time as _tm
        from pathlib import Path as _Path

        pos = [a for a in rest if not a.startswith("-")]
        out_p = _Path(pos[0]).expanduser() if pos else (_Path.home() / f"chameleon-backup-{(_plat.node() or 'linux').split('.')[0]}-{_tm.strftime('%Y%m%d')}.tar.gz")
        opts = BackupOptions(
            include_appimage_binaries=("--no-binaries" not in rest),
            include_app_configs=("--include-configs" in rest),
        )
        ok, msg, _ = export_migration_bundle(out_p, options=opts, log_cb=print)
        print(f"{GREEN if ok else RED}[{'+' if ok else '!'}] {msg}{RESET}")
        if ok:
            print(f"\n{YELLOW}Migration Caveats to Keep in Mind:{RESET}")
            for title, desc in MIGRATION_CAVEATS[:4]:
                print(f"  • {title}: {desc}")
        return 0 if ok else 1
    if cmd == "inspect-backup":
        from pathlib import Path as _Path

        if not rest:
            print(f"{RED}[!] Usage: imos inspect-backup <bundle.tar.gz>{RESET}", file=sys.stderr)
            return 2
        ok, msg, info = inspect_migration_bundle(_Path(rest[0]).expanduser())
        if not ok:
            print(f"{RED}[!] {msg}{RESET}", file=sys.stderr)
            return 1
        m = info["manifest"]
        print(f"{PURPLE}=== Chameleon Backup Bundle ==={RESET}")
        print(f"  Source   : {m.get('source_host')} — {m.get('source_distro')} ({m.get('source_family')} / {m.get('source_arch')})")
        print(f"  Created  : {m.get('created_at')}")
        print(f"  Contents : {len(m.get('flatpaks', []))} Flatpaks · {len(m.get('appimages', []))} AppImages · {len(m.get('pwas', []))} PWAs · {len(m.get('nix_packages', []))} Nix · {len(m.get('snaps', []))} Snaps · {len(m.get('native_packages', []))} Native")
        for w in info.get("warnings", []):
            print(f"  {YELLOW}⚠ {w}{RESET}")
        return 0
    if cmd == "import":
        from pathlib import Path as _Path

        pos = [a for a in rest if not a.startswith("-")]
        if not pos:
            print(f"{RED}[!] Usage: imos import <bundle.tar.gz> [--dry-run] [--no-native]{RESET}", file=sys.stderr)
            return 2
        opts = ImportOptions(
            restore_native=("--no-native" not in rest),
            restore_app_configs=("--include-configs" in rest),
            dry_run=("--dry-run" in rest),
        )
        rep = import_migration_bundle(_Path(pos[0]).expanduser(), options=opts, log_cb=print)
        print(f"{GREEN if rep.ok else RED}[{'+' if rep.ok else '!'}] {rep.summary}{RESET}")
        for n in rep.notes:
            print(f"  {YELLOW}⚠ {n}{RESET}")
        return 0 if rep.ok else 1
    if cmd in ("dedupe-shortcuts", "clean-shortcuts"):
        groups = scan_duplicate_shortcuts()
        dupe_paths = {d.path for g in groups for d in g.duplicates}
        broken = [] if "--no-broken" in rest else scan_broken_shortcuts(exclude_paths=dupe_paths)
        if not groups and not broken:
            print("[+] No duplicate or broken shortcuts found in App Menu or Desktop!")
            return 0
        total_dupes = sum(len(g.duplicates) for g in groups)
        print(f"[*] Found {total_dupes} duplicate shortcut(s) across {len(groups)} app(s) + {len(broken)} broken shortcut(s):")
        for g in groups:
            print(f"  [{g.kind.upper():8s}] {g.base_name} ({g.location}) -> KEEP {g.keep.path.name} ({g.labeled_keep_name})")
            for d in g.duplicates:
                print(f"      REMOVE: {d.path.name} ({'OK' if d.target_exists else 'missing target'})")
        for b in broken:
            print(f"  [BROKEN  ] {b.name} ({b.location}) -> REMOVE: {b.path.name} ({b.reason})")
        if "--apply" in rest:
            res = cleanup_duplicate_shortcuts(
                groups,
                broken_shortcuts=broken,
                label_kept=("--no-label" not in rest),
                also_label_all_unlabeled=("--label-all" in rest),
                permanent_delete=("--permanent" in rest),
                log_cb=print,
            )
            print(f"[+] Removed {res['removed']} duplicate + {res['broken_removed']} broken shortcut(s), labeled {res['labeled']} shortcut(s) ({res['errors']} error(s)).")
        else:
            print("\nDry-run only. Re-run with 'imos dedupe-shortcuts --apply --label-all' to clean duplicates & broken shortcuts (moves safely to Trash by default).")
        return 0
    if cmd == "label-shortcuts":
        if "--restore" in rest:
            res = restore_shortcut_labels(log_cb=print)
            print(f"[+] Restored {res['restored']} shortcut(s).")
            return 0
        prune_orphaned_shortcut_overrides()
        cands = scan_shortcuts_for_labeling()
        if not cands:
            print("[+] All detected Flatpak, AppImage, Nix & Snap shortcuts are already labeled.")
            return 0
        for c in cands:
            print(f"  [{c.kind.upper():8s}] {c.current_name} -> {c.new_name}  ({c.location})")
        if "--apply" in rest:
            res = apply_shortcut_labels(cands, log_cb=print)
            print(f"[+] Labeled {res['updated']} shortcut(s).")
        else:
            print("\nDry-run only. Re-run with 'imos label-shortcuts --apply' to apply (or '--restore' to undo).")
        return 0
    if cmd in ("set-default", "default"):
        en = "--restore" not in rest
        ok, msg = set_chameleon_as_default_package_manager(enable=en)
        print(f"[{'+' if ok else '!'}] {msg}")
        if "--replace-updater" in rest or en:
            _, umsg = set_replace_native_updater(enable=en)
            print(f"[+] {umsg}")
        return 0 if ok else 1
    if cmd == "setup-nix":
        method = (
            "native_pkg" if "--native" in rest
            else ("official_single" if "--single" in rest else ("official_daemon" if ("--official" in rest or "--daemon" in rest) else "determinate"))
        )
        ok, msg, _ = apply_selected_updates("nix_setup", target_ref=method, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if cmd == "setup-snap":
        custom_u = ""
        if "--custom-url" in rest:
            ci = rest.index("--custom-url")
            if ci + 1 < len(rest):
                custom_u = rest[ci + 1]
        method = (
            "custom_store" if custom_u
            else ("sideload_squashfs" if "--sideload" in rest else ("snapd_desktop_glib" if "--desktop" in rest else "snapd_native"))
        )
        ref = f"{method}|{custom_u}" if custom_u else method
        ok, msg, _ = apply_selected_updates("snap_setup", target_ref=ref, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if cmd in ("auto-update", "autoupdate"):
        cfg = load_config()
        sub = (rest[0].lower() if rest else "status")
        if sub in ("on", "enable", "true", "1"):
            cfg["auto_self_update_force"] = True
            save_config(cfg)
            print("[+] Silent automatic Chameleon self-updates ENABLED (zero-password background updates).")
        elif sub in ("off", "disable", "false", "0"):
            cfg["auto_self_update_force"] = False
            save_config(cfg)
            print("[+] Silent automatic Chameleon self-updates DISABLED (manual updates only).")
        else:
            st = bool(cfg.get("auto_self_update_force", True))
            print(f"Chameleon Silent Auto-Update: {'ENABLED (default)' if st else 'DISABLED'}")
            print("  Toggle with: imos auto-update on | off")
        return 0
    if cmd in ("hide-snaps", "show-snaps"):
        cfg = load_config()
        cfg["hide_snaps"] = cmd == "hide-snaps"
        save_config(cfg)
        print("[+] Snap / snapd completely hidden." if cfg["hide_snaps"] else "[+] Snap / snapd visibility enabled.")
        return 0
    if cmd == "self-update":
        ok, msg, _ = perform_chameleon_self_update(force_reinstall=("--force" in rest), log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1

    print(f"{RED}[!] Unknown imos command: '{cmd}'. Run 'imos --help' for usage.{RESET}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
