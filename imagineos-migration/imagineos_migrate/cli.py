"""CLI entrypoints for imagineos-convert (Phase 1) and imagineos-migrate (Phase 2)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .convert_opensuse import (
    build_conversion_plan,
    detect_opensuse_environment,
    execute_opensuse_conversion,
)
from .kde_app_migrator import (
    export_migration_bundle,
    format_size,
    import_from_mounted_home,
    import_migration_bundle,
    inspect_migration_bundle,
    scan_home_for_migration,
    undo_last_kde_import,
)


def main_convert(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="imagineos-convert",
        description="Safely convert an existing openSUSE install (Leap, Tumbleweed, Slowroll, MicroOS/Kalpa, derivatives) to ImagineOS.",
    )
    parser.add_argument("--gui", action="store_true", help="Launch the Qt6 Conversion & Migration GUI")
    parser.add_argument("--plan", "--dry-run", dest="dry_run", action="store_true", help="Run preflight checks & preview conversion plan without modifying the system")
    parser.add_argument("--mode", choices=["full", "core"], default="full", help="full = KDE Plasma 6 + ImagineOS; core = keep current DE, add ImagineOS repos/tools")
    parser.add_argument("--apply-theme", action="store_true", help="Back up current ~/.config and apply Custom KDE Plasma Desktop theme")
    parser.add_argument("--enable-selinux", action="store_true", help="Opt into AppArmor -> SELinux migration (schedules /.autorelabel on next boot)")
    parser.add_argument("--yes", action="store_true", help="Proceed non-interactively after preflight checks pass")
    parser.add_argument("--version", action="version", version=f"imagineos-convert {__version__}")
    args = parser.parse_args(argv)

    if args.gui:
        from .gui import launch_gui
        return launch_gui(initial_tab=0)

    env = detect_opensuse_environment()
    plan = build_conversion_plan(
        env,
        mode=args.mode,
        apply_theme_to_user=args.apply_theme,
        enable_selinux=args.enable_selinux,
    )
    print(f"=== ImagineOS openSUSE Converter v{__version__} ===")
    print(f"Detected : {env.pretty_name} (flavor={env.flavor}, arch={env.arch}, fs={env.root_fs}, free={env.free_gb:.1f} GB)")
    print(f"Target   : ImagineOS {plan.target_edition.title()} (mode={plan.mode})")
    print("\n-- Preflight Checks --")
    for c in plan.checks:
        print(f"  [{c.status:5s}] {c.title}\n          {c.detail}")
    print("\n-- Conversion Steps --")
    for st in plan.steps:
        print(f"  {st}")

    if not plan.can_proceed:
        print("\n[!] Conversion blocked by preflight check(s) above. System was not modified.")
        return 1

    if args.dry_run:
        print("\n[DRY-RUN] All preflight checks passed. Re-run without --dry-run to execute.")
        return 0

    if not args.yes:
        ans = input("\nProceed with in-place conversion to ImagineOS? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("Cancelled (system unchanged).")
            return 0

    ok, msg = execute_opensuse_conversion(plan, dry_run=False, log_cb=print)
    print(f"\n[{'+' if ok else '!'}] {msg}")
    return 0 if ok else 1


def main_migrate(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="imagineos-migrate",
        description="Migrate KDE Plasma settings & Native/Flatpak/AppImage app data from any Linux distro into ImagineOS.",
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("gui", help="Launch the Qt6 Conversion & Migration GUI")
    sub.add_parser("scan", help="Inspect current home folder for migratable KDE settings & app data")

    p_exp = sub.add_parser("export", help="Export KDE settings & Native/Flatpak/AppImage app data to a portable .tar.gz bundle")
    p_exp.add_argument("-o", "--output", default=str(Path.home() / f"imagineos-migration-{os.environ.get('USER', 'user')}.tar.gz"))
    p_exp.add_argument("--home", default=str(Path.home()))
    p_exp.add_argument("--no-kde", action="store_true")
    p_exp.add_argument("--no-native-data", action="store_true")
    p_exp.add_argument("--no-flatpak-data", action="store_true")
    p_exp.add_argument("--include-appimage-bins", action="store_true")

    p_imp = sub.add_parser("import", help="Import a migration bundle (.tar.gz) or mounted /home/<user> folder into ImagineOS")
    p_imp.add_argument("source", help="Path to .tar.gz migration bundle or mounted /home/<user> directory")
    p_imp.add_argument("--target-home", default=str(Path.home()))
    p_imp.add_argument("--no-kde", action="store_true")
    p_imp.add_argument("--no-native-data", action="store_true")
    p_imp.add_argument("--no-flatpak-data", action="store_true")
    p_imp.add_argument("--no-bridge", action="store_true", help="Do not bridge native app configs into Flatpak sandboxes")

    p_ins = sub.add_parser("inspect", help="Inspect contents of a migration bundle without importing")
    p_ins.add_argument("bundle")

    sub.add_parser("undo", help="Restore the most recent pre-migration KDE ~/.config backup")
    parser.add_argument("--version", action="version", version=f"imagineos-migrate {__version__}")

    args = parser.parse_args(argv)
    if args.cmd in (None, "gui"):
        from .gui import launch_gui
        return launch_gui(initial_tab=1)

    if args.cmd == "scan":
        inv = scan_home_for_migration(Path.home())
        print(f"Source Home   : {inv['source_home']} ({inv['source_distro']['pretty_name']})")
        print(f"KDE Settings  : {len(inv['kde_files'])} configs ({format_size(inv['kde_bytes'])})")
        print(f"Plasmoids     : {len(inv['plasmoids_compatible'])} Plasma-6 OK, {len(inv['plasmoids_quarantined'])} Plasma-5 quarantined")
        print(f"Native Data   : {len(inv['native_app_data'])} app dirs ({format_size(inv['native_data_bytes'])})")
        print(f"Flatpaks      : {len(inv['flatpaks'])} apps ({format_size(inv['flatpak_data_bytes'])} saved data)")
        print(f"AppImages     : {len(inv['appimages'])} binaries ({format_size(inv['appimage_bytes'])})")
        print(f"Mapped Apps   : {len(inv['mapped_apps'])} reinstallable on ImagineOS")
        return 0

    if args.cmd == "export":
        export_migration_bundle(
            Path(args.output),
            home_dir=Path(args.home),
            include_kde=not args.no_kde,
            include_native_app_data=not args.no_native_data,
            include_flatpak_data=not args.no_flatpak_data,
            include_appimage_binaries=args.include_appimage_bins,
            log_cb=print,
        )
        return 0

    if args.cmd == "inspect":
        man = inspect_migration_bundle(Path(args.bundle))
        print(f"Created : {man.get('created_at')} | User: {man.get('source_user')} | OS: {(man.get('source_distro') or {}).get('pretty_name')}")
        print(f"Counts  : {man.get('exported_counts')}")
        print(f"Flatpaks: {len(man.get('flatpaks') or [])} | Mapped Apps: {len(man.get('mapped_apps') or [])} | AppImages: {len(man.get('appimages') or [])}")
        return 0

    if args.cmd == "import":
        src = Path(args.source)
        if src.is_dir():
            import_from_mounted_home(
                src,
                target_home=Path(args.target_home),
                import_kde=not args.no_kde,
                import_native_app_data=not args.no_native_data,
                import_flatpak_data=not args.no_flatpak_data,
                bridge_native_to_flatpak=not args.no_bridge,
                log_cb=print,
            )
        else:
            import_migration_bundle(
                src,
                target_home=Path(args.target_home),
                import_kde=not args.no_kde,
                import_native_app_data=not args.no_native_data,
                import_flatpak_data=not args.no_flatpak_data,
                bridge_native_to_flatpak=not args.no_bridge,
                log_cb=print,
            )
        return 0

    if args.cmd == "undo":
        ok, msg = undo_last_kde_import(log_cb=print)
        return 0 if ok else 1

    return 0
