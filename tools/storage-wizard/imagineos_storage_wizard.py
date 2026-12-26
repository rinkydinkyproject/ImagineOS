"""ImagineOS Storage Onboarding Wizard — Guided LVM, Software RAID (mdadm) & JBOD Setup.

Designed for:
  1. Pre-install storage setup in the ImagineOS Live Desktop before launching Calamares
     (creates UEFI ESP + LVM / mdadm RAID / JBOD target ready for Calamares Manual Partitioning).
  2. Post-install multi-disk data pool creation (LVM JBOD, mdadm RAID 0/1/5/10, or Btrfs pool).

Strict Safety Rails:
  - Never allows selecting the active OS root disk, /boot/efi disk, or Live ISO boot USB.
  - Shows every disk's exact device path, model, size, transport (NVMe/SATA/USB), and existing partitions.
  - Displays a prominent red DATA LOSS WARNING banner and requires explicitly typing 'ERASE'
    before any destructive wipefs / parted / mdadm / pvcreate command can execute.
  - Supports full --dry-run preview of every exact shell command before touching any disk.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

__version__ = "1.0.0-20261226"

LAYOUT_MODES = {
    "lvm_single": {
        "label": "LVM — Single or Multi-Disk Volume Group (Flexible Resizing / JBOD Span)",
        "min_disks": 1,
        "summary": "Combines 1 or more drives into an LVM Volume Group (vg_imagineos) with Logical Volumes (root + optional swap/home). Great for flexible resizing or spanning multiple drives (JBOD).",
        "redundancy": "None (if 1 drive in a multi-drive span fails, data across the VG is at risk — keep backups!).",
    },
    "raid1_lvm": {
        "label": "Software RAID 1 (Mirrored) + LVM — Drive-Failure Protection",
        "min_disks": 2,
        "summary": "Mirrors data identically across 2+ drives via Linux mdadm RAID 1, with an LVM Volume Group on top for flexible root/home/data volumes.",
        "redundancy": "Survives 1 drive failure (usable capacity = smallest single drive).",
    },
    "raid0_lvm": {
        "label": "Software RAID 0 (Striped Performance) + LVM — Maximum Speed",
        "min_disks": 2,
        "summary": "Stripes data across 2+ drives via mdadm RAID 0 for higher throughput, topped with an LVM Volume Group.",
        "redundancy": "NONE — if ANY single drive fails, ALL data on the array is lost immediately!",
    },
    "raid5_lvm": {
        "label": "Software RAID 5 (Parity) + LVM — Balanced Capacity & Safety (3+ Drives)",
        "min_disks": 3,
        "summary": "Distributes data + parity across 3 or more drives via mdadm RAID 5 with LVM on top.",
        "redundancy": "Survives 1 drive failure (usable capacity = (N-1) × smallest drive).",
    },
    "raid10_lvm": {
        "label": "Software RAID 10 (Mirrored Stripes) + LVM — Speed + Safety (4+ Drives)",
        "min_disks": 4,
        "summary": "Combines RAID 1 mirroring and RAID 0 striping across 4+ drives via mdadm with LVM on top.",
        "redundancy": "Survives 1 drive failure per mirrored pair (usable capacity = 50% of total).",
    },
    "btrfs_jbod": {
        "label": "Btrfs Multi-Disk Pool (JBOD Single / RAID1 Metadata)",
        "min_disks": 2,
        "summary": "Creates a native multi-disk Btrfs pool (single data JBOD span with RAID1 metadata for corruption resilience) — ideal for large game/media libraries or secondary storage.",
        "redundancy": "Metadata mirrored; data is JBOD (back up important files).",
    },
}


@dataclass
class DiskInfo:
    path: str  # e.g. /dev/nvme0n1 or /dev/sdb
    name: str
    size_bytes: int
    size_human: str
    model: str
    tran: str  # nvme | sata | usb | virtio | ...
    is_protected: bool = False
    protect_reason: str = ""
    partitions: list[str] = field(default_factory=list)


@dataclass
class StoragePlan:
    mode: str
    purpose: str  # "os_install" (creates 512M EFI + boot/LVM for Calamares) | "data_pool"
    disks: list[DiskInfo]
    vg_name: str = "vg_imagineos"
    fs_type: str = "btrfs"  # btrfs | ext4 | xfs
    swap_gb: int = 0
    mount_point: str = "/mnt/imagineos-pool"
    warnings: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    calamares_next_steps: list[str] = field(default_factory=list)
    valid: bool = True
    error: str = ""


def _human_bytes(n: int) -> str:
    val = float(max(0, n))
    for u in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or u == "TB":
            return f"{val:.1f} {u}"
        val /= 1024.0
    return f"{val:.1f} TB"


def _disk_part_path(disk_path: str, part_num: int) -> str:
    """Return proper partition path (/dev/sda1 vs /dev/nvme0n1p1 vs /dev/mmcblk0p1)."""
    if re.search(r"\d$", disk_path):
        return f"{disk_path}p{part_num}"
    return f"{disk_path}{part_num}"


def _find_protected_parent_disks() -> dict[str, str]:
    """Identify disks backing /, /boot, /boot/efi, /usr, /etc, or live ISO media so they can NEVER be wiped."""
    protected: dict[str, str] = {}
    check_mounts = ["/", "/boot", "/boot/efi", "/usr", "/etc", "/home", "/run/initramfs/live", "/run/rootfsbase", "/run/overlay"]
    for mp in check_mounts:
        if not Path(mp).exists():
            continue
        try:
            r = subprocess.run(["findmnt", "-n", "-o", "SOURCE", mp], capture_output=True, text=True, timeout=4)
            src = r.stdout.strip().split("[")[0]
            if not src.startswith("/dev/"):
                continue
            # Walk up parent chain (e.g. LVM LV -> LUKS -> partition -> physical disk)
            cur = src
            seen: set[str] = set()
            while cur and cur not in seen:
                seen.add(cur)
                pk = subprocess.run(["lsblk", "-no", "PKNAME", cur], capture_output=True, text=True, timeout=4)
                parents = [ln.strip() for ln in pk.stdout.splitlines() if ln.strip()]
                if not parents:
                    protected[cur] = f"Active system / live boot disk ({mp})"
                    break
                if len(parents) == 1:
                    cur = f"/dev/{parents[0]}"
                else:
                    for p in parents:
                        protected[f"/dev/{p}"] = f"Active system / live boot disk ({mp})"
                    break
        except Exception:
            continue
    return protected


_SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/home", "/usr", "/etc", "/var", "/opt", "[SWAP]"}


def _iter_descendants(node: dict) -> list[dict]:
    out: list[dict] = []
    for ch in node.get("children") or []:
        out.append(ch)
        out.extend(_iter_descendants(ch))
    return out


def list_block_disks(lsblk_json_override: dict | None = None, protected_override: dict[str, str] | None = None) -> list[DiskInfo]:
    """Enumerate physical disks with recursive safety protection flags (handles Btrfs multi-mountpoints, LVM & LUKS)."""
    prot = protected_override if protected_override is not None else _find_protected_parent_disks()
    data = lsblk_json_override
    if data is None:
        if not shutil.which("lsblk"):
            return []
        try:
            r = subprocess.run(
                ["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,TRAN,MOUNTPOINT,MOUNTPOINTS,FSTYPE"],
                capture_output=True, text=True, timeout=8,
            )
            data = json.loads(r.stdout) if r.returncode == 0 else {}
        except Exception:
            data = {}

    disks: list[DiskInfo] = []
    for dev in (data or {}).get("blockdevices") or []:
        if dev.get("type") != "disk":
            continue
        name = str(dev.get("name") or "")
        path = str(dev.get("path") or f"/dev/{name}")
        if name.startswith(("loop", "zram", "sr", "ram")):
            continue
        sz = int(dev.get("size") or 0)
        model = str(dev.get("model") or "Generic Disk").strip()
        tran = str(dev.get("tran") or "").strip().lower()
        parts: list[str] = []
        is_prot = path in prot
        reason = prot.get(path, "")
        for ch in _iter_descendants(dev):
            cname = str(ch.get("name") or "")
            cfst = str(ch.get("fstype") or "")
            mps: list[str] = []
            if ch.get("mountpoint"):
                mps.append(str(ch["mountpoint"]))
            for m in ch.get("mountpoints") or []:
                if m and str(m) not in mps:
                    mps.append(str(m))
            csz = _human_bytes(int(ch.get("size") or 0))
            mp_disp = ", mounted " + ", ".join(mps[:2]) + (f" (+{len(mps)-2})" if len(mps) > 2 else "") if mps else ""
            parts.append(f"{cname} ({csz}{', ' + cfst if cfst else ''}{mp_disp})")
            for cmp in mps:
                if cmp in _SYSTEM_MOUNTS or cmp.startswith(("/run/initramfs", "/run/rootfs", "/run/overlay")):
                    is_prot = True
                    reason = f"Contains active system mount ({cmp})"
                    break
        disks.append(
            DiskInfo(
                path=path,
                name=name,
                size_bytes=sz,
                size_human=_human_bytes(sz),
                model=model,
                tran=tran,
                is_protected=is_prot,
                protect_reason=reason,
                partitions=parts,
            )
        )
    return disks


def build_storage_plan(
    mode: str,
    disks: list[DiskInfo],
    purpose: str = "os_install",
    vg_name: str = "vg_imagineos",
    fs_type: str = "btrfs",
    swap_gb: int = 0,
    mount_point: str = "/mnt/imagineos-pool",
) -> StoragePlan:
    """Validate disk selection and generate exact, auditable storage setup commands."""
    spec = LAYOUT_MODES.get(mode)
    plan = StoragePlan(
        mode=mode,
        purpose=purpose,
        disks=disks,
        vg_name=re.sub(r"[^a-zA-Z0-9_-]", "", vg_name) or "vg_imagineos",
        fs_type=fs_type if fs_type in ("btrfs", "ext4", "xfs") else "btrfs",
        swap_gb=max(0, int(swap_gb)),
        mount_point=mount_point.strip() or "/mnt/imagineos-pool",
    )
    if not spec:
        plan.valid = False
        plan.error = f"Unknown storage layout mode: {mode}"
        return plan

    min_d = int(spec["min_disks"])
    if len(disks) < min_d:
        plan.valid = False
        plan.error = f"{spec['label']} requires at least {min_d} disk(s) (selected: {len(disks)})."
        return plan

    for d in disks:
        if d.is_protected:
            plan.valid = False
            plan.error = f"Refusing to modify protected disk {d.path}: {d.protect_reason}"
            return plan
        if not re.fullmatch(r"/dev/[a-zA-Z0-9._/-]+", d.path):
            plan.valid = False
            plan.error = f"Invalid block device path: {d.path}"
            return plan

    if mode == "btrfs_jbod" and purpose == "os_install":
        plan.warnings.append(
            "For an OS root across multiple disks in Btrfs RAID/JBOD, YaST Expert Partitioner (DVD-USB ISO) is recommended; "
            "this wizard configures a multi-disk Btrfs pool best used as a high-capacity /home or secondary data pool."
        )

    plan.warnings.append(
        "ALL EXISTING PARTITIONS AND DATA ON THE FOLLOWING DISK(S) WILL BE PERMANENTLY DESTROYED: "
        + ", ".join(f"{d.path} ({d.model}, {d.size_human})" for d in disks)
    )
    if mode in ("lvm_single", "raid0_lvm", "btrfs_jbod") and len(disks) > 1:
        plan.warnings.append(
            "No single-drive data redundancy: spanning/striping across multiple drives means a single disk failure can lose data. Maintain backups!"
        )

    cmds: list[str] = ["set -euo pipefail"]

    # Step 1: Unmount & wipe selected disks cleanly
    for d in disks:
        cmds.append(f"umount -R {d.path}* 2>/dev/null || true")
        cmds.append(f"wipefs -a -f {d.path}")
        cmds.append(f"parted -s {d.path} mklabel gpt")

    data_parts: list[str] = []
    efi_part = ""
    boot_part = ""

    if purpose == "os_install":
        # Disk 0 gets 512M EFI + 1024M /boot (unencrypted/non-LVM so GRUB2 boots RAID5/10/LVM cleanly!) + remaining LVM/RAID partition
        d0 = disks[0]
        cmds.append(f"parted -s -a optimal {d0.path} mkpart ESP fat32 1MiB 513MiB")
        cmds.append(f"parted -s {d0.path} set 1 esp on")
        cmds.append(f"parted -s -a optimal {d0.path} mkpart boot ext4 513MiB 1537MiB")
        cmds.append(f"parted -s -a optimal {d0.path} mkpart imagineos_pool 1537MiB 100%")
        efi_part = _disk_part_path(d0.path, 1)
        boot_part = _disk_part_path(d0.path, 2)
        p0_pool = _disk_part_path(d0.path, 3)
        data_parts.append(p0_pool)
        cmds.append(f"parted -s {d0.path} set 3 {'raid' if 'raid' in mode else 'lvm'} on")
        for d in disks[1:]:
            cmds.append(f"parted -s -a optimal {d.path} mkpart imagineos_pool 1MiB 100%")
            cmds.append(f"parted -s {d.path} set 1 {'raid' if 'raid' in mode else 'lvm'} on")
            data_parts.append(_disk_part_path(d.path, 1))
        cmds.append("udevadm settle")
        cmds.append(f"mkfs.fat -F32 -n EFI {efi_part}")
        cmds.append(f"mkfs.ext4 -F -L IMAGINEOS_BOOT {boot_part}")
    else:
        for d in disks:
            cmds.append(f"parted -s -a optimal {d.path} mkpart imagineos_pool 1MiB 100%")
            if mode != "btrfs_jbod":
                cmds.append(f"parted -s {d.path} set 1 {'raid' if 'raid' in mode else 'lvm'} on")
            data_parts.append(_disk_part_path(d.path, 1))
        cmds.append("udevadm settle")

    # Step 2: Assemble Storage Layer (LVM / mdadm+LVM / Btrfs multi-disk)
    if mode == "btrfs_jbod":
        parts_s = " ".join(data_parts)
        cmds.append(f"mkfs.btrfs -f -d single -m raid1 -L ImagineOS_Pool {parts_s}")
        if purpose == "data_pool":
            cmds.append(f"mkdir -p {plan.mount_point}")
            cmds.append(f"mount {data_parts[0]} {plan.mount_point}")
        else:
            plan.calamares_next_steps = [
                "1. Launch 'Install ImagineOS' (Calamares) on the Live Desktop.",
                "2. On the Partitions step, choose 'Manual partitioning'.",
                f"3. Select {efi_part} -> Edit -> Mount point: /boot/efi (keep FAT32, flag: boot).",
                f"4. Select {boot_part} -> Edit -> Mount point: /boot (keep ext4).",
                f"5. Select {data_parts[0]} (multi-disk Btrfs JBOD pool) -> Edit -> Mount point: / (keep existing Btrfs, do NOT reformat).",
                "   Tip: For full multi-disk Btrfs OS root management, the YaST DVD-USB installer is recommended.",
            ]
    else:
        pv_targets = list(data_parts)
        if mode.startswith("raid"):
            level_map = {"raid0_lvm": "0", "raid1_lvm": "1", "raid5_lvm": "5", "raid10_lvm": "10"}
            lvl = level_map[mode]
            md_dev = "/dev/md/imagineos"
            parts_s = " ".join(data_parts)
            cmds.append(f"mdadm --stop {md_dev} 2>/dev/null || true")
            cmds.append(
                f"mdadm --create --verbose --run --metadata=1.2 {md_dev} "
                f"--level={lvl} --raid-devices={len(data_parts)} {parts_s}"
            )
            cmds.append("mkdir -p /etc/mdadm")
            cmds.append("mdadm --detail --scan >> /etc/mdadm/mdadm.conf")
            pv_targets = [md_dev]

        pvs_s = " ".join(pv_targets)
        cmds.append(f"pvcreate -ff -y {pvs_s}")
        cmds.append(f"vgcreate -f {plan.vg_name} {pvs_s}")

        if purpose == "os_install":
            if plan.swap_gb > 0:
                cmds.append(f"lvcreate -y -L {plan.swap_gb}G -n swap {plan.vg_name}")
                cmds.append(f"mkswap /dev/{plan.vg_name}/swap")
            cmds.append(f"lvcreate -y -l 100%FREE -n root {plan.vg_name}")
            root_lv = f"/dev/{plan.vg_name}/root"
            if plan.fs_type == "btrfs":
                cmds.append(f"mkfs.btrfs -f -L ImagineOS_Root {root_lv}")
            elif plan.fs_type == "xfs":
                cmds.append(f"mkfs.xfs -f -L ImagineOS_Root {root_lv}")
            else:
                cmds.append(f"mkfs.ext4 -F -L ImagineOS_Root {root_lv}")
            plan.calamares_next_steps = [
                "1. Launch 'Install ImagineOS' (Calamares) on the Live Desktop.",
                "2. On the Partitions step, choose 'Manual partitioning'.",
                f"3. Select {efi_part} -> Edit -> Mount point: /boot/efi (keep FAT32, flag: boot).",
                f"4. Select {boot_part} -> Edit -> Mount point: /boot (keep ext4).",
                f"5. Select /dev/{plan.vg_name}/root -> Edit -> Mount point: / (format or keep {plan.fs_type.upper()}).",
                "6. Proceed with install — GRUB2 & dracut will automatically include LVM/mdadm boot support!",
            ]
        else:
            cmds.append(f"lvcreate -y -l 100%FREE -n data {plan.vg_name}")
            data_lv = f"/dev/{plan.vg_name}/data"
            if plan.fs_type == "btrfs":
                cmds.append(f"mkfs.btrfs -f -L ImagineOS_Data {data_lv}")
            elif plan.fs_type == "xfs":
                cmds.append(f"mkfs.xfs -f -L ImagineOS_Data {data_lv}")
            else:
                cmds.append(f"mkfs.ext4 -F -L ImagineOS_Data {data_lv}")
            cmds.append(f"mkdir -p {plan.mount_point}")
            cmds.append(f"mount {data_lv} {plan.mount_point}")

    plan.commands = cmds
    return plan


def execute_storage_plan(
    plan: StoragePlan,
    confirmation_token: str,
    dry_run: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Execute (or dry-run) a validated StoragePlan. Destructive execution REQUIRES confirmation_token == 'ERASE'."""
    if not plan.valid:
        return False, plan.error or "Invalid storage plan."
    if dry_run:
        if log_cb:
            log_cb("[DRY-RUN] Previewing commands (NO disks were modified):")
            for c in plan.commands:
                log_cb(f"  $ {c}")
        return True, "Dry-run complete — no disks were touched."
    if confirmation_token.strip() != "ERASE":
        return False, "Confirmation failed: you must type ERASE exactly to confirm permanent data loss."

    tmp_dir = Path(tempfile.mkdtemp(prefix="imagineos-storage-priv-"))
    os.chmod(tmp_dir, 0o700)
    script_p = tmp_dir / "apply-storage.sh"
    try:
        fd = os.open(str(script_p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("#!/usr/bin/env bash\n" + "\n".join(plan.commands) + "\n")
        cmd = ["bash", str(script_p)] if os.geteuid() == 0 else (
            ["pkexec", "bash", str(script_p)] if shutil.which("pkexec") else ["sudo", "bash", str(script_p)]
        )
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        assert proc.stdout is not None
        for raw in proc.stdout:
            if log_cb and raw.strip():
                log_cb(raw.rstrip())
        rc = proc.wait()
        if rc == 0:
            return True, "Storage layout created successfully!"
        return False, f"Storage setup failed with exit code {rc}."
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ==============================================================================
# Qt6 Guided Wizard GUI (ImagineOS Purple Theme + Loud Red Data-Loss Guard)
# ==============================================================================
def create_gui_window(disks_override: list[DiskInfo] | None = None):
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QRadioButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    class StorageWorker(QThread):
        line = pyqtSignal(str)
        done = pyqtSignal(bool, str)

        def __init__(self, plan: StoragePlan, token: str, dry: bool):
            super().__init__()
            self.plan, self.token, self.dry = plan, token, dry

        def run(self):
            ok, msg = execute_storage_plan(self.plan, self.token, dry_run=self.dry, log_cb=self.line.emit)
            self.done.emit(ok, msg)

    class StorageWizardWindow(QMainWindow):
        def __init__(self, initial_disks: list[DiskInfo] | None = None):
            super().__init__()
            self._disks_override = initial_disks
            self.setWindowTitle(f"ImagineOS Storage Wizard (LVM / Software RAID / JBOD) v{__version__}")
            self.resize(980, 740)
            self.setStyleSheet(
                "QMainWindow, QWidget { background: #13111c; color: #e2e8f0; font-size: 9.5pt; }"
                "QFrame#Banner { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #4c1d95,stop:1 #7c3aed); border-radius: 10px; }"
                "QFrame#DangerBox { background: #450a0a; border: 2px solid #ef4444; border-radius: 10px; }"
                "QFrame#Card { background: #1d1930; border: 1px solid #322a52; border-radius: 10px; }"
                "QPushButton { background: #292342; border: 1px solid #43386b; color: #f3e8ff; border-radius: 8px; padding: 6px 14px; font-weight: 600; }"
                "QPushButton[danger='true'] { background: #991b1b; border: 1px solid #ef4444; color: #ffffff; font-weight: 800; }"
                "QTableWidget { background: #141120; border: 1px solid #322a52; border-radius: 8px; }"
                "QHeaderView::section { background: #221c38; color: #d8b4fe; border: none; padding: 6px; font-weight: 700; }"
                "QLineEdit, QComboBox, QSpinBox, QPlainTextEdit { background: #141120; border: 1px solid #352d54; border-radius: 6px; padding: 5px; color: #f8fafc; }"
            )
            self._disks: list[DiskInfo] = []
            self._worker: StorageWorker | None = None

            root = QWidget()
            lay = QVBoxLayout(root)
            lay.setContentsMargins(16, 14, 16, 12)
            lay.setSpacing(10)

            banner = QFrame()
            banner.setObjectName("Banner")
            bl = QVBoxLayout(banner)
            bl.setContentsMargins(16, 12, 16, 12)
            bt = QLabel("ImagineOS Storage Onboarding Wizard — LVM, Software RAID & JBOD")
            bt.setStyleSheet("font-size: 13.5pt; font-weight: 800; color: #ffffff; background: transparent;")
            bs = QLabel("Prepare LVM, mdadm Software RAID (0/1/5/10), or JBOD pools cleanly for Calamares Live installs or secondary storage.")
            bs.setWordWrap(True)
            bs.setStyleSheet("font-size: 9pt; color: #ede9fe; background: transparent;")
            bl.addWidget(bt)
            bl.addWidget(bs)
            lay.addWidget(banner)

            # Unmistakable Data Loss Warning Banner
            warn = QFrame()
            warn.setObjectName("DangerBox")
            wl = QVBoxLayout(warn)
            wl.setContentsMargins(14, 10, 14, 10)
            wt = QLabel("⚠ WARNING — PERMANENT DATA LOSS: Formatting or combining drives into LVM, Software RAID, or JBOD permanently ERASES ALL EXISTING DATA on every selected drive! Back up your files before proceeding. Active system/Live-USB disks are automatically locked.")
            wt.setWordWrap(True)
            wt.setStyleSheet("color: #fecaca; font-weight: 700; font-size: 9pt; background: transparent;")
            wl.addWidget(wt)
            lay.addWidget(warn)

            # Configuration Card
            cfg = QFrame()
            cfg.setObjectName("Card")
            cl = QVBoxLayout(cfg)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(8)

            r1 = QHBoxLayout()
            r1.addWidget(QLabel("Storage Layout:"))
            self.mode_combo = QComboBox()
            for mk, mspec in LAYOUT_MODES.items():
                self.mode_combo.addItem(mspec["label"], mk)
            self.mode_combo.currentIndexChanged.connect(self._update_mode_info)
            r1.addWidget(self.mode_combo, 1)
            cl.addLayout(r1)

            self.mode_desc = QLabel("")
            self.mode_desc.setWordWrap(True)
            self.mode_desc.setStyleSheet("color: #cbd5e1; font-size: 8.6pt; background: transparent;")
            cl.addWidget(self.mode_desc)

            r2 = QHBoxLayout()
            self.rb_os = QRadioButton("Prepare for ImagineOS Install (Calamares: creates EFI + /boot + LVM/RAID)")
            self.rb_os.setChecked(True)
            self.rb_data = QRadioButton("Secondary Multi-Disk Data Pool (mount at /mnt/imagineos-pool)")
            r2.addWidget(self.rb_os)
            r2.addWidget(self.rb_data)
            cl.addLayout(r2)

            r3 = QHBoxLayout()
            r3.addWidget(QLabel("Filesystem:"))
            self.fs_combo = QComboBox()
            self.fs_combo.addItems(["btrfs", "ext4", "xfs"])
            r3.addWidget(self.fs_combo)
            r3.addWidget(QLabel("LVM VG Name:"))
            self.vg_edit = QLineEdit("vg_imagineos")
            self.vg_edit.setFixedWidth(150)
            r3.addWidget(self.vg_edit)
            r3.addWidget(QLabel("Swap LV (GB):"))
            self.swap_spin = QSpinBox()
            self.swap_spin.setRange(0, 128)
            self.swap_spin.setValue(4)
            r3.addWidget(self.swap_spin)
            r3.addStretch()
            cl.addLayout(r3)
            lay.addWidget(cfg)

            # Disk Selection Table
            self.disk_table = QTableWidget(0, 5)
            self.disk_table.setHorizontalHeaderLabels(["Use", "Device", "Size", "Model / Bus", "Existing Partitions & Status"])
            self.disk_table.verticalHeader().setVisible(False)
            self.disk_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            hh = self.disk_table.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
            lay.addWidget(self.disk_table, 1)

            brow = QHBoxLayout()
            btn_ref = QPushButton("Rescan Drives")
            btn_ref.clicked.connect(self._load_disks)
            btn_dry = QPushButton("Preview Commands (Dry Run)")
            btn_dry.clicked.connect(lambda: self._run(dry_run=True))
            btn_go = QPushButton("Erase Selected Drives & Build Storage Layout")
            btn_go.setProperty("danger", "true")
            btn_go.clicked.connect(lambda: self._run(dry_run=False))
            brow.addWidget(btn_ref)
            brow.addWidget(btn_dry)
            brow.addStretch()
            brow.addWidget(btn_go)
            lay.addLayout(brow)

            self.log_box = QPlainTextEdit()
            self.log_box.setReadOnly(True)
            self.log_box.setFixedHeight(140)
            self.log_box.setPlaceholderText("Dry-run command preview & Calamares next-step instructions appear here…")
            lay.addWidget(self.log_box)

            self.setCentralWidget(root)
            self._update_mode_info()
            self._load_disks()

        def _update_mode_info(self):
            mk = str(self.mode_combo.currentData() or "lvm_single")
            sp = LAYOUT_MODES[mk]
            self.mode_desc.setText(f"{sp['summary']}  |  Redundancy: {sp['redundancy']}  (Min drives: {sp['min_disks']})")

        def _load_disks(self):
            self._disks = list(self._disks_override) if self._disks_override is not None else list_block_disks()
            self.disk_table.setRowCount(0)
            for i, d in enumerate(self._disks):
                self.disk_table.insertRow(i)
                chk = QCheckBox()
                chk.setEnabled(not d.is_protected)
                self.disk_table.setCellWidget(i, 0, chk)
                self.disk_table.setItem(i, 1, QTableWidgetItem(d.path))
                self.disk_table.setItem(i, 2, QTableWidgetItem(d.size_human))
                self.disk_table.setItem(i, 3, QTableWidgetItem(f"{d.model} ({d.tran or 'disk'})"))
                st = f"LOCKED: {d.protect_reason}" if d.is_protected else (", ".join(d.partitions) or "Empty / No partitions")
                self.disk_table.setItem(i, 4, QTableWidgetItem(st))

        def _selected_disks(self) -> list[DiskInfo]:
            out = []
            for i, d in enumerate(self._disks):
                w = self.disk_table.cellWidget(i, 0)
                if isinstance(w, QCheckBox) and w.isChecked():
                    out.append(d)
            return out

        def _run(self, dry_run: bool):
            plan = build_storage_plan(
                mode=str(self.mode_combo.currentData() or "lvm_single"),
                disks=self._selected_disks(),
                purpose="os_install" if self.rb_os.isChecked() else "data_pool",
                vg_name=self.vg_edit.text(),
                fs_type=self.fs_combo.currentText(),
                swap_gb=self.swap_spin.value(),
            )
            if not plan.valid:
                QMessageBox.warning(self, "Storage Wizard", plan.error)
                return
            token = ""
            if not dry_run:
                warn_txt = "\n".join(plan.warnings) + "\n\nType ERASE below to permanently format the selected drive(s):"
                txt, ok = QInputDialog.getText(self, "CONFIRM PERMANENT DATA LOSS", warn_txt)
                if not ok or txt.strip() != "ERASE":
                    self.log_box.appendPlainText("[*] Cancelled — no disks were touched.")
                    return
                token = txt.strip()

            self._worker = StorageWorker(plan, token, dry_run)
            self._worker.line.connect(self.log_box.appendPlainText)
            def _done(ok_r, msg_r):
                self.log_box.appendPlainText(f"[{'+' if ok_r else '!'}] {msg_r}")
                if ok_r and plan.calamares_next_steps:
                    self.log_box.appendPlainText("\n--- Next Steps in Calamares ---")
                    for s in plan.calamares_next_steps:
                        self.log_box.appendPlainText(s)
            self._worker.done.connect(_done)
            self._worker.start()

    app = QApplication.instance() or QApplication(sys.argv)
    win = StorageWizardWindow(initial_disks=disks_override)
    return app, win


def launch_gui() -> int:
    app, win = create_gui_window()
    win.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="imagineos-storage-wizard", description="Guided LVM, Software RAID (mdadm) & JBOD Setup Wizard for ImagineOS.")
    p.add_argument("--gui", action="store_true", help="Launch Qt6 Storage Wizard GUI (default when DISPLAY/WAYLAND_DISPLAY is set)")
    p.add_argument("--list-disks", action="store_true", help="List detected physical disks & safety protection status")
    p.add_argument("--mode", choices=list(LAYOUT_MODES.keys()), default="lvm_single")
    p.add_argument("--purpose", choices=["os_install", "data_pool"], default="os_install")
    p.add_argument("--disks", nargs="*", help="Target disk device paths (e.g. /dev/sdb /dev/sdc)")
    p.add_argument("--fs", choices=["btrfs", "ext4", "xfs"], default="btrfs")
    p.add_argument("--vg", default="vg_imagineos")
    p.add_argument("--swap-gb", type=int, default=4)
    p.add_argument("--dry-run", action="store_true", help="Preview exact commands without touching any disk")
    p.add_argument("--confirm-erase", default="", help="Must be set to 'ERASE' to execute destructive disk commands")
    args = p.parse_args(argv)

    if args.list_disks:
        for d in list_block_disks():
            tag = f"LOCKED ({d.protect_reason})" if d.is_protected else "AVAILABLE"
            print(f"{d.path:14s} {d.size_human:9s} {d.model[:26]:26s} [{tag}]")
        return 0

    if args.gui or (not args.disks and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))):
        return launch_gui()

    if not args.disks:
        p.print_help()
        return 0

    all_d = {d.path: d for d in list_block_disks()}
    sel = [all_d[x] for x in args.disks if x in all_d]
    if len(sel) != len(args.disks):
        missing = [x for x in args.disks if x not in all_d]
        print(f"[!] Disk(s) not found: {', '.join(missing)}", file=sys.stderr)
        return 2

    plan = build_storage_plan(args.mode, sel, purpose=args.purpose, vg_name=args.vg, fs_type=args.fs, swap_gb=args.swap_gb)
    if not plan.valid:
        print(f"[!] {plan.error}", file=sys.stderr)
        return 1
    for w in plan.warnings:
        print(f"WARNING: {w}")
    ok, msg = execute_storage_plan(plan, args.confirm_erase, dry_run=args.dry_run or (args.confirm_erase != "ERASE"), log_cb=print)
    print(f"[{'+' if ok else '!'}] {msg}")
    if plan.calamares_next_steps:
        print("\nNext Steps in Calamares:")
        for st in plan.calamares_next_steps:
            print(f"  {st}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
