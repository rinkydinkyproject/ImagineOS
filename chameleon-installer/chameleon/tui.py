"""Chameleon-TUI — Terminal User Interface for Chameleon Installer (Zero Extra Deps).

Styled with ImagineOS's signature purple terminal palette (256-color purple with
automatic 8-color/monochrome fallback). Shares 100% of Chameleon's backends:
  - Mixed-source Discover storefront & unified Search across all 6 Linux distro families
  - YaST-style interactive Dependency Preflight & Conflict Resolver
  - Live OSV.dev CVE Security Scores, CVSS v3.1 & Urgency Advisories
  - 6-tier AppImage Auto-Discovery & Zero-Rate-Limit Updates
  - Built-in Help & Distro Packaging Guide
"""
from __future__ import annotations

import curses
import sys
import textwrap
from typing import Any

from . import __app_name__, __version__
from .appimage_engine import (
    cleanup_duplicate_appimages,
    discover_system_appimages,
    find_duplicate_appimages,
    format_bytes,
)
from .backends import (
    apply_selected_updates,
    check_all_updates,
    enrich_item_detail,
    execute_app_action,
    execute_dependency_resolution,
    list_flatpak_remotes,
    list_installed_appimages,
    list_installed_flatpaks,
    list_installed_native,
    list_native_repos,
    load_storefront_section,
    preflight_check_install,
    unified_search,
)
from .help_content import HELP_SECTIONS, get_active_distro_help_tip
from .models import AppItem, get_distro_info, get_edition_summary, load_config, save_config
from .security_cve import fetch_security_report, scan_installed_security_advisories
from .self_update import check_chameleon_self_update, perform_chameleon_self_update
from .shortcut_labels import (
    apply_shortcut_labels,
    cleanup_duplicate_shortcuts,
    prune_orphaned_flatpak_overrides,
    restore_shortcut_labels,
    scan_broken_shortcuts,
    scan_duplicate_shortcuts,
    scan_shortcuts_for_labeling,
)

# Color pair IDs
C_PURPLE_HDR = 1
C_PURPLE_TXT = 2
C_SEL = 3
C_CYAN = 4
C_GREEN = 5
C_YELLOW = 6
C_RED = 7
C_MUTED = 8


def _init_colors() -> None:
    if not curses.has_colors():
        return
    curses.start_color()
    try:
        curses.use_default_colors()
    except Exception:
        pass
    if curses.COLORS >= 256:
        curses.init_pair(C_PURPLE_HDR, 231, 54)   # White on Deep ImagineOS Purple
        curses.init_pair(C_PURPLE_TXT, 177, -1)   # Bright Lavender/Purple text
        curses.init_pair(C_SEL, 231, 93)          # White on Vivid Purple highlight
        curses.init_pair(C_CYAN, 81, -1)          # Flatpak / Native teal-cyan
        curses.init_pair(C_GREEN, 84, -1)         # Installed / Safe green
        curses.init_pair(C_YELLOW, 221, -1)       # Stars / Community / Medium amber
        curses.init_pair(C_RED, 203, -1)          # Critical / High CVE / Caution red
        curses.init_pair(C_MUTED, 246, -1)        # Muted gray
    else:
        curses.init_pair(C_PURPLE_HDR, curses.COLOR_WHITE, curses.COLOR_MAGENTA)
        curses.init_pair(C_PURPLE_TXT, curses.COLOR_MAGENTA, -1)
        curses.init_pair(C_SEL, curses.COLOR_BLACK, curses.COLOR_MAGENTA)
        curses.init_pair(C_CYAN, curses.COLOR_CYAN, -1)
        curses.init_pair(C_GREEN, curses.COLOR_GREEN, -1)
        curses.init_pair(C_YELLOW, curses.COLOR_YELLOW, -1)
        curses.init_pair(C_RED, curses.COLOR_RED, -1)
        curses.init_pair(C_MUTED, curses.COLOR_WHITE, -1)


def _safe_addstr(win, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    max_len = max(0, w - x - 1)
    if max_len <= 0:
        return
    try:
        win.addstr(y, x, text[:max_len], attr)
    except curses.error:
        pass


class ChameleonTUI:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.cfg = load_config()
        self.distro = get_distro_info()
        self.tab = 1  # 1=Discover, 2=Search, 3=Updates, 4=MyApps, 5=Sources, 6=Security, 7=Help
        self.items: list[AppItem] = []
        self.updates: list[Any] = []
        self.sources_rows: list[tuple[str, str, str]] = []
        self.security_lines: list[tuple[str, int]] = []
        self.sel = 0
        self.scroll = 0
        self.status = f"Ready — {get_edition_summary()}"
        self.search_query = ""
        self.include_community = bool(self.cfg.get(f"{self.distro['community_type']}_search_enabled", False))
        self.help_lines: list[tuple[str, int]] = []
        self._build_help_lines()

    def _build_help_lines(self) -> None:
        self.help_lines = [
            ("YOUR SYSTEM ENVIRONMENT", C_PURPLE_TXT),
            (get_active_distro_help_tip(), 0),
            ("", 0),
        ]
        for title, body in HELP_SECTIONS:
            self.help_lines.append((title, C_PURPLE_TXT))
            for para in body.splitlines():
                self.help_lines.append((para, 0))
            self.help_lines.append(("", 0))

    def _set_status(self, msg: str) -> None:
        self.status = msg
        self._draw()

    def _load_tab(self, tab: int) -> None:
        self.tab = tab
        self.sel = 0
        self.scroll = 0
        if tab == 1:
            self._set_status("Loading multi-source Discover storefront…")
            shelves = load_storefront_section("discover")
            flat: list[AppItem] = []
            for sh_items in shelves.values():
                flat.extend(sh_items)
            self.items = flat
            self.status = f"Discover: {len(self.items)} apps (Native, Flatpak, AppImage & Community) — Enter for Details"
        elif tab == 2:
            if not self.items and self.search_query:
                self._do_search(self.search_query)
            else:
                self.status = "Press '/' or 's' to search all sources, 'c' to toggle community packages."
        elif tab == 3:
            self._set_status("Checking AppImages, Flatpaks & native updates (with CVE scoring)…")
            self.updates = check_all_updates()
            self.status = (
                f"Found {len(self.updates)} update(s) — Press 'u' Update All, 'a' Auto-Discover AppImages"
                if self.updates
                else "Everything is up to date! Press 'a' to Auto-Discover System AppImages."
            )
        elif tab == 4:
            self._set_status("Loading installed AppImages, Flatpaks & native packages…")
            ai = list_installed_appimages()
            fp = list_installed_flatpaks()
            nat = list_installed_native("", limit=80)
            self.items = ai + fp + nat
            self.status = f"My Apps: {len(ai)} AppImages · {len(fp)} Flatpaks · {len(nat)} native shown"
        elif tab == 5:
            rows = [
                ("AppImage", "AppImageHub + AM / Portable Apps", "Zero-API-Limit Web CDN Updater"),
                (self.distro["community_label"], "Community Repository", "Enabled" if self.include_community else "Disabled (press 'c' in Search)"),
            ]
            for r in list_flatpak_remotes():
                rows.append(("Flatpak", f"{r['title']} ({r['scope']})", r["url"]))
            for r in list_native_repos()[:25]:
                rows.append((self.distro["native_label"], r.get("name") or r.get("alias", ""), r.get("url", "")))
            self.sources_rows = rows
            self.status = f"Showing {len(rows)} configured software sources."
        elif tab == 6:
            self._set_status("Scanning installed apps for CVE advisories & distro/base-distro security notices…")
            audit = scan_installed_security_advisories(pending_updates=self.updates)
            lines: list[tuple[str, int]] = [
                (f"SYSTEM SECURITY ADVISORIES — {audit.distro_name} (Base: {audit.base_distro})", C_PURPLE_TXT),
                (
                    f"Scanned {audit.scanned_packages} installed packages · "
                    f"CRITICAL: {audit.counts['CRITICAL']}  HIGH: {audit.counts['HIGH']}  "
                    f"MEDIUM: {audit.counts['MEDIUM']}  LOW: {audit.counts['LOW']}  ·  "
                    f"Distro Advisories: {len(audit.distro_advisories)}",
                    C_RED if (audit.counts["CRITICAL"] or audit.counts["HIGH"]) else C_GREEN,
                ),
                ("", 0),
                ("INSTALLED APPLICATIONS REQUIRING SECURITY UPDATES (CVE SCORED):", C_PURPLE_TXT),
            ]
            if not audit.installed_advisories:
                lines.append(("  ✓ No unpatched CVE advisories matched your installed applications.", C_GREEN))
            else:
                for adv in audit.installed_advisories:
                    col = C_RED if adv.severity in ("CRITICAL", "HIGH") else (C_YELLOW if adv.severity == "MEDIUM" else C_CYAN)
                    fix = adv.available_update or adv.fixed_version or "check upstream"
                    cves_s = ", ".join(adv.cve_ids[:2])
                    lines.append((f"  [{adv.severity} {adv.max_cvss:.1f}] {adv.display_name} ({adv.source_type}) {adv.installed_version} -> {fix}", col))
                    lines.append((f"      {cves_s}: {adv.summary}", 0))
                    if adv.url:
                        lines.append((f"      {adv.url}", C_MUTED))
            lines.append(("", 0))
            lines.append((f"DISTRO & BASE-DISTRO SECURITY ADVISORIES ({audit.distro_name} / {audit.base_distro}):", C_PURPLE_TXT))
            if not audit.distro_advisories:
                lines.append(("  ✓ No active distro/base-distro advisories matched your installed packages.", C_GREEN))
            else:
                for dadv in audit.distro_advisories[:20]:
                    col = C_RED if dadv.severity in ("CRITICAL", "HIGH") else (C_YELLOW if dadv.severity == "MEDIUM" else C_CYAN)
                    dt_s = f" [{dadv.date}]" if dadv.date else ""
                    lines.append((f"  [{dadv.severity}] {dadv.source or dadv.id}{dt_s}: {dadv.title}", col))
                    if dadv.matched_installed_pkgs:
                        lines.append((f"      Affects installed: {', '.join(dadv.matched_installed_pkgs[:6])}", C_YELLOW))
                    if dadv.url:
                        lines.append((f"      {dadv.url}", C_MUTED))
            self.security_lines = lines
            self.status = (
                f"Security: {len(audit.installed_advisories)} app advisory(ies), {len(audit.distro_advisories)} distro advisory(ies) — Press 'u' Update, 'r' Rescan"
            )
        elif tab == 7:
            self.status = "Use Up/Down or PgUp/PgDn to scroll Help & Multi-Distro Guide."

    def _prompt_input(self, prompt: str) -> str:
        h, w = self.stdscr.getmaxyx()
        curses.echo()
        curses.curs_set(1)
        _safe_addstr(self.stdscr, h - 2, 0, " " * (w - 1), curses.color_pair(C_PURPLE_HDR))
        _safe_addstr(self.stdscr, h - 2, 1, prompt, curses.color_pair(C_PURPLE_HDR) | curses.A_BOLD)
        self.stdscr.refresh()
        try:
            raw = self.stdscr.getstr(h - 2, min(w - 2, len(prompt) + 2), 120)
            val = raw.decode("utf-8", errors="ignore").strip()
        except Exception:
            val = ""
        curses.noecho()
        curses.curs_set(0)
        return val

    def _do_search(self, query: str) -> None:
        self.search_query = query
        self.tab = 2
        self.sel = 0
        self.scroll = 0
        sources = {self.distro["native_type"], "flatpak", "appimage"}
        if self.include_community:
            sources.add(self.distro["community_type"])
        self._set_status(f"Searching {', '.join(sorted(sources))} for '{query}'…")
        self.items = unified_search(query, sources, self.cfg)
        self.status = f"Search '{query}': {len(self.items)} result(s) — Enter=Details, i=Install, c=Toggle {self.distro['community_label']}"

    def _run_in_console(self, title: str, fn) -> None:
        """Temporarily exit curses mode so pkexec/pacman/zypper/apt/dnf output & prompts work natively."""
        curses.def_prog_mode()
        curses.endwin()
        print(f"\n\033[1;35m=== {title} ===\033[0m")
        try:
            fn()
        except KeyboardInterrupt:
            print("\n[!] Cancelled by user.")
        except Exception as exc:
            print(f"\n[!] Error: {exc}")
        print("\n\033[35mPress Enter to return to Chameleon-TUI...\033[0m", end="", flush=True)
        try:
            input()
        except EOFError:
            pass
        curses.reset_prog_mode()
        self.stdscr.refresh()

    def _install_with_yast_resolver(self, item: AppItem) -> None:
        self._set_status(f"Running YaST-style dependency preflight for {item.name}…")
        res = preflight_check_install(item)
        if res.ok:
            self._run_in_console(
                f"Installing {item.name} [{item.badge_meta['label']}]",
                lambda: print(execute_app_action("install", item, self.cfg, log_cb=print)[1]),
            )
            return

        # Interactive TUI Dependency & Conflict Resolver!
        def _resolve_interactive():
            print(f"\033[1;33m[!] {res.summary}\033[0m")
            if res.missing_deps:
                print(f"  Missing dependencies: {', '.join(res.missing_deps)}")
            if res.conflicts:
                print(f"  Conflicts: {' | '.join(res.conflicts)}")
            print("\n\033[1;35mChoose a resolution strategy:\033[0m")
            for idx, opt in enumerate(res.options, 1):
                tag = "RECOMMENDED" if opt.recommended else opt.risk.upper()
                print(f"  [{idx}] {opt.title}  ({tag})")
                print(f"      {opt.description}")
            choice = input(f"\nSelect option [1-{len(res.options)}] (default 1): ").strip() or "1"
            if choice.isdigit() and 1 <= int(choice) <= len(res.options):
                opt = res.options[int(choice) - 1]
                ok, msg, reb = execute_dependency_resolution(opt, item, self.cfg, log_cb=print)
                print(f"\n[{'+' if ok else '!'}] {msg}")
                if reb:
                    print("[*] Reboot recommended to activate snapshot/kernel changes.")
            else:
                print("Cancelled (system unchanged).")

        self._run_in_console(f"Dependency Resolver — {item.name}", _resolve_interactive)

    def _open_detail(self, item: AppItem) -> None:
        cur = item
        while True:
            self._set_status(f"Loading details, dependencies & CVE security report for {cur.name}…")
            cur = enrich_item_detail(cur)
            sec = cur.extra.get("security_report")

            lines: list[tuple[str, int]] = [
                (f"{cur.name}  [{cur.badge_meta['label']}]  v{cur.version or 'Latest'}", C_PURPLE_TXT),
                (f"Developer / Origin: {cur.developer or cur.repo_or_remote or cur.source_label}", C_CYAN),
                (f"Status: {'INSTALLED' if cur.installed else 'Available'}   |   Rating: ★ {cur.rating:.1f}   |   {cur.downloads_label}", C_GREEN if cur.installed else C_YELLOW),
            ]
            if cur.last_updated or cur.repo_maintainer or cur.upstream_author:
                lu_part = f"Last Updated: {cur.last_updated or 'Unknown'}"
                pub_part = f"Repo Publisher: {cur.repo_maintainer or 'Unknown'}"
                up_part = f"Upstream: {cur.upstream_author or 'Unknown'}"
                lines.append((f"{lu_part}   |   {pub_part}   |   {up_part}", C_YELLOW if cur.owner_mismatch else C_MUTED))
            lines.append(("", 0))
            if cur.alternates:
                alt_str = "  |  ".join(f"{a.badge_meta['label']} ({a.repo_or_remote})" for a in cur.alternates[:3])
                lines.append((f"Alternate Formats (press 'f' to switch): {alt_str}", C_PURPLE_TXT))
                lines.append(("", 0))

            if sec is not None:
                scol = C_RED if sec.severity in ("CRITICAL", "HIGH") else (C_YELLOW if sec.severity == "MEDIUM" else C_GREEN)
                lines.append((f"SECURITY & PROVENANCE: {sec.urgency_title}", scol))
                lines.append((f"  {sec.urgency_guidance}", 0))
                if sec.ownership_note:
                    ocol = C_RED if sec.ownership_status == "orphaned" else (C_YELLOW if sec.ownership_status == "different_owner" else C_GREEN)
                    lines.append((f"  Ownership: {sec.ownership_note}", ocol))
                for rf in (sec.repo_findings or [])[:5]:
                    rcol = C_RED if rf.level in ("CRITICAL", "HIGH") else (C_YELLOW if rf.level == "MEDIUM" else C_CYAN)
                    lines.append((f"  [{rf.level}] {rf.title}: {rf.detail}", rcol))
                for c in (sec.cves or [])[:4]:
                    lines.append((f"  • {c.id} (CVSS {c.cvss:.1f} {c.severity}): {c.summary}", scol))
                    lines.append((f"    Advisory: {c.url}", C_MUTED))
                for ki in (sec.known_issues or [])[:3]:
                    lines.append((f"  ⚠ Repo Advisory ({ki.get('source')}): {ki.get('title')} ({ki.get('url')})", C_YELLOW))
                if sec.repo_news:
                    lines.append((f"  Current {sec.repo_news[0].get('source', 'Repo News')}:", C_PURPLE_TXT))
                    for ni in sec.repo_news[:3]:
                        nd = f"[{ni['date']}] " if ni.get("date") else ""
                        lines.append((f"    • {nd}{ni.get('title')} ({ni.get('url')})", C_MUTED))
                lines.append(("", 0))

            lines.append(("ABOUT:", C_PURPLE_TXT))
            lines.append((cur.description or cur.summary, 0))
            if cur.license_name:
                lines.append((f"License: {cur.license_name}", C_MUTED))
            lines.append(("", 0))
            lines.append(("DEPENDENCIES & RUNTIME:", C_PURPLE_TXT))
            if cur.runtime_info:
                lines.append((f"  Runtime: {cur.runtime_info}", C_GREEN))
            if cur.dependencies:
                lines.append((f"  Required: {', '.join(cur.dependencies[:20])}", 0))
            if cur.optional_dependencies:
                lines.append((f"  Optional: {', '.join(cur.optional_dependencies[:8])}", C_MUTED))

            # Render scrollable detail view
            d_scroll = 0
            while True:
                self.stdscr.erase()
                h, w = self.stdscr.getmaxyx()
                _safe_addstr(self.stdscr, 0, 0, " " * (w - 1), curses.color_pair(C_PURPLE_HDR))
                _safe_addstr(self.stdscr, 0, 1, f" Chameleon-TUI · App Detail: {cur.name} ", curses.color_pair(C_PURPLE_HDR) | curses.A_BOLD)

                wrapped: list[tuple[str, int]] = []
                for txt, col in lines:
                    if not txt:
                        wrapped.append(("", 0))
                    else:
                        for wl in textwrap.wrap(txt, max(30, w - 4)) or [""]:
                            wrapped.append((wl, col))

                body_h = max(3, h - 3)
                for row_i in range(body_h):
                    idx = d_scroll + row_i
                    if idx >= len(wrapped):
                        break
                    txt, col = wrapped[idx]
                    attr = (curses.color_pair(col) | (curses.A_BOLD if col in (C_PURPLE_TXT, C_RED) else 0)) if col else 0
                    _safe_addstr(self.stdscr, 2 + row_i, 2, txt, attr)

                footer = " [i] Install (with Dep Check)  [r] Remove  [f] Switch Format  [d] Check Deps  [Esc/b] Back "
                _safe_addstr(self.stdscr, h - 1, 0, " " * (w - 1), curses.color_pair(C_PURPLE_HDR))
                _safe_addstr(self.stdscr, h - 1, 0, footer, curses.color_pair(C_PURPLE_HDR))
                self.stdscr.refresh()

                ch = self.stdscr.getch()
                if ch in (27, ord("b"), ord("q"), curses.KEY_LEFT):
                    return
                if ch in (curses.KEY_DOWN, ord("j")):
                    d_scroll = min(max(0, len(wrapped) - body_h), d_scroll + 1)
                elif ch in (curses.KEY_UP, ord("k")):
                    d_scroll = max(0, d_scroll - 1)
                elif ch == ord("f") and cur.alternates:
                    cur = cur.alternates[0]
                    break
                elif ch == ord("i") and not cur.installed:
                    self._install_with_yast_resolver(cur)
                    return
                elif ch == ord("r") and cur.installed:
                    self._run_in_console(
                        f"Removing {cur.name}",
                        lambda: print(execute_app_action("remove", cur, self.cfg, log_cb=print)[1]),
                    )
                    return
                elif ch == ord("d"):
                    res = preflight_check_install(cur)
                    self._run_in_console(
                        f"Dependency Preflight — {cur.name}",
                        lambda: print(f"[{'+' if res.ok else '!'}] {res.summary}\n{res.raw_output[:1200]}"),
                    )

    def _draw(self) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()

        # Top Purple Header Bar
        _safe_addstr(self.stdscr, 0, 0, " " * (w - 1), curses.color_pair(C_PURPLE_HDR))
        hdr = f" ✦ Chameleon-TUI v{__version__}  |  {get_edition_summary()}"
        _safe_addstr(self.stdscr, 0, 0, hdr, curses.color_pair(C_PURPLE_HDR) | curses.A_BOLD)

        # Navigation Tabs
        tabs = [(1, "1:Discover"), (2, "2:Search"), (3, "3:Updates"), (4, "4:My Apps"), (5, "5:Sources"), (6, "6:Security"), (7, "7:Help")]
        tx = 1
        for tid, tlabel in tabs:
            attr = (curses.color_pair(C_SEL) | curses.A_BOLD) if self.tab == tid else curses.color_pair(C_PURPLE_TXT)
            _safe_addstr(self.stdscr, 1, tx, f" {tlabel} ", attr)
            tx += len(tlabel) + 3
        _safe_addstr(self.stdscr, 2, 0, "─" * max(1, w - 1), curses.color_pair(C_PURPLE_TXT))

        body_top = 3
        body_h = max(3, h - 5)

        if self.tab in (1, 2, 4):
            if not self.items:
                msg = "Press '/' to search across Native, Flatpak, AppImage & Community repos." if self.tab == 2 else "No items loaded."
                _safe_addstr(self.stdscr, body_top + 1, 2, msg, curses.color_pair(C_MUTED))
            else:
                if self.sel < self.scroll:
                    self.scroll = self.sel
                elif self.sel >= self.scroll + body_h:
                    self.scroll = self.sel - body_h + 1
                for i in range(body_h):
                    idx = self.scroll + i
                    if idx >= len(self.items):
                        break
                    it = self.items[idx]
                    is_sel = idx == self.sel
                    badge = f"[{it.badge_meta['label']}]"
                    alt_s = f"+{len(it.alternates)}" if it.alternates else "  "
                    inst_s = "✓" if it.installed else " "
                    rat = f"★{it.rating:.1f}" if it.rating > 0 else "    "
                    line = f" {inst_s} {it.name[:24]:24s} {badge:15s} {alt_s} {rat}  {it.summary}"
                    if is_sel:
                        _safe_addstr(self.stdscr, body_top + i, 0, " " * (w - 1), curses.color_pair(C_SEL))
                        _safe_addstr(self.stdscr, body_top + i, 0, line, curses.color_pair(C_SEL) | curses.A_BOLD)
                    else:
                        col = C_GREEN if it.installed else (C_PURPLE_TXT if it.source_type == "appimage" else (C_CYAN if it.source_type in ("flatpak", self.distro["native_type"]) else C_YELLOW))
                        _safe_addstr(self.stdscr, body_top + i, 0, line, curses.color_pair(col))

        elif self.tab == 3:
            if not self.updates:
                _safe_addstr(self.stdscr, body_top + 1, 2, "✓ Everything is up to date! Press 'r' to re-check or 'a' to Auto-Discover AppImages.", curses.color_pair(C_GREEN))
            else:
                for i in range(body_h):
                    idx = self.scroll + i
                    if idx >= len(self.updates):
                        break
                    u = self.updates[idx]
                    sev = str(u.extra.get("severity") or "")
                    cvss = float(u.extra.get("cvss") or 0.0)
                    cve_tag = f"[{sev} {cvss:.1f}]" if cvss > 0 else "[Routine]"
                    line = f" {u.name[:24]:24s} [{u.source_type:8s}] {u.current_version[:14]:14s} -> {u.new_version[:14]:14s} {cve_tag}"
                    is_sel = idx == self.sel
                    attr = (curses.color_pair(C_SEL) | curses.A_BOLD) if is_sel else (curses.color_pair(C_RED) if sev in ("CRITICAL", "HIGH") else curses.color_pair(C_CYAN))
                    _safe_addstr(self.stdscr, body_top + i, 0, line, attr)

        elif self.tab == 5:
            for i in range(body_h):
                idx = self.scroll + i
                if idx >= len(self.sources_rows):
                    break
                fmt, nm, url = self.sources_rows[idx]
                _safe_addstr(self.stdscr, body_top + i, 2, f"[{fmt:14s}] {nm[:32]:32s}  {url}", curses.color_pair(C_PURPLE_TXT if i % 2 == 0 else 0))

        elif self.tab in (6, 7):
            src_lines = self.security_lines if self.tab == 6 else self.help_lines
            wrapped: list[tuple[str, int]] = []
            for txt, col in src_lines:
                if not txt:
                    wrapped.append(("", 0))
                else:
                    for wl in textwrap.wrap(txt, max(30, w - 4)) or [""]:
                        wrapped.append((wl, col))
            for i in range(body_h):
                idx = self.scroll + i
                if idx >= len(wrapped):
                    break
                txt, col = wrapped[idx]
                attr = (curses.color_pair(col) | curses.A_BOLD) if col else 0
                _safe_addstr(self.stdscr, body_top + i, 2, txt, attr)

        # Status + Keybar
        _safe_addstr(self.stdscr, h - 2, 0, " " * (w - 1), curses.color_pair(C_PURPLE_HDR))
        _safe_addstr(self.stdscr, h - 2, 1, self.status, curses.color_pair(C_PURPLE_HDR))
        keys = " [1-7] Tabs  [/] Search  [Enter] Details  [i] Install  [u] Update  [U] Self-Update  [L] Label FPAK/AIMG/NIX  [q] Quit "
        _safe_addstr(self.stdscr, h - 1, 0, keys, curses.color_pair(C_PURPLE_TXT))
        self.stdscr.refresh()

    def run(self) -> int:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        _init_colors()
        self._load_tab(1)
        while True:
            self._draw()
            ch = self.stdscr.getch()
            if ch in (ord("q"), ord("Q")):
                return 0
            if ch in (ord("1"), ord("2"), ord("3"), ord("4"), ord("5"), ord("6"), ord("7")):
                self._load_tab(int(chr(ch)))
            elif ch in (ord("/"), ord("s")):
                q = self._prompt_input("Search apps / repo / URL: ")
                if q:
                    self._do_search(q)
            elif ch == ord("c"):
                self.include_community = not self.include_community
                self.cfg[f"{self.distro['community_type']}_search_enabled"] = self.include_community
                save_config(self.cfg)
                self.status = f"{self.distro['community_label']} search {'ENABLED' if self.include_community else 'DISABLED'}."
                if self.search_query and self.tab == 2:
                    self._do_search(self.search_query)
            elif ch in (curses.KEY_DOWN, ord("j")):
                if self.tab in (1, 2, 4) and self.items:
                    self.sel = min(len(self.items) - 1, self.sel + 1)
                elif self.tab == 3 and self.updates:
                    self.sel = min(len(self.updates) - 1, self.sel + 1)
                else:
                    self.scroll += 1
            elif ch in (curses.KEY_UP, ord("k")):
                if self.tab in (1, 2, 4, 3):
                    self.sel = max(0, self.sel - 1)
                else:
                    self.scroll = max(0, self.scroll - 1)
            elif ch in (10, 13, curses.KEY_ENTER):
                if self.tab in (1, 2, 4) and 0 <= self.sel < len(self.items):
                    self._open_detail(self.items[self.sel])
                elif self.tab == 3 and 0 <= self.sel < len(self.updates):
                    upd = self.updates[self.sel]
                    if getattr(upd, "source_type", "") == "chameleon_self":
                        self._run_in_console(
                            "Chameleon Installer & TUI Self-Update (GitHub Releases)",
                            lambda: print(perform_chameleon_self_update(log_cb=print)[1]),
                        )
            elif ch == ord("U"):
                def _tui_self_update():
                    info = check_chameleon_self_update(force=True, log_cb=print)
                    if info.error:
                        print(f"[!] {info.error}")
                        return
                    print(f"Installed : v{info.current_version}")
                    print(f"Latest    : v{info.latest_version} ({info.asset_name or info.asset_kind_label})")
                    if not info.update_available:
                        ans = input("Already up to date. Reinstall latest release anyway? [y/N]: ").strip().lower()
                        if ans not in ("y", "yes"):
                            return
                        print(perform_chameleon_self_update(info=info, force_reinstall=True, log_cb=print)[1])
                    else:
                        ans = input(f"Download, verify SHA-256, and update Chameleon to v{info.latest_version}? [Y/n]: ").strip().lower()
                        if ans in ("n", "no"):
                            print("Cancelled.")
                            return
                        print(perform_chameleon_self_update(info=info, log_cb=print)[1])

                self._run_in_console("Chameleon Installer & TUI Self-Update", _tui_self_update)
            elif ch == ord("i") and self.tab in (1, 2, 4) and 0 <= self.sel < len(self.items):
                self._install_with_yast_resolver(self.items[self.sel])
            elif ch in (ord("L"), ord("l")):
                def _tui_label_shortcuts():
                    prune_orphaned_flatpak_overrides()
                    dupes = scan_duplicate_shortcuts(cfg=self.cfg)
                    dupe_paths = {d.path for g in dupes for d in g.duplicates}
                    broken = scan_broken_shortcuts(exclude_paths=dupe_paths)
                    if dupes or broken:
                        tot = sum(len(g.duplicates) for g in dupes)
                        print(f"[*] Found {tot} duplicate shortcut(s) across {len(dupes)} app(s) + {len(broken)} broken shortcut(s):")
                        for g in dupes:
                            print(f"  [{g.kind.upper():8s}] {g.base_name}: KEEP {g.keep.path.name} -> {g.labeled_keep_name} (remove {len(g.duplicates)} older)")
                        for b in broken:
                            print(f"  [BROKEN  ] {b.name}: REMOVE {b.path.name} ({b.reason})")
                        d_ans = input(f"\nMove {tot + len(broken)} duplicate/broken shortcut(s) to Trash and label kept ones by type? [Y/n]: ").strip().lower()
                        if d_ans not in ("n", "no"):
                            dres = cleanup_duplicate_shortcuts(dupes, broken_shortcuts=broken, label_kept=True, cfg=self.cfg, log_cb=print)
                            print(f"[+] Removed {dres['removed']} duplicate + {dres['broken_removed']} broken shortcut(s), labeled {dres['labeled']} kept shortcut(s).")
                    cands = scan_shortcuts_for_labeling(cfg=self.cfg)
                    if not cands:
                        print("[+] All detected Flatpak, AppImage, PWA, Nix & Snap shortcuts are already labeled.")
                        ans = input("Restore all previously labeled shortcuts back to original names? [y/N]: ").strip().lower()
                        if ans in ("y", "yes"):
                            res = restore_shortcut_labels(log_cb=print)
                            print(f"[+] Restored {res['restored']} shortcut(s).")
                        return
                    print(f"[*] Found {len(cands)} unlabeled shortcut(s):")
                    for c in cands:
                        print(f"  [{c.kind.upper():8s}] {c.current_name}  ->  {c.new_name}  ({c.location}: {c.target_path.name})")
                    ans = input(f"\nRelabel all {len(cands)} shortcut(s) by type (FPAK / AIMG / PWA / NIX / SNAP)? [y/N/r=restore]: ").strip().lower()
                    if ans in ("y", "yes"):
                        res = apply_shortcut_labels(cands, cfg=self.cfg, log_cb=print)
                        print(f"[+] Labeled {res['updated']} shortcut(s) ({res['errors']} error(s)).")
                    elif ans == "r":
                        res = restore_shortcut_labels(log_cb=print)
                        print(f"[+] Restored {res['restored']} shortcut(s).")
                    else:
                        print("Cancelled — no shortcuts were modified.")

                self._run_in_console("Deduplicate & Label Shortcuts (FPAK / AIMG / PWA / NIX / SNAP)", _tui_label_shortcuts)
            elif ch == ord("a"):
                self._run_in_console(
                    "Auto-Discovering System AppImages & Upstream Repos",
                    lambda: print(discover_system_appimages(force_retry_local=True, log_cb=print)),
                )
            elif ch == ord("x"):
                def _tui_cleanup():
                    groups = find_duplicate_appimages()
                    if not groups:
                        print("[+] No duplicate or older AppImages found — already clean!")
                        return
                    tot_f = sum(len(g["duplicates"]) for g in groups)
                    tot_b = sum(g["reclaimable_bytes"] for g in groups)
                    print(f"[*] Found {tot_f} duplicate/older AppImage(s) across {len(groups)} app(s) ({format_bytes(tot_b)} reclaimable):")
                    all_dups = []
                    for g in groups:
                        print(f"\n  KEEP:   {g['keep']['name']} ({format_bytes(g['keep']['size'])})")
                        for d in g["duplicates"]:
                            print(f"  REMOVE: {d['name']} ({format_bytes(d['size'])}) — {d['reason']}")
                            all_dups.append(d["path"])
                    ans = input(f"\nMove all {len(all_dups)} duplicate(s) safely to Trash? [y/N]: ").strip().lower()
                    if ans == "y":
                        res = cleanup_duplicate_appimages(all_dups, log_cb=print)
                        print(f"\n[+] Moved {res['removed']} file(s) to Trash ({format_bytes(res['bytes_freed'])} reclaimed)!")
                    else:
                        print("Cancelled (no files touched).")

                self._run_in_console("Optional AppImage Duplicate Cleanup", _tui_cleanup)
            elif ch == ord("u"):
                def _tui_update_all():
                    ans = input("Also update AppImages at the same time? [Y/n]: ").strip().lower()
                    inc_ai = ans not in ("n", "no")
                    cleanup_ai = False
                    if inc_ai:
                        c_ans = input("Move superseded older AppImage versions to Trash after updating? [y/N]: ").strip().lower()
                        cleanup_ai = c_ans in ("y", "yes")
                    mode = "all" if inc_ai else "all_no_appimages"
                    print(
                        apply_selected_updates(
                            mode,
                            log_cb=print,
                            include_appimages=inc_ai,
                            cleanup_old_appimages=cleanup_ai,
                        )[1]
                    )

                self._run_in_console(
                    "Unified System Update (System + Flatpaks + Optional AppImages)",
                    _tui_update_all,
                )
            elif ch == ord("r") and self.tab in (3, 6):
                self._load_tab(self.tab)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(f"Chameleon-TUI v{__version__} — ImagineOS Unified Terminal App Store & Updater")
        print(
            "Usage: chameleon-tui [--set-default-pkgmgr [--restore]] [--setup-nix [--native|--determinate|--daemon|--single]] "
            "[--setup-snap [--desktop|--custom-url <url>|--sideload]] [--hide-snaps|--show-snaps] [--repo-catalog] "
            "[--label-shortcuts [--apply|--restore]] [--check-self-update] [--self-update [--force]] "
            "[--security-audit] [--check-deps <pkg>] [--cve <pkg> [version]] [--cleanup-appimages [--apply]] [--help]"
        )
        return 0
    if "--set-default-pkgmgr" in args:
        from .default_manager import set_chameleon_as_default_package_manager, set_replace_native_updater
        en = "--restore" not in args
        ok, msg = set_chameleon_as_default_package_manager(enable=en)
        print(f"[{'+' if ok else '!'}] {msg}")
        if "--replace-updater" in args:
            _, umsg = set_replace_native_updater(enable=en)
            print(f"[+] {umsg}")
        return 0 if ok else 1
    if "--hide-snaps" in args or "--show-snaps" in args:
        from .models import load_config, save_config
        cfg_s = load_config()
        cfg_s["hide_snaps"] = "--hide-snaps" in args
        save_config(cfg_s)
        print("[+] Snap / snapd completely hidden." if cfg_s["hide_snaps"] else "[+] Snap / snapd visibility enabled.")
        return 0
    if "--setup-snap" in args:
        custom_u = ""
        if "--custom-url" in args:
            ci = args.index("--custom-url")
            if ci + 1 < len(args):
                custom_u = args[ci + 1]
        method = (
            "custom_store" if custom_u
            else ("sideload_squashfs" if "--sideload" in args else ("snapd_desktop_glib" if "--desktop" in args else "snapd_native"))
        )
        ref = f"{method}|{custom_u}" if custom_u else method
        ok, msg, _ = apply_selected_updates("snap_setup", target_ref=ref, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--repo-catalog" in args:
        from .repo_catalog import get_curated_repo_catalog
        cat = get_curated_repo_catalog(allow_remote=True)
        print("=== Curated 3rd-Party Nix Sources & Flakes ===")
        for e in cat["nix_sources"]:
            print(f"  [{e.id:18s}] {e.name} — {e.url}")
        print(f"\n=== Popular {get_distro_info()['pretty_name']} Repos ===")
        for e in cat["native_repos"]:
            print(f"  [{e.id:18s}] {e.name} — {e.summary}")
        print("\n=== Flatpak Remotes ===")
        for e in cat["flatpak_remotes"]:
            print(f"  [{e.id:18s}] {e.name} — {e.url}")
        return 0
    if "--setup-nix" in args:
        method = (
            "native_pkg" if "--native" in args
            else ("official_single" if "--single" in args else ("official_daemon" if ("--official" in args or "--daemon" in args) else "determinate"))
        )
        ok, msg, _ = apply_selected_updates("nix_setup", target_ref=method, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--dedupe-shortcuts" in args:
        groups = scan_duplicate_shortcuts()
        dupe_paths = {d.path for g in groups for d in g.duplicates}
        broken = [] if "--no-broken" in args else scan_broken_shortcuts(exclude_paths=dupe_paths)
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
        if "--apply" in args:
            res = cleanup_duplicate_shortcuts(
                groups,
                broken_shortcuts=broken,
                label_kept=("--no-label" not in args),
                also_label_all_unlabeled=("--label-all" in args),
                permanent_delete=("--permanent" in args),
                log_cb=print,
            )
            print(f"[+] Removed {res['removed']} duplicate + {res['broken_removed']} broken shortcut(s), labeled {res['labeled']} shortcut(s) ({res['errors']} error(s)).")
        else:
            print("\nDry-run preview only. Re-run with '--dedupe-shortcuts --apply --label-all' to remove duplicates & broken shortcuts (moves to Trash by default).")
        return 0
    if "--label-shortcuts" in args:
        if "--restore" in args:
            res = restore_shortcut_labels(log_cb=print)
            print(f"[+] Restored {res['restored']} shortcut(s) back to original names.")
            return 0
        prune_orphaned_flatpak_overrides()
        cands = scan_shortcuts_for_labeling()
        if not cands:
            print("[+] All detected Flatpak & AppImage shortcuts are already labeled (FPAK / AIMG).")
            return 0
        print(f"[*] Found {len(cands)} unlabeled Flatpak/AppImage shortcut(s):")
        for c in cands:
            print(f"  [{c.kind.upper():8s}] {c.current_name} -> {c.new_name}  ({c.location}: {c.target_path.name})")
        if "--apply" in args:
            res = apply_shortcut_labels(cands, log_cb=print)
            print(f"[+] Labeled {res['updated']} shortcut(s) ({res['errors']} error(s)).")
        else:
            print("\nDry-run preview only. Re-run with '--label-shortcuts --apply' to relabel with your permission (or '--restore' to undo).")
        return 0
    if "--backup" in args:
        import platform as _plat
        import time as _tm
        from .backup_migration import BackupOptions, export_migration_bundle

        idx = args.index("--backup")
        out_arg = args[idx + 1] if (idx + 1 < len(args) and not args[idx + 1].startswith("-")) else ""
        out_p = Path(out_arg).expanduser() if out_arg else (Path.home() / f"chameleon-backup-{(_plat.node() or 'linux').split('.')[0]}-{_tm.strftime('%Y%m%d')}.tar.gz")
        opts = BackupOptions(
            include_appimage_binaries=("--no-binaries" not in args),
            include_app_configs=("--include-configs" in args),
        )
        ok, msg, _ = export_migration_bundle(out_p, options=opts, log_cb=print)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--inspect-backup" in args:
        from .backup_migration import inspect_migration_bundle

        idx = args.index("--inspect-backup")
        bp = args[idx + 1] if idx + 1 < len(args) else ""
        if not bp:
            print("Usage: chameleon-tui --inspect-backup <bundle.tar.gz>")
            return 2
        ok, msg, info = inspect_migration_bundle(Path(bp).expanduser())
        if not ok:
            print(f"[!] {msg}")
            return 1
        m = info["manifest"]
        print(f"Source: {m.get('source_host')} ({m.get('source_distro')} / {m.get('source_arch')})")
        print(f"Apps  : {len(m.get('flatpaks', []))} Flatpaks, {len(m.get('appimages', []))} AppImages, {len(m.get('pwas', []))} PWAs, {len(m.get('nix_packages', []))} Nix, {len(m.get('snaps', []))} Snaps, {len(m.get('native_packages', []))} Native")
        for w in info.get("warnings", []):
            print(f"  ⚠ {w}")
        return 0
    if "--import" in args:
        from .backup_migration import ImportOptions, import_migration_bundle

        idx = args.index("--import")
        bp = args[idx + 1] if idx + 1 < len(args) else ""
        if not bp:
            print("Usage: chameleon-tui --import <bundle.tar.gz> [--dry-run] [--no-native]")
            return 2
        opts = ImportOptions(
            restore_native=("--no-native" not in args),
            restore_app_configs=("--include-configs" in args),
            dry_run=("--dry-run" in args),
        )
        rep = import_migration_bundle(Path(bp).expanduser(), options=opts, log_cb=print)
        print(f"[{'+' if rep.ok else '!'}] {rep.summary}")
        return 0 if rep.ok else 1
    if "--check-self-update" in args:
        info = check_chameleon_self_update(force=True)
        if info.error:
            print(f"[!] {info.error}", file=sys.stderr)
            return 1
        print(f"Installed Version : v{info.current_version}")
        print(f"Latest Release    : v{info.latest_version} ({info.latest_tag})")
        print(f"Distro Target     : {info.distro_family} -> {info.asset_name or info.asset_kind_label}")
        print(f"Release Page      : {info.release_url}")
        if info.update_available:
            print("[*] Update available! Run: chameleon-tui --self-update")
        else:
            print("[+] Chameleon Installer & TUI is up to date.")
        return 0
    if "--self-update" in args:
        ok, msg, _ = perform_chameleon_self_update(
            force_reinstall=("--force" in args),
            log_cb=print,
        )
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1
    if "--security-audit" in args:
        audit = scan_installed_security_advisories(log_cb=print)
        print(f"\n=== Security Advisories — {audit.distro_name} (Base: {audit.base_distro}) ===")
        print(
            f"Scanned {audit.scanned_packages} installed packages | "
            f"CRITICAL: {audit.counts['CRITICAL']} | HIGH: {audit.counts['HIGH']} | "
            f"MEDIUM: {audit.counts['MEDIUM']} | LOW: {audit.counts['LOW']}"
        )
        print("\n-- Installed Apps Requiring Security Updates --")
        if not audit.installed_advisories:
            print("  ✓ No unpatched CVE advisories matched installed applications.")
        for adv in audit.installed_advisories:
            fix = adv.available_update or adv.fixed_version or "check upstream"
            print(f"  [{adv.severity} {adv.max_cvss:.1f}] {adv.display_name} ({adv.source_type}) {adv.installed_version} -> {fix}")
            print(f"      {', '.join(adv.cve_ids[:3])}: {adv.summary} [{adv.url}]")
        print(f"\n-- Distro & Base-Distro Advisories ({audit.distro_name} / {audit.base_distro}) --")
        if not audit.distro_advisories:
            print("  ✓ No active distro/base-distro advisories matched installed packages.")
        for dadv in audit.distro_advisories[:20]:
            aff = f" | Affects: {', '.join(dadv.matched_installed_pkgs[:5])}" if dadv.matched_installed_pkgs else ""
            print(f"  [{dadv.severity}] {dadv.source or dadv.id}: {dadv.title}{aff} [{dadv.url}]")
        return 0
    if "--cleanup-appimages" in args:
        groups = find_duplicate_appimages()
        if not groups:
            print("[+] No duplicate or older AppImages found.")
            return 0
        tot_f = sum(len(g["duplicates"]) for g in groups)
        tot_b = sum(g["reclaimable_bytes"] for g in groups)
        print(f"[*] Found {tot_f} duplicate/older AppImage(s) across {len(groups)} app(s) ({format_bytes(tot_b)} reclaimable):")
        all_dups = []
        for g in groups:
            print(f"  KEEP:   {g['keep']['path']} ({format_bytes(g['keep']['size'])})")
            for d in g["duplicates"]:
                print(f"  REMOVE: {d['path']} ({format_bytes(d['size'])}) — {d['reason']}")
                all_dups.append(d["path"])
        if "--apply" in args:
            res = cleanup_duplicate_appimages(all_dups, log_cb=print)
            print(f"[+] Moved {res['removed']} duplicate AppImage(s) to Trash ({format_bytes(res['bytes_freed'])} reclaimed).")
        else:
            print("\nDry-run preview only. Re-run with '--cleanup-appimages --apply' (or press 'x' inside chameleon-tui) to move duplicates to Trash.")
        return 0
    if "--check-deps" in args:
        idx = args.index("--check-deps")
        pkg = args[idx + 1] if idx + 1 < len(args) else ""
        if not pkg:
            print("Usage: chameleon-tui --check-deps <package>")
            return 2
        d = get_distro_info()
        it = AppItem(id=f"{d['native_type']}:{pkg}", name=pkg, summary="", version="", source_type=d["native_type"], source_label=d["native_label"], install_ref=pkg)
        res = preflight_check_install(it)
        print(f"[{'OK' if res.ok else 'ISSUES'}] {res.summary}")
        for i, opt in enumerate(res.options, 1):
            print(f"  {i}. {opt.title} [{opt.risk}] — {opt.description}")
        return 0 if res.ok else 1
    if "--cve" in args:
        idx = args.index("--cve")
        pkg = args[idx + 1] if idx + 1 < len(args) else ""
        ver = args[idx + 2] if idx + 2 < len(args) else ""
        if not pkg:
            print("Usage: chameleon-tui --cve <package> [version]")
            return 2
        rep = fetch_security_report(pkg, ver)
        print(f"{pkg} {ver}: {rep.urgency_title}")
        print(f"  {rep.urgency_guidance}")
        if rep.last_updated or rep.ownership_note:
            print(f"  Last Updated: {rep.last_updated or 'Unknown'} | {rep.ownership_note}")
        for rf in rep.repo_findings:
            print(f"  [{rf.level}] {rf.title} — {rf.detail}")
        for c in rep.cves:
            print(f"  • {c.id} (CVSS {c.cvss:.1f} {c.severity}) — {c.summary} [{c.url}]")
        for ki in rep.known_issues:
            print(f"  ⚠ {ki['source']}: {ki['title']} [{ki['url']}]")
        if rep.repo_news:
            print(f"  Current {rep.repo_news[0].get('source', 'Repo News')}:")
            for ni in rep.repo_news[:3]:
                print(f"    - [{ni.get('date', '')}] {ni['title']} ({ni['url']})")
        return 0

    return curses.wrapper(lambda scr: ChameleonTUI(scr).run())


if __name__ == "__main__":
    raise SystemExit(main())
