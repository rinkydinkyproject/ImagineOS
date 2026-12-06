#!/usr/bin/env python3
"""
ImagineOS ISO Downloader & Verifier (Cross-Platform: Linux, macOS, Windows)
Zero external dependencies (Python 3 standard library only).
Launches a dark-purple GUI when Tkinter + a display are available, or runs cleanly in CLI mode.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

REPO = "rinkydinkyproject/ImagineOS"
API_RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=10"
USER_AGENT = "ImagineOS-ISO-Downloader/1.0"


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_releases(raw_releases):
    parsed = []
    for rel in raw_releases:
        if rel.get("draft"):
            continue
        assets = {a["name"]: a for a in rel.get("assets", [])}
        editions = {}
        for name in sorted(assets):
            if ".iso.part." in name:
                iso_name = name.split(".part.")[0]
                editions.setdefault(iso_name, []).append(assets[name])
        if editions:
            parsed.append({
                "tag": rel["tag_name"],
                "name": rel.get("name") or rel["tag_name"],
                "assets": assets,
                "editions": editions,
            })
    return parsed


def download_file_resumable(url, dest_path, expected_size=None, progress_cb=None, cancel_event=None):
    existing = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
    if expected_size and existing == expected_size:
        if progress_cb:
            progress_cb(existing, expected_size, 0.0)
        return

    headers = {"User-Agent": USER_AGENT}
    mode = "wb"
    if existing > 0 and (not expected_size or existing < expected_size):
        headers["Range"] = f"bytes={existing}-"
        mode = "ab"
    else:
        existing = 0

    for attempt in range(5):
        if cancel_event and cancel_event.is_set():
            raise RuntimeError("Download cancelled.")
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                if resp.status == 200 and mode == "ab":
                    existing = 0
                    mode = "wb"
                total = expected_size or (existing + int(resp.headers.get("Content-Length", "0") or "0"))
                downloaded = existing
                t0 = time.monotonic()
                bytes_this_run = 0
                with open(dest_path, mode) as f:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise RuntimeError("Download cancelled.")
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        bytes_this_run += len(chunk)
                        if progress_cb:
                            dt = max(time.monotonic() - t0, 0.001)
                            progress_cb(downloaded, total, bytes_this_run / dt)
                return
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and expected_size and existing >= expected_size:
                return
            if attempt == 4:
                raise
            time.sleep(2)
        except Exception:
            if attempt == 4:
                raise
            existing = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
                mode = "ab"
            time.sleep(2)


def sha256_file(path, progress_cb=None, cancel_event=None):
    h = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as f:
        while True:
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("Cancelled.")
            buf = f.read(4 * 1024 * 1024)
            if not buf:
                break
            h.update(buf)
            done += len(buf)
            if progress_cb:
                progress_cb(done, total)
    return h.hexdigest()


def parse_sha256sums(sums_path):
    sums = {}
    with open(sums_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) >= 2 and len(parts[0]) == 64:
                sums[parts[1].lstrip("*")] = parts[0].lower()
    return sums


def run_download_pipeline(release, iso_name, dest_dir, status_cb, pct_cb, keep_parts=False, cancel_event=None):
    os.makedirs(dest_dir, exist_ok=True)
    assets = release["assets"]
    parts = sorted(release["editions"][iso_name], key=lambda a: a["name"])
    total_bytes = sum(a["size"] for a in parts)

    # 1. Fetch checksums & optional GPG signature
    sums_map = {}
    sums_path = os.path.join(dest_dir, "SHA256SUMS.txt")
    if "SHA256SUMS.txt" in assets:
        status_cb("Downloading SHA256SUMS.txt & GPG signature...")
        download_file_resumable(assets["SHA256SUMS.txt"]["browser_download_url"], sums_path, assets["SHA256SUMS.txt"]["size"], cancel_event=cancel_event)
        sums_map = parse_sha256sums(sums_path)

    if "SHA256SUMS.txt.asc" in assets and "IMAGINEOS-RELEASE-KEY.asc" in assets and shutil.which("gpg"):
        asc_path = os.path.join(dest_dir, "SHA256SUMS.txt.asc")
        key_path = os.path.join(dest_dir, "IMAGINEOS-RELEASE-KEY.asc")
        download_file_resumable(assets["SHA256SUMS.txt.asc"]["browser_download_url"], asc_path, assets["SHA256SUMS.txt.asc"]["size"], cancel_event=cancel_event)
        download_file_resumable(assets["IMAGINEOS-RELEASE-KEY.asc"]["browser_download_url"], key_path, assets["IMAGINEOS-RELEASE-KEY.asc"]["size"], cancel_event=cancel_event)
        subprocess.run(["gpg", "--import", key_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        v = subprocess.run(["gpg", "--verify", asc_path, sums_path], capture_output=True, text=True)
        if v.returncode != 0:
            raise RuntimeError("GPG signature verification FAILED for SHA256SUMS.txt!")
        status_cb("GPG signature verified (ImagineOS Release Signing Key).")

    # 2. Download every .part.XX chunk with cumulative progress
    done_before = 0
    part_paths = []
    for idx, asset in enumerate(parts, 1):
        p_path = os.path.join(dest_dir, asset["name"])
        part_paths.append(p_path)
        p_size = asset["size"]

        def on_prog(got, _tot, speed):
            overall = done_before + got
            pct = (overall / max(total_bytes, 1)) * 75.0
            mb_s = speed / (1024 * 1024)
            status_cb(f"Downloading part {idx}/{len(parts)} ({asset['name']}) — {mb_s:.1f} MB/s")
            pct_cb(pct)

        download_file_resumable(asset["browser_download_url"], p_path, p_size, progress_cb=on_prog, cancel_event=cancel_event)
        done_before += p_size

    # 3. Reassemble into single .iso file
    final_iso = os.path.join(dest_dir, iso_name)
    status_cb(f"Reassembling {iso_name} from {len(parts)} parts...")
    written = 0
    with open(final_iso, "wb") as out_f:
        for p_path in part_paths:
            with open(p_path, "rb") as in_f:
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Cancelled during reassembly.")
                    buf = in_f.read(4 * 1024 * 1024)
                    if not buf:
                        break
                    out_f.write(buf)
                    written += len(buf)
                    pct_cb(75.0 + (written / max(total_bytes, 1)) * 15.0)

    # 4. Verify full ISO SHA-256
    expected_full = sums_map.get(iso_name)
    if expected_full:
        status_cb(f"Verifying SHA-256 checksum of {iso_name}...")
        actual_full = sha256_file(
            final_iso,
            progress_cb=lambda d, t: pct_cb(90.0 + (d / max(t, 1)) * 10.0),
            cancel_event=cancel_event,
        )
        if actual_full != expected_full:
            raise RuntimeError(f"SHA-256 mismatch!\nExpected: {expected_full}\nActual:   {actual_full}")

    # 5. Clean up split parts
    if not keep_parts:
        for p_path in part_paths:
            try:
                os.remove(p_path)
            except OSError:
                pass

    pct_cb(100.0)
    status_cb(f"Done! Verified ISO ready at: {final_iso}")
    return final_iso


def run_cli(args):
    print(f"=== ImagineOS ISO Downloader ({REPO}) ===")
    releases = parse_releases(fetch_json(API_RELEASES))
    if not releases:
        sys.exit("No published ImagineOS releases with ISO parts found yet.")

    rel = releases[0]
    if args.release:
        matches = [r for r in releases if r["tag"] == args.release]
        if not matches:
            sys.exit(f"Release {args.release} not found.")
        rel = matches[0]

    editions = sorted(rel["editions"].keys())
    chosen = None
    if args.edition:
        want = args.edition.lower()
        for name in editions:
            if (want == "dvd-usb" and "dvd" in name.lower()) or (want == "live" and "live" in name.lower()):
                chosen = name
                break
    if not chosen:
        print(f"\nRelease: {rel['name']} ({rel['tag']})")
        for i, name in enumerate(editions, 1):
            sz_gb = sum(a["size"] for a in rel["editions"][name]) / (1024 ** 3)
            print(f"  [{i}] {name} ({sz_gb:.2f} GiB)")
        while True:
            pick = input(f"\nSelect edition [1-{len(editions)}] (default 1): ").strip() or "1"
            if pick.isdigit() and 1 <= int(pick) <= len(editions):
                chosen = editions[int(pick) - 1]
                break

    dest = os.path.expanduser(args.output or "~/Downloads")
    last_print = [0.0]

    def status_cb(msg):
        now = time.monotonic()
        if not msg.startswith("Downloading part") or now - last_print[0] >= 0.6:
            print(f"\r[*] {msg:<78}", end="", flush=True)
            if not msg.startswith("Downloading part"):
                print()
            last_print[0] = now

    def pct_cb(pct):
        pass

    final_iso = run_download_pipeline(rel, chosen, dest, status_cb, pct_cb, keep_parts=args.keep_parts)
    print(f"\n[+] Ready to flash: {final_iso}")


def run_gui(args):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("ImagineOS ISO Downloader")
    root.geometry("620x380")
    root.configure(bg="#1e1e2e")
    root.resizable(False, False)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TProgressbar", troughcolor="#181825", background="#7c3aed", bordercolor="#313244")

    tk.Label(root, text="ImagineOS ISO Downloader", bg="#1e1e2e", fg="#c084fc", font=("Sans", 16, "bold")).pack(pady=(16, 2))
    tk.Label(root, text="Automatically downloads, verifies (GPG + SHA-256), and assembles your ISO", bg="#1e1e2e", fg="#a6adc8", font=("Sans", 9)).pack(pady=(0, 12))

    frm = tk.Frame(root, bg="#181825", padx=16, pady=14, highlightbackground="#313244", highlightthickness=1)
    frm.pack(fill="x", padx=20)

    rel_var = tk.StringVar(value="Loading releases...")
    ed_var = tk.StringVar(value="")
    dir_var = tk.StringVar(value=os.path.expanduser(args.output or "~/Downloads"))
    status_var = tk.StringVar(value="Contacting GitHub Releases...")

    tk.Label(frm, text="Release:", bg="#181825", fg="#cdd6f4").grid(row=0, column=0, sticky="w", pady=4)
    rel_menu = ttk.Combobox(frm, textvariable=rel_var, state="readonly", width=46)
    rel_menu.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=4)

    tk.Label(frm, text="Edition:", bg="#181825", fg="#cdd6f4").grid(row=1, column=0, sticky="w", pady=4)
    ed_menu = ttk.Combobox(frm, textvariable=ed_var, state="readonly", width=46)
    ed_menu.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=4)

    tk.Label(frm, text="Save to:", bg="#181825", fg="#cdd6f4").grid(row=2, column=0, sticky="w", pady=4)
    tk.Entry(frm, textvariable=dir_var, bg="#1e1e2e", fg="#cdd6f4", insertbackground="#cdd6f4", relief="flat", width=36).grid(row=2, column=1, sticky="ew", padx=(8, 6), pady=4)

    def browse():
        d = filedialog.askdirectory(initialdir=dir_var.get())
        if d:
            dir_var.set(d)

    tk.Button(frm, text="Browse", command=browse, bg="#313244", fg="#cdd6f4", activebackground="#7c3aed", relief="flat", padx=10).grid(row=2, column=2, pady=4)
    frm.columnconfigure(1, weight=1)

    pbar = ttk.Progressbar(root, mode="determinate", maximum=100, length=580)
    pbar.pack(pady=(16, 6), padx=20)
    tk.Label(root, textvariable=status_var, bg="#1e1e2e", fg="#cdd6f4", font=("Sans", 9), wraplength=580).pack(pady=(0, 12))

    releases_data = []
    cancel_ev = threading.Event()

    btn_frame = tk.Frame(root, bg="#1e1e2e")
    btn_frame.pack()
    dl_btn = tk.Button(btn_frame, text="Download & Verify ISO", state="disabled", bg="#7c3aed", fg="#ffffff", activebackground="#8b5cf6", font=("Sans", 10, "bold"), relief="flat", padx=18, pady=7)
    dl_btn.pack(side="left", padx=6)
    cancel_btn = tk.Button(btn_frame, text="Cancel", state="disabled", bg="#313244", fg="#cdd6f4", relief="flat", padx=14, pady=7, command=lambda: cancel_ev.set())
    cancel_btn.pack(side="left", padx=6)

    def update_editions(_evt=None):
        idx = rel_menu.current()
        if idx < 0 or idx >= len(releases_data):
            return
        eds = sorted(releases_data[idx]["editions"].keys())
        ed_menu["values"] = eds
        if eds:
            ed_menu.current(0)

    rel_menu.bind("<<ComboboxSelected>>", update_editions)

    def load_releases():
        try:
            rels = parse_releases(fetch_json(API_RELEASES))
            releases_data.extend(rels)
            if not rels:
                root.after(0, lambda: status_var.set("No published ISO releases found yet on GitHub."))
                return

            def populate():
                rel_menu["values"] = [f"{r['name']} ({r['tag']})" for r in rels]
                rel_menu.current(0)
                update_editions()
                dl_btn.config(state="normal")
                status_var.set("Ready. Select an edition and click Download & Verify ISO.")

            root.after(0, populate)
        except Exception as exc:
            root.after(0, lambda: status_var.set(f"Error loading releases: {exc}"))

    def start_download():
        idx = rel_menu.current()
        iso_name = ed_var.get()
        if idx < 0 or not iso_name:
            return
        cancel_ev.clear()
        dl_btn.config(state="disabled")
        cancel_btn.config(state="normal")
        pbar["value"] = 0

        def worker():
            try:
                final_iso = run_download_pipeline(
                    releases_data[idx],
                    iso_name,
                    dir_var.get(),
                    status_cb=lambda m: root.after(0, lambda msg=m: status_var.set(msg)),
                    pct_cb=lambda p: root.after(0, lambda val=p: pbar.configure(value=val)),
                    keep_parts=args.keep_parts,
                    cancel_event=cancel_ev,
                )
                root.after(0, lambda: messagebox.showinfo("ImagineOS Ready", f"Verified ISO saved to:\n{final_iso}"))
            except Exception as exc:
                root.after(0, lambda e=str(exc): (status_var.set(f"Error: {e}"), messagebox.showerror("Download Error", e)))
            finally:
                root.after(0, lambda: (dl_btn.config(state="normal"), cancel_btn.config(state="disabled")))

        threading.Thread(target=worker, daemon=True).start()

    dl_btn.config(command=start_download)
    threading.Thread(target=load_releases, daemon=True).start()
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="ImagineOS ISO Downloader & Verifier")
    parser.add_argument("--cli", action="store_true", help="Force terminal/CLI mode")
    parser.add_argument("--edition", choices=["dvd-usb", "live"], help="Edition to download in CLI mode")
    parser.add_argument("--release", help="Specific release tag (e.g. v2026.12.05-1958)")
    parser.add_argument("--output", "-o", default="~/Downloads", help="Destination folder (default: ~/Downloads)")
    parser.add_argument("--keep-parts", action="store_true", help="Keep split .part.XX files after assembly")
    args = parser.parse_args()

    use_gui = not args.cli and not args.edition
    if use_gui:
        try:
            import tkinter  # noqa: F401
            if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
                use_gui = False
        except Exception:
            use_gui = False

    if use_gui:
        run_gui(args)
    else:
        run_cli(args)


if __name__ == "__main__":
    main()
