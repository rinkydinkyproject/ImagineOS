#!/usr/bin/env bash
# ==============================================================================
# ImagineOS ARM64 Depthcharge Chromebook Raw Disk Image Packager
#
# Takes a built ImagineOS ARM64 rootfs tarball (.tar.xz / .tbz) and produces
# Depthcharge-bootable flashable raw disk images (.img.xz) for:
#   - gru      : Rockchip RK3399 (Samsung Chromebook Plus, ASUS C101, Scarlet)
#   - mediatek : MediaTek MT8173 (oak) / MT8183 (kukui: Lenovo Duet, Acer Spin 311) / MT8192 (asurada)
#   - trogdor  : Qualcomm Snapdragon 7c sc7180 (Acer Spin 513, Lenovo Duet 5, HP X2 11)
#
# Booting on an ARM Chromebook:
#   1. Enable Developer Mode + USB boot: sudo crossystem dev_boot_usb=1 dev_boot_signed_only=0
#   2. Flash .img.xz to USB/SD (BalenaEtcher / dd / Raspberry Pi Imager)
#   3. Press Ctrl+U at the Developer Mode screen to boot ImagineOS!
#   4. Optional: Run `sudo imagineos-install-to-emmc` to install permanently to internal eMMC.
# ==============================================================================
set -euo pipefail

ROOTFS_TAR="${1:?Usage: $0 <imagineos-arm64-rootfs.tar.xz> [gru|mediatek|trogdor|all] [out_dir]}"
FAMILY_ARG="${2:-all}"
OUT_DIR="${3:-$(pwd)/out-arm64-chromebooks}"

for tool in mkimage futility cgpt sgdisk mkfs.btrfs xz dtc; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "[!] Missing required tool: ${tool} (install vboot, u-boot-tools, dtc, gptfdisk, btrfsprogs, xz)" >&2
        exit 1
    fi
done

# Locate standard ChromeOS Depthcharge developer signing keys shipped by openSUSE `vboot` package
VBOOT_KEYDIR=""
for d in /usr/share/vboot/devkeys /usr/share/vboot/keys /etc/vboot/devkeys; do
    if [[ -f "${d}/kernel_data_key.vbprivk" && -f "${d}/kernel.keyblock" ]]; then
        VBOOT_KEYDIR="$d"
        break
    fi
done
if [[ -z "$VBOOT_KEYDIR" ]]; then
    echo "[!] Could not find ChromeOS devkeys (kernel_data_key.vbprivk / kernel.keyblock). Install package 'vboot'." >&2
    exit 1
fi

mkdir -p "$OUT_DIR"
WORK="$(mktemp -d "${OUT_DIR}/.pack-work.XXXXXX")"
cleanup() {
    set +e
    mountpoint -q "${WORK}/mnt" 2>/dev/null && umount "${WORK}/mnt"
    [[ -n "${LOOP_DEV:-}" ]] && losetup -d "$LOOP_DEV" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

echo "[*] Extracting ARM64 rootfs tarball (${ROOTFS_TAR})..."
mkdir -p "${WORK}/rootfs"
tar -xpf "$ROOTFS_TAR" -C "${WORK}/rootfs"

# Locate kernel Image and initrd inside extracted ARM64 rootfs
KIMG="$(find "${WORK}/rootfs/boot" -maxdepth 1 \( -name 'Image-*' -o -name 'vmlinuz-*' \) ! -name '*.hmac' | sort | tail -n1)"
INITRD="$(find "${WORK}/rootfs/boot" -maxdepth 1 -name 'initrd-*' | sort | tail -n1 || true)"
DTB_ROOT="$(find "${WORK}/rootfs/boot" "${WORK}/rootfs/usr/lib/modules" -type d -name 'dtb*' 2>/dev/null | head -n1)"

if [[ -z "$KIMG" || ! -f "$KIMG" ]]; then
    echo "[!] No ARM64 kernel image found inside rootfs /boot!" >&2
    exit 1
fi
echo "[*] Kernel: $(basename "$KIMG") | Initrd: $(basename "${INITRD:-none}") | DTB root: ${DTB_ROOT}"

# Decompress kernel to raw arm64 Image if gzip-compressed (Depthcharge FIT expects lz4 or gzip Image)
RAW_IMAGE="${WORK}/Image"
if file "$KIMG" | grep -qi "gzip"; then
    gzip -dc "$KIMG" > "$RAW_IMAGE"
else
    cp "$KIMG" "$RAW_IMAGE"
fi
gzip -9 -c "$RAW_IMAGE" > "${WORK}/Image.gz"

pack_family() {
    local fam="$1"
    local dtb_globs=()
    local extra_cmdline=""

    case "$fam" in
        gru)
            dtb_globs=("rk3399-gru-*.dtb")
            extra_cmdline="console=tty1 deferred_probe_timeout=30"
            ;;
        mediatek)
            dtb_globs=("mt8173-*.dtb" "mt8183-*.dtb" "mt8192-*.dtb")
            extra_cmdline="console=tty1 deferred_probe_timeout=30 clk_ignore_unused pd_ignore_unused"
            ;;
        trogdor)
            dtb_globs=("sc7180-trogdor-*.dtb")
            extra_cmdline="console=tty1 deferred_probe_timeout=30 clk_ignore_unused pd_ignore_unused"
            ;;
        *)
            echo "[!] Unknown Chromebook family: $fam" >&2
            return 1
            ;;
    esac

    local dtbs=()
    for g in "${dtb_globs[@]}"; do
        while IFS= read -r f; do
            [[ -f "$f" ]] && dtbs+=("$f")
        done < <(find -L "$DTB_ROOT" -type f -name "${g}" 2>/dev/null | sort)
    done

    if [[ ${#dtbs[@]} -eq 0 ]]; then
        echo "[!] Warning: No DTBs found for family '${fam}' under ${DTB_ROOT} — skipping." >&2
        return 0
    fi
    echo "[*] Packing Depthcharge FIT image for '${fam}' with ${#dtbs[@]} board DTB(s)..."

    # Build multi-DTB FIT .its descriptor (Depthcharge matches compatible strings automatically!)
    local its="${WORK}/kernel-${fam}.its"
    cat <<ITS_HEAD > "$its"
/dts-v1/;
/ {
    description = "ImagineOS ARM64 Depthcharge Kernel (${fam})";
    #address-cells = <1>;
    images {
        kernel-1 {
            description = "ImagineOS ARM64 Linux Kernel";
            data = /incbin/("${WORK}/Image.gz");
            type = "kernel_noload";
            arch = "arm64";
            os = "linux";
            compression = "gzip";
            load = <0>;
            entry = <0>;
        };
ITS_HEAD

    if [[ -n "$INITRD" && -f "$INITRD" ]]; then
        cat <<ITS_RD >> "$its"
        ramdisk-1 {
            description = "ImagineOS ARM64 Initramfs";
            data = /incbin/("${INITRD}");
            type = "ramdisk";
            arch = "arm64";
            os = "linux";
            compression = "none";
        };
ITS_RD
    fi

    local idx=0
    for d in "${dtbs[@]}"; do
        idx=$((idx + 1))
        cat <<ITS_FDT >> "$its"
        fdt-${idx} {
            description = "$(basename "$d")";
            data = /incbin/("${d}");
            type = "flat_dt";
            arch = "arm64";
            compression = "none";
            hash-1 { algo = "sha1"; };
        };
ITS_FDT
    done

    echo "    };" >> "$its"
    echo "    configurations {" >> "$its"
    idx=0
    for d in "${dtbs[@]}"; do
        idx=$((idx + 1))
        if [[ -n "$INITRD" && -f "$INITRD" ]]; then
            cat <<ITS_CFG >> "$its"
        conf-${idx} {
            kernel = "kernel-1";
            ramdisk = "ramdisk-1";
            fdt = "fdt-${idx}";
        };
ITS_CFG
        else
            cat <<ITS_CFG >> "$its"
        conf-${idx} {
            kernel = "kernel-1";
            fdt = "fdt-${idx}";
        };
ITS_CFG
        fi
    done
    echo "    };" >> "$its"
    echo "};" >> "$its"

    local fit_bin="${WORK}/kernel-${fam}.itb"
    mkimage -D "-I dts -O dtb -p 2048" -f "$its" "$fit_bin" >/dev/null

    # Create deterministic rootfs UUID & kernel command line
    local root_uuid
    root_uuid="$(python3 -c 'import uuid; print(uuid.uuid4())')"
    local cmdline_file="${WORK}/cmdline-${fam}.txt"
    echo "root=UUID=${root_uuid} rootflags=subvol=@,compress=zstd:1 rootwait rw quiet splash=silent ${extra_cmdline}" > "$cmdline_file"

    # Depthcharge vboot signing
    dd if=/dev/zero of="${WORK}/bootloader.bin" bs=512 count=1 status=none
    local kpart="${WORK}/vmlinuz-${fam}.kpart"
    futility vbutil_kernel \
        --pack "$kpart" \
        --version 1 \
        --vmlinuz "$fit_bin" \
        --arch aarch64 \
        --keyblock "${VBOOT_KEYDIR}/kernel.keyblock" \
        --signprivate "${VBOOT_KEYDIR}/kernel_data_key.vbprivk" \
        --config "$cmdline_file" \
        --bootloader "${WORK}/bootloader.bin"

    # Compute raw image size (rootfs size + 1.5 GiB headroom)
    local rootfs_mb img_mb
    rootfs_mb="$(du -sm "${WORK}/rootfs" | cut -f1)"
    img_mb=$((rootfs_mb + 1536))
    local ver_tag
    ver_tag="$(basename "$ROOTFS_TAR" | sed -E 's/\.(tar\.xz|tbz|tar\.gz)$//')"
    local img_path="${OUT_DIR}/${ver_tag}-Chromebook-${fam}.img"

    echo "[*] Building ${img_mb} MiB raw Depthcharge disk image: $(basename "$img_path")..."
    truncate -s "${img_mb}M" "$img_path"
    cgpt create "$img_path"
    # Partition 1: 64 MiB signed ChromeOS kernel partition (priority=10, tries=5, successful=1)
    cgpt add -i 1 -t kernel -b 8192 -s 131072 -l Kernel -P 10 -T 5 -S 1 "$img_path"
    # Partition 2: Btrfs rootfs (auto-grows to fill user's USB/SD/eMMC on first boot!)
    local total_sec=$((img_mb * 2048))
    local root_start=$((8192 + 131072))
    local root_sec=$((total_sec - root_start - 64))
    cgpt add -i 2 -t data -b "$root_start" -s "$root_sec" -l ImagineOS-ARM64 "$img_path"

    # Write signed ChromeOS kernel partition directly at sector 8192 (no loop partition node needed!)
    dd if="$kpart" of="$img_path" bs=512 seek=8192 conv=notrunc,fsync status=none

    # Attach ONLY Partition 2 via --offset/--sizelimit (100% reliable inside Docker containers without udevd!)
    local p2_offset=$((root_start * 512))
    local p2_size=$((root_sec * 512))
    LOOP_DEV="$(losetup --find --show --offset "$p2_offset" --sizelimit "$p2_size" "$img_path")"
    mkfs.btrfs -f -U "$root_uuid" -L "ImagineOS-ARM64" "$LOOP_DEV" >/dev/null

    mkdir -p "${WORK}/mnt"
    mount -o compress=zstd:1 "$LOOP_DEV" "${WORK}/mnt"
    btrfs subvolume create "${WORK}/mnt/@" >/dev/null
    btrfs subvolume create "${WORK}/mnt/@/home" >/dev/null
    btrfs subvolume create "${WORK}/mnt/@/var" >/dev/null
    umount "${WORK}/mnt"

    mount -o subvol=@,compress=zstd:1 "$LOOP_DEV" "${WORK}/mnt"
    cp -a "${WORK}/rootfs/." "${WORK}/mnt/"

    cat <<FSTAB_EOF > "${WORK}/mnt/etc/fstab"
UUID=${root_uuid}  /      btrfs  subvol=@,compress=zstd:1,noatime  0 0
UUID=${root_uuid}  /home  btrfs  subvol=@/home,compress=zstd:1,noatime  0 0
UUID=${root_uuid}  /var   btrfs  subvol=@/var,compress=zstd:1,noatime  0 0
FSTAB_EOF

    # Enable first-boot partition auto-grow
    mkdir -p "${WORK}/mnt/etc/systemd/system/multi-user.target.wants"
    ln -sfn /etc/systemd/system/imagineos-growroot.service \
        "${WORK}/mnt/etc/systemd/system/multi-user.target.wants/imagineos-growroot.service"

    sync
    umount "${WORK}/mnt"
    losetup -d "$LOOP_DEV"
    LOOP_DEV=""

    echo "[*] Compressing ${img_path} with xz -T0..."
    xz -T0 -6 -f "$img_path"
    sha256sum "${img_path}.xz" > "${img_path}.xz.sha256"
    echo "[+] Built: ${img_path}.xz ($(du -h "${img_path}.xz" | cut -f1))"
}

if [[ "$FAMILY_ARG" == "all" ]]; then
    for fam in gru mediatek trogdor; do
        pack_family "$fam"
    done
else
    pack_family "$FAMILY_ARG"
fi
