"""Unit & headless Qt6 GUI tests for ImagineOS Storage Onboarding Wizard."""
from __future__ import annotations

import os
import unittest

import imagineos_storage_wizard as sw


FAKE_LSBLK = {
    "blockdevices": [
        {
            "name": "nvme0n1",
            "path": "/dev/nvme0n1",
            "type": "disk",
            "size": 1000204886016,
            "model": "Samsung 980 PRO",
            "tran": "nvme",
            "children": [
                {"name": "nvme0n1p1", "size": 536870912, "fstype": "vfat", "mountpoint": "/boot/efi"},
                {"name": "nvme0n1p2", "size": 999668015104, "fstype": "btrfs", "mountpoint": "/"},
            ],
        },
        {
            "name": "sdb",
            "path": "/dev/sdb",
            "type": "disk",
            "size": 500107862016,
            "model": "WD Blue 500GB",
            "tran": "sata",
            "children": [],
        },
        {
            "name": "sdc",
            "path": "/dev/sdc",
            "type": "disk",
            "size": 500107862016,
            "model": "WD Blue 500GB",
            "tran": "sata",
            "children": [],
        },
        {
            "name": "sdd",
            "path": "/dev/sdd",
            "type": "disk",
            "size": 500107862016,
            "model": "WD Blue 500GB",
            "tran": "sata",
            "children": [],
        },
        {
            "name": "nvme1n1",
            "path": "/dev/nvme1n1",
            "type": "disk",
            "size": 2000398934016,
            "model": "Crucial P3 Plus",
            "tran": "nvme",
            "children": [],
        },
        {
            "name": "loop0",
            "path": "/dev/loop0",
            "type": "disk",
            "size": 104857600,
            "model": "loop",
            "tran": "",
            "children": [],
        },
        {
            "name": "zram0",
            "path": "/dev/zram0",
            "type": "disk",
            "size": 8589934592,
            "model": "zram",
            "tran": "",
            "children": [],
        },
    ]
}


class StorageWizardTests(unittest.TestCase):
    def setUp(self):
        self.disks = sw.list_block_disks(
            lsblk_json_override=FAKE_LSBLK,
            protected_override={"/dev/nvme0n1": "Active system / live boot disk (/)"},
        )
        self.by_path = {d.path: d for d in self.disks}

    def test_disk_enumeration_and_protection(self):
        self.assertNotIn("/dev/loop0", self.by_path)
        self.assertNotIn("/dev/zram0", self.by_path)
        self.assertTrue(self.by_path["/dev/nvme0n1"].is_protected)
        self.assertFalse(self.by_path["/dev/sdb"].is_protected)
        self.assertFalse(self.by_path["/dev/nvme1n1"].is_protected)

    def test_protected_disk_is_always_refused(self):
        plan = sw.build_storage_plan("lvm_single", [self.by_path["/dev/nvme0n1"]], purpose="os_install")
        self.assertFalse(plan.valid)
        self.assertIn("protected disk", plan.error.lower())

    def test_lvm_single_and_nvme_partition_naming(self):
        plan = sw.build_storage_plan(
            "lvm_single",
            [self.by_path["/dev/nvme1n1"], self.by_path["/dev/sdb"]],
            purpose="os_install",
            vg_name="vg_imagineos",
            fs_type="btrfs",
            swap_gb=8,
        )
        self.assertTrue(plan.valid, plan.error)
        joined = "\n".join(plan.commands)
        self.assertIn("mkfs.fat -F32 -n EFI /dev/nvme1n1p1", joined)
        self.assertIn("mkfs.ext4 -F -L IMAGINEOS_BOOT /dev/nvme1n1p2", joined)
        self.assertIn("pvcreate -ff -y /dev/nvme1n1p3 /dev/sdb1", joined)
        self.assertIn("vgcreate -f vg_imagineos /dev/nvme1n1p3 /dev/sdb1", joined)
        self.assertIn("lvcreate -y -L 8G -n swap vg_imagineos", joined)
        self.assertIn("mkfs.btrfs -f -L ImagineOS_Root /dev/vg_imagineos/root", joined)
        self.assertTrue(any("PERMANENTLY DESTROYED" in w for w in plan.warnings))
        self.assertTrue(any("Manual partitioning" in s for s in plan.calamares_next_steps))

    def test_raid5_requires_three_disks_and_builds_mdadm(self):
        bad = sw.build_storage_plan("raid5_lvm", [self.by_path["/dev/sdb"], self.by_path["/dev/sdc"]])
        self.assertFalse(bad.valid)
        self.assertIn("3 disk", bad.error)

        good = sw.build_storage_plan(
            "raid5_lvm",
            [self.by_path["/dev/sdb"], self.by_path["/dev/sdc"], self.by_path["/dev/sdd"]],
            purpose="os_install",
            fs_type="ext4",
            swap_gb=0,
        )
        self.assertTrue(good.valid, good.error)
        joined = "\n".join(good.commands)
        self.assertIn("mdadm --create --verbose --run --metadata=1.2 /dev/md/imagineos --level=5 --raid-devices=3 /dev/sdb3 /dev/sdc1 /dev/sdd1", joined)
        self.assertIn("mdadm --detail --scan >> /etc/mdadm/mdadm.conf", joined)
        self.assertIn("pvcreate -ff -y /dev/md/imagineos", joined)
        self.assertIn("mkfs.ext4 -F -L ImagineOS_Root /dev/vg_imagineos/root", joined)

    def test_btrfs_jbod_data_pool_and_os_install(self):
        pool = sw.build_storage_plan(
            "btrfs_jbod",
            [self.by_path["/dev/sdb"], self.by_path["/dev/sdc"]],
            purpose="data_pool",
            mount_point="/mnt/games-pool",
        )
        self.assertTrue(pool.valid, pool.error)
        joined = "\n".join(pool.commands)
        self.assertIn("mkfs.btrfs -f -d single -m raid1 -L ImagineOS_Pool /dev/sdb1 /dev/sdc1", joined)
        self.assertIn("mount /dev/sdb1 /mnt/games-pool", joined)

        os_pool = sw.build_storage_plan(
            "btrfs_jbod",
            [self.by_path["/dev/sdb"], self.by_path["/dev/sdc"]],
            purpose="os_install",
        )
        self.assertTrue(os_pool.valid)
        self.assertTrue(len(os_pool.calamares_next_steps) >= 5)

    def test_execution_safety_rails(self):
        plan = sw.build_storage_plan("lvm_single", [self.by_path["/dev/sdb"]], purpose="data_pool")
        logs: list[str] = []
        ok_dry, msg_dry = sw.execute_storage_plan(plan, confirmation_token="", dry_run=True, log_cb=logs.append)
        self.assertTrue(ok_dry)
        self.assertIn("Dry-run", msg_dry)
        self.assertTrue(any("pvcreate" in line for line in logs))

        ok_bad, msg_bad = sw.execute_storage_plan(plan, confirmation_token="yes", dry_run=False)
        self.assertFalse(ok_bad)
        self.assertIn("ERASE", msg_bad)

    def test_btrfs_multi_mountpoints_and_nested_luks_are_locked(self):
        nested = {
            "blockdevices": [
                {
                    "name": "nvme0n1",
                    "path": "/dev/nvme0n1",
                    "type": "disk",
                    "size": 1000204886016,
                    "model": "Btrfs Root Disk",
                    "tran": "nvme",
                    "children": [
                        {
                            "name": "nvme0n1p2",
                            "size": 999668015104,
                            "mountpoint": "/var/tmp",
                            "mountpoints": ["/var/tmp", "/usr", "/etc"],
                            "children": [
                                {
                                    "name": "luks-root",
                                    "size": 999668015104,
                                    "mountpoint": None,
                                    "mountpoints": ["/"],
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        disks = sw.list_block_disks(lsblk_json_override=nested, protected_override={})
        self.assertEqual(len(disks), 1)
        self.assertTrue(disks[0].is_protected)
        self.assertIn("active system mount", disks[0].protect_reason.lower())

    def test_headless_qt6_gui_renders_with_locked_root_disk(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app, win = sw.create_gui_window(disks_override=self.disks)
        self.assertEqual(win.mode_combo.count(), len(sw.LAYOUT_MODES))
        self.assertEqual(win.disk_table.rowCount(), len(self.disks))
        # Row 0 is protected /dev/nvme0n1 -> checkbox MUST be disabled
        chk0 = win.disk_table.cellWidget(0, 0)
        chk1 = win.disk_table.cellWidget(1, 0)
        self.assertFalse(chk0.isEnabled())
        self.assertTrue(chk1.isEnabled())
        self.assertIn("LOCKED:", win.disk_table.item(0, 4).text())
        win.close()


if __name__ == "__main__":
    unittest.main()
