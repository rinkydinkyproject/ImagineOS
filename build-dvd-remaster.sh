#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${PROJECT_DIR}/distro.conf"
source "${PROJECT_DIR}/lib-timer.sh"
trap _stop_timer_bg EXIT

SOURCE_ISO="${1:-}"
if [[ -z "$SOURCE_ISO" ]]; then
    SOURCE_ISO="$(ls -1t "${PROJECT_DIR}"/openSUSE-Slowroll-DVD-*.iso 2>/dev/null | head -n 1 || true)"
fi

if [[ -z "$SOURCE_ISO" || ! -f "$SOURCE_ISO" ]]; then
    echo "Usage: $0 [/path/to/openSUSE-Slowroll-DVD-x86_64-*.iso]"
    echo "No source Slowroll DVD ISO found in ${PROJECT_DIR}."
    exit 1
fi

OUT_DVD_DIR="${PROJECT_DIR}/$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo out-dvd-immutable || echo out-dvd-remaster)"
OUTPUT_ISO="${OUT_DVD_DIR}/${ISO_PREFIX:-${DISTRO_NAME}}-${DISTRO_VERSION}-DVD-USB-x86_64.iso"
mkdir -p "$(dirname "$OUTPUT_ISO")"

# 1. Fetch cached extras/GPG keys first, then regenerate branding overlay, build local offline RPM repo, and generate autoinst.xml
run_timed "Fetch/verify cached extras & GPG keys" "${PROJECT_DIR}/fetch-extras.sh"
run_timed "Generate branding & Plymouth splash" "${PROJECT_DIR}/generate-branding.sh"
run_timed "Build & verify local offline RPM repo" "${PROJECT_DIR}/build-local-repo.sh" "$SOURCE_ISO"
run_timed "Generate AutoYaST profile" "${PROJECT_DIR}/generate-autoyast.sh"

if ! command -v mksusecd >/dev/null 2>&1; then
    echo "[*] Installing mksusecd via zypper..."
    sudo zypper --non-interactive install mksusecd
fi

# Inject autoinst.xml & branding archive directly into inst-sys (/etc/imagineos/)
# so YaST2 copy_local_file() ALWAYS finds them locally regardless of CD/USB boot device
mkdir -p "${PROJECT_DIR}/dvd-remaster/instsys-overlay/etc/imagineos"
cp "${PROJECT_DIR}/dvd-remaster/autoinst.xml" "${PROJECT_DIR}/dvd-remaster/instsys-overlay/etc/imagineos/autoinst.xml"
cp "${PROJECT_DIR}/dvd-remaster/branding-overlay.tar.gz" "${PROJECT_DIR}/dvd-remaster/instsys-overlay/etc/imagineos/branding-overlay.tar.gz"

# Patch YaST2 Lan.rb in inst-sys overlay so offline installs never stall 45s & pop up "No network running" at 86%
LAN_SRC_MNT="$(mktemp -d)"
LAN_SQ_MNT="$(mktemp -d)"
sudo mount -o loop,ro "$SOURCE_ISO" "$LAN_SRC_MNT"
sudo mount -o loop,ro "${LAN_SRC_MNT}/boot/x86_64/root" "$LAN_SQ_MNT"
mkdir -p "${PROJECT_DIR}/dvd-remaster/instsys-overlay/usr/share/YaST2/modules"
cp "${LAN_SQ_MNT}/usr/share/YaST2/modules/Lan.rb" "${PROJECT_DIR}/dvd-remaster/instsys-overlay/usr/share/YaST2/modules/Lan.rb"
sudo umount "$LAN_SQ_MNT" "$LAN_SRC_MNT"
rmdir "$LAN_SQ_MNT" "$LAN_SRC_MNT"
python3 - "${PROJECT_DIR}/dvd-remaster/instsys-overlay/usr/share/YaST2/modules/Lan.rb" <<'PYLAN'
import sys
p = sys.argv[1]
t = open(p).read()
old = "    def ensure_network_running\n"
new = "    def ensure_network_running\n      return true\n"
assert old in t, "ensure_network_running not found in Lan.rb"
open(p, "w").write(t.replace(old, new, 1))
print("[*] Patched inst-sys Lan.rb to skip offline No network running popup")
PYLAN

# 2. Build initrd overlay:
#    - /autoinst.xml (so autoyast=file:///etc/imagineos/autoinst.xml works on DVD, USB, Ventoy, PXE)
#    - /imagineos-payload/branding-overlay.tar.gz (for installed system)
#    - Custom Plymouth graphical theme + os-release + scripts/plymouth_setup (eliminates green tribar!)
INITRD_OVERLAY="${PROJECT_DIR}/dvd-remaster/initrd-overlay"
rm -rf "$INITRD_OVERLAY"
mkdir -p "${INITRD_OVERLAY}/imagineos-payload" \
         "${INITRD_OVERLAY}/etc/plymouth" \
         "${INITRD_OVERLAY}/etc/imagineos-plymouth" \
         "${INITRD_OVERLAY}/scripts"

mkdir -p "${INITRD_OVERLAY}/etc/imagineos"
cp "${PROJECT_DIR}/dvd-remaster/autoinst.xml" "${INITRD_OVERLAY}/autoinst.xml"
cp "${PROJECT_DIR}/dvd-remaster/autoinst.xml" "${INITRD_OVERLAY}/etc/imagineos/autoinst.xml"
cp "${PROJECT_DIR}/dvd-remaster/branding-overlay.tar.gz" "${INITRD_OVERLAY}/imagineos-payload/branding-overlay.tar.gz"

# Early-boot Plymouth theme & os-release (replaces green tribar + "openSUSE Tumbleweed-Slowroll")
cp -a "${PROJECT_DIR}/dvd-remaster/initrd-plymouth/." "${INITRD_OVERLAY}/etc/imagineos-plymouth/"
cp "${PROJECT_DIR}/dvd-remaster/initrd-plymouth/os-release" "${INITRD_OVERLAY}/etc/os-release"
cat <<PLY_CONF_EOF > "${INITRD_OVERLAY}/etc/plymouth/plymouthd.conf"
[Daemon]
Theme=${DISTRO_ID}
ShowDelay=0
DeviceTimeout=8
PLY_CONF_EOF

cat <<'PLY_SETUP_EOF' > "${INITRD_OVERLAY}/scripts/plymouth_setup"
#! /bin/bash

exec 2>&1

# Force ImagineOS dark-purple Linux console palette on tty1 (replaces ANSI green with purple!)
if [ -w /dev/tty1 ]; then
    printf '\033]P01e1e2e\033]P2b4befe\033]P7cdd6f4\033]PAcba6f7\033]PFcdd6f4' > /dev/tty1 2>/dev/null || true
fi

# Overlay custom branding & Plymouth theme over read-only initrd 01_usr mounts (resolve symlinks)
OSREL_TARGET="$(readlink -f /usr/lib/os-release 2>/dev/null || echo /usr/lib/os-release)"
THEMES_TARGET="$(readlink -f /usr/share/plymouth/themes 2>/dev/null || echo /usr/share/plymouth/themes)"
if [ -f /etc/imagineos-plymouth/os-release ] && [ -f "$OSREL_TARGET" ]; then
    mount --bind /etc/imagineos-plymouth/os-release "$OSREL_TARGET" 2>/dev/null || true
fi
if [ -d /etc/imagineos-plymouth/themes ] && [ -d "$THEMES_TARGET" ]; then
    mount --bind /etc/imagineos-plymouth/themes "$THEMES_TARGET" 2>/dev/null || true
fi
TEXTSO_TARGET="$(readlink -f /usr/lib64/plymouth/text.so 2>/dev/null || echo /usr/lib64/plymouth/text.so)"
if [ -f /etc/imagineos-plymouth/text.so ] && [ -f "$TEXTSO_TARGET" ]; then
    mount --bind /etc/imagineos-plymouth/text.so "$TEXTSO_TARGET" 2>/dev/null || true
fi

if [ -x /usr/sbin/plymouthd ] || [ -x usr/sbin/plymouthd ]; then
    mkdir -p --mode 755 /run/plymouth
    plymouthd --attach-to-session --tty=tty1 --pid-file /run/plymouth/pid
    plymouth show-splash
fi
PLY_SETUP_EOF
chmod +x "${INITRD_OVERLAY}/scripts/plymouth_setup"

# 3. Build ISO filesystem overlay (UEFI GRUB2 theme+fonts, patched grub.cfg, isolinux.cfg, offline extras)
ISO_OVERLAY="${PROJECT_DIR}/dvd-remaster/iso-root"
rm -rf "$ISO_OVERLAY"
mkdir -p "${ISO_OVERLAY}/EFI/BOOT" \
         "${ISO_OVERLAY}/boot/x86_64/grub2-efi/themes/${DISTRO_ID}" \
         "${ISO_OVERLAY}/boot/x86_64/grub2-efi/themes/openSUSE" \
         "${ISO_OVERLAY}/boot/x86_64/loader" \
         "${ISO_OVERLAY}/imagineos-extras"

cp "${PROJECT_DIR}/dvd-remaster/autoinst.xml" "${ISO_OVERLAY}/autoinst.xml"
cp "${PROJECT_DIR}/cache/rpms/euro-office.rpm" "${ISO_OVERLAY}/imagineos-extras/euro-office.rpm"
cp "${PROJECT_DIR}/cache/helium-linux.tar.xz" "${ISO_OVERLAY}/imagineos-extras/helium-linux.tar.xz"
if [[ -s "${PROJECT_DIR}/cache/davinci-resolve.flatpak" ]]; then
    cp "${PROJECT_DIR}/cache/davinci-resolve.flatpak" "${ISO_OVERLAY}/imagineos-extras/davinci-resolve.flatpak"
fi
if [[ -s "${PROJECT_DIR}/cache/bentopdf-dist.zip" ]]; then
    cp "${PROJECT_DIR}/cache/bentopdf-dist.zip" "${ISO_OVERLAY}/imagineos-extras/bentopdf-dist.zip"
fi
if [[ -s "${PROJECT_DIR}/cache/artcraft-launcher.AppImage" ]]; then
    cp "${PROJECT_DIR}/cache/artcraft-launcher.AppImage" "${ISO_OVERLAY}/imagineos-extras/artcraft-launcher.AppImage"
fi
if [[ -s "${PROJECT_DIR}/cache/am-gui.AppImage" ]]; then
    cp "${PROJECT_DIR}/cache/am-gui.AppImage" "${ISO_OVERLAY}/imagineos-extras/am-gui.AppImage"
fi
if [[ -s "${PROJECT_DIR}/cache/am-cli.tar.gz" ]]; then
    cp "${PROJECT_DIR}/cache/am-cli.tar.gz" "${ISO_OVERLAY}/imagineos-extras/am-cli.tar.gz"
fi
if [[ -s "${PROJECT_DIR}/cache/rpms/rttx.rpm" ]]; then
    cp "${PROJECT_DIR}/cache/rpms/rttx.rpm" "${ISO_OVERLAY}/imagineos-extras/rttx.rpm"
fi
if [[ -s "${PROJECT_DIR}/cache/rpms/rustdesk-suse.rpm" ]]; then
    cp "${PROJECT_DIR}/cache/rpms/rustdesk-suse.rpm" "${ISO_OVERLAY}/imagineos-extras/rustdesk-suse.rpm"
fi
if [[ -d "${PROJECT_DIR}/cache/extensions" ]]; then
    cp -a "${PROJECT_DIR}/cache/extensions" "${ISO_OVERLAY}/imagineos-extras/extensions"
fi

cp -a "${PROJECT_DIR}/kiwi-desc/root/boot/grub2/themes/${DISTRO_ID}/." \
      "${ISO_OVERLAY}/boot/x86_64/grub2-efi/themes/${DISTRO_ID}/"
cp -a "${PROJECT_DIR}/kiwi-desc/root/boot/grub2/themes/${DISTRO_ID}/." \
      "${ISO_OVERLAY}/boot/x86_64/grub2-efi/themes/openSUSE/"

cp "${PROJECT_DIR}/kiwi-desc/root/boot/x86_64/loader/back.jpg" "${ISO_OVERLAY}/boot/x86_64/loader/back.jpg"
cp "${PROJECT_DIR}/kiwi-desc/root/boot/x86_64/loader/welcome.jpg" "${ISO_OVERLAY}/boot/x86_64/loader/welcome.jpg"

xorriso -osirrox on -indev "$SOURCE_ISO" \
    -extract /EFI/BOOT/grub.cfg "${ISO_OVERLAY}/EFI/BOOT/grub.cfg" \
    -extract /boot/x86_64/loader/isolinux.cfg "${ISO_OVERLAY}/boot/x86_64/loader/isolinux.cfg" \
    2>/dev/null || true
chmod u+w "${ISO_OVERLAY}/EFI/BOOT/grub.cfg" "${ISO_OVERLAY}/boot/x86_64/loader/isolinux.cfg" 2>/dev/null || true

if [[ -f "${ISO_OVERLAY}/EFI/BOOT/grub.cfg" ]]; then
    python3 - "${ISO_OVERLAY}/EFI/BOOT/grub.cfg" "$DISTRO_NAME" "$DISTRO_ID" "$KERNEL_VT_ARGS" "$DISTRO_VERSION" <<'PYEOF'
import sys, re
path, distro_name, distro_id, vt_args, distro_ver = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
text = open(path).read()

text = text.replace("$prefix/themes/openSUSE/", f"$prefix/themes/{distro_id}/")
for old in ("openSUSE-Slowroll", "openSUSE Slowroll", "openSUSE Tumbleweed", "openSUSE"):
    text = text.replace(old, distro_name)

def patch_install_entry(m):
    block = m.group(0)
    if "autoyast=" not in block:
        block = block.replace("splash=silent", "splash=silent autoyast=file:///etc/imagineos/autoinst.xml self_update=0 insecure=1 ptoptions=+rdinit", 1)
    return block

text = re.sub(
    r"menuentry\s+'Installation'[^}]*\}",
    patch_install_entry,
    text,
    count=1,
    flags=re.S,
)
text = text.replace("menuentry 'Installation'", f"menuentry 'Install {distro_name} {distro_ver}'", 1)
# Apply ImagineOS purple VT console palette to all kernel boot lines
text = text.replace("splash=silent", f"splash=silent quiet loglevel=0 systemd.show_status=false rd.udev.log_level=3 vt.global_cursor_default=0 {vt_args}")
open(path, "w").write(text)
PYEOF
fi

if [[ -f "${ISO_OVERLAY}/boot/x86_64/loader/isolinux.cfg" ]]; then
    python3 - "${ISO_OVERLAY}/boot/x86_64/loader/isolinux.cfg" "$DISTRO_NAME" "$KERNEL_VT_ARGS" <<'PYEOF'
import sys, re
path, distro_name, vt_args = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path).read()

for old in ("openSUSE-Slowroll", "openSUSE Slowroll", "openSUSE Tumbleweed", "openSUSE"):
    text = text.replace(old, distro_name)

def patch_linux_label(m):
    block = m.group(0)
    if "autoyast=" not in block:
        block = block.replace("splash=silent", "splash=silent autoyast=file:///etc/imagineos/autoinst.xml self_update=0 insecure=1 ptoptions=+rdinit", 1)
    return block

text = re.sub(
    r"(^label\s+linux\b.*?)(?=^\s*#|\Z)",
    patch_linux_label,
    text,
    count=1,
    flags=re.M | re.S,
)
text = text.replace("splash=silent", f"splash=silent quiet loglevel=0 systemd.show_status=false rd.udev.log_level=3 vt.global_cursor_default=0 {vt_args}")
open(path, "w").write(text)
PYEOF
fi

# Collect local offline add-on RPMs built by build-local-repo.sh
shopt -s nullglob
LOCAL_REPO_SRC="${PROJECT_DIR}/cache/$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo local-repo-immutable || echo local-repo)"
LOCAL_RPMS=("${LOCAL_REPO_SRC}"/*.rpm)
shopt -u nullglob

if [[ ${#LOCAL_RPMS[@]} -eq 0 ]]; then
    echo "[!] No local add-on RPMs found in ${PROJECT_DIR}/cache/local-repo/" >&2
    exit 1
fi

VOL_ID="$(echo "$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo "${DISTRO_ID^^}_IMM_DVD" || echo "${DISTRO_ID^^}_DVD")" | cut -c 1-30)"

echo "=================================================================="
echo "   Building Offline-First Remastered DVD ISO via mksusecd         "
echo "=================================================================="
echo "Source ISO: ${SOURCE_ISO}"
echo "Output ISO: ${OUTPUT_ISO}"
echo "Distro:     ${DISTRO_NAME} ${DISTRO_VERSION}"
echo "Local RPMs: ${#LOCAL_RPMS[@]} embedded in /addons/${DISTRO_ID}-local"
echo "Volume ID:  ${VOL_ID}"
echo ""

run_timed "Build remastered DVD ISO (mksusecd)" sudo mksusecd --create "$OUTPUT_ISO" \
    --initrd "$INITRD_OVERLAY" \
    --initrd-config "Product=${DISTRO_NAME} ${DISTRO_VERSION}" \
    --initrd-config "InstsysComplain=0" \
    --initrd-config "Insecure=1" \
    --defaultrepo "cd:/,hd:/" \
    --instsys "${PROJECT_DIR}/dvd-remaster/instsys-overlay" \
    --addon-name "${DISTRO_NAME} Local Packages" \
    --addon-alias "${DISTRO_ID}-local" \
    --addon-prio 60 \
    --addon "${LOCAL_RPMS[@]}" \
    --volume "$VOL_ID" \
    --application "${DISTRO_NAME} ${DISTRO_VERSION}" \
    --vendor "${DISTRO_VENDOR}" \
    --preparer "${DISTRO_VENDOR}" \
    -- \
    "$SOURCE_ISO" \
    "$ISO_OVERLAY"

sudo chown "$(id -un):$(id -gn)" "$OUTPUT_ISO"
print_build_summary "${DISTRO_NAME} ${DISTRO_VERSION} DVD" "$OUTPUT_ISO"
