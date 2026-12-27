#!/usr/bin/env bash
# ==============================================================================
# ImagineOS ARM64 (aarch64) KIWI-NG Description Generator
# Supports:
#   - Profile "uefi-live": Bootable UEFI Live ISO + Calamares (RPi 4/5, ARM64 VMs, M1-M4 VMs)
#   - Profile "rootfs":    Compressed rootfs tarball (.tar.xz) for Depthcharge ARM Chromebooks
#   - IMAGINEOS_IMMUTABLE=0 (Rolling Tumbleweed ARM64) or 1 (Immutable Atomic Btrfs)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
source "${SCRIPT_DIR}/distro-arm64.conf"

KIWI_ARM_DIR="${SCRIPT_DIR}/kiwi-desc"
OVERLAY_ARM="${KIWI_ARM_DIR}/root"
mkdir -p "${KIWI_ARM_DIR}"

echo "[*] Generating base ImagineOS branding overlay..."
"${PROJECT_DIR}/generate-branding.sh" >/dev/null

echo "[*] Syncing branding overlay into ARM64 KIWI tree..."
rm -rf "${OVERLAY_ARM}"
cp -a "${PROJECT_DIR}/kiwi-desc/root" "${OVERLAY_ARM}"

# Stage native aarch64 extras into overlay /tmp/imagineos-extras-arm64 (installed by config.sh, then cleaned)
mkdir -p "${OVERLAY_ARM}/tmp/imagineos-extras-arm64"
cp -f "${PROJECT_DIR}/cache/arm64/"* "${OVERLAY_ARM}/tmp/imagineos-extras-arm64/"
cp -f "${PROJECT_DIR}/cache/bentopdf-dist.zip" "${OVERLAY_ARM}/tmp/imagineos-extras-arm64/"
cp -f "${PROJECT_DIR}/cache/am-cli.tar.gz" "${OVERLAY_ARM}/tmp/imagineos-extras-arm64/"

# 1. Replace x86_64 Slowroll repos with openSUSE Tumbleweed aarch64 + Packman Essentials aarch64 + ImagineOS repo
rm -f "${OVERLAY_ARM}/etc/zypp/repos.d/"*.repo
mkdir -p "${OVERLAY_ARM}/etc/zypp/repos.d"
cat <<'ARM_REPOS_EOF' > "${OVERLAY_ARM}/etc/zypp/repos.d/imagineos-arm64.repo"
[imagineos]
name=ImagineOS Official Repository (noarch & aarch64)
enabled=1
autorefresh=1
baseurl=https://rinkydinkyproject.github.io/imagineos-repo/
gpgcheck=1
gpgkey=file:///etc/pki/imagineos-gpg/imagineos-release.key
priority=75

[tumbleweed-oss]
name=openSUSE Tumbleweed ARM64 OSS
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/
gpgcheck=1
priority=99

[tumbleweed-non-oss]
name=openSUSE Tumbleweed ARM64 Non-OSS
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/ports/aarch64/tumbleweed/repo/non-oss/
gpgcheck=1
priority=99

[tumbleweed-update]
name=openSUSE Tumbleweed ARM64 Update
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/ports/aarch64/update/tumbleweed/
gpgcheck=1
priority=90

[packman-essentials]
name=Packman Essentials (openSUSE Tumbleweed aarch64)
enabled=1
autorefresh=1
baseurl=https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Tumbleweed/Essentials/
gpgcheck=1
priority=90

[games-tools]
name=openSUSE Games Tools (Tumbleweed aarch64)
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/repositories/games:/tools/openSUSE_Tumbleweed/
gpgcheck=1
priority=105
ARM_REPOS_EOF

# 2. LibreWolf native aarch64 Flatpak smart launcher (1:1 parity with x86_64 default browser)
cat <<'LW_ARM_EOF' > "${OVERLAY_ARM}/usr/bin/librewolf"
#!/usr/bin/env bash
if flatpak info io.gitlab.librewolf-community >/dev/null 2>&1; then
    exec flatpak run io.gitlab.librewolf-community "$@"
fi
exec konsole --title "Installing LibreWolf (ARM64)" -e bash -c '
    echo "Installing LibreWolf (aarch64) from Flathub..."
    flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
    if flatpak install --user -y flathub io.gitlab.librewolf-community; then
        nohup flatpak run io.gitlab.librewolf-community "$@" >/dev/null 2>&1 &
        sleep 1
    else
        echo "Could not install LibreWolf right now. Check your internet connection."
        read -rp "Press Enter to close..."
    fi
' _ "$@"
LW_ARM_EOF
chmod +x "${OVERLAY_ARM}/usr/bin/librewolf"

cat <<'LW_DESK_EOF' > "${OVERLAY_ARM}/usr/share/applications/librewolf.desktop"
[Desktop Entry]
Type=Application
Name=LibreWolf
GenericName=Web Browser
Comment=Privacy-focused Firefox fork (ARM64)
Exec=/usr/bin/librewolf %u
Icon=io.gitlab.librewolf-community
Terminal=false
Categories=Network;WebBrowser;
MimeType=text/html;text/xml;application/xhtml+xml;x-scheme-handler/http;x-scheme-handler/https;
StartupNotify=true
LW_DESK_EOF

# Add LibreWolf aarch64 Flatpak into imagineos-setup-flatpaks.sh so it auto-installs on ARM64
sed -i '/io.github.hkdb.Aerion/a flatpak info --system io.gitlab.librewolf-community >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub io.gitlab.librewolf-community || true' \
    "${OVERLAY_ARM}/usr/sbin/imagineos-setup-flatpaks.sh"

# 3. Optional Box64 / FEX-Emu x86_64 Emulation Manager (imagineos-x86-emu)
cat <<'EMU_EOF' > "${OVERLAY_ARM}/usr/bin/imagineos-x86-emu"
#!/usr/bin/env bash
# Toggle x86_64 userspace emulation on ImagineOS ARM64 (Box64 or FEX-Emu)
set -euo pipefail

BINFMT_SRC="/usr/share/imagineos/binfmt"
BINFMT_DST="/etc/binfmt.d"

usage() {
    cat <<'HELP'
ImagineOS ARM64 x86_64 Emulation Manager (Box64 & FEX-Emu)

Usage:
  imagineos-x86-emu status        Show installed & active x86_64 emulator
  imagineos-x86-emu enable box64  Enable Box64 binfmt_misc for transparent x86_64 execution
  imagineos-x86-emu enable fex    Enable FEX-Emu binfmt_misc (and guide RootFS download)
  imagineos-x86-emu fex-rootfs    Download/update the official FEX-Emu x86_64 RootFS image
  imagineos-x86-emu disable       Disable automatic binfmt_misc registration
HELP
}

require_root() {
    if [[ $EUID -ne 0 ]]; then
        exec sudo "$0" "$@"
    fi
}

cmd="${1:-status}"
case "$cmd" in
    status)
        echo "=== ImagineOS ARM64 x86_64 Emulation Status ==="
        command -v box64 >/dev/null 2>&1 && echo "  Box64:   installed ($(box64 --version 2>/dev/null | head -n1))" || echo "  Box64:   not installed (run: imos install box64)"
        command -v FEXInterpreter >/dev/null 2>&1 && echo "  FEX-Emu: installed ($(FEXInterpreter --version 2>/dev/null | head -n1))" || echo "  FEX-Emu: not installed (run: imos install fex-emu)"
        active="none"
        [[ -f "${BINFMT_DST}/imagineos-box64.conf" ]] && active="box64"
        [[ -f "${BINFMT_DST}/imagineos-fex.conf" ]] && active="fex-emu"
        echo "  Active binfmt_misc handler: ${active}"
        ;;
    enable)
        mode="${2:-}"
        require_root "$@"
        mkdir -p "$BINFMT_DST"
        rm -f "${BINFMT_DST}/imagineos-box64.conf" "${BINFMT_DST}/imagineos-fex.conf"
        case "$mode" in
            box64)
                if ! command -v box64 >/dev/null 2>&1; then
                    echo "[!] box64 is not installed. Run: imos install box64" >&2
                    exit 1
                fi
                if [[ -f "${BINFMT_SRC}/box64.conf" ]]; then
                    cp "${BINFMT_SRC}/box64.conf" "${BINFMT_DST}/imagineos-box64.conf"
                else
                    echo ':x86_64:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x3e\x00:\xff\xff\xff\xff\xff\xfe\xfe\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/usr/bin/box64:OCF' > "${BINFMT_DST}/imagineos-box64.conf"
                fi
                systemctl restart systemd-binfmt.service 2>/dev/null || true
                echo "[+] Box64 binfmt_misc enabled! You can now run x86_64 Linux binaries natively."
                ;;
            fex|fex-emu)
                if ! command -v FEXInterpreter >/dev/null 2>&1; then
                    echo "[!] fex-emu is not installed. Run: imos install fex-emu" >&2
                    exit 1
                fi
                cat "${BINFMT_SRC}"/FEX-*.conf > "${BINFMT_DST}/imagineos-fex.conf" 2>/dev/null || true
                systemctl restart systemd-binfmt.service 2>/dev/null || true
                echo "[+] FEX-Emu binfmt_misc enabled!"
                echo "    Next (as your normal user), run: imagineos-x86-emu fex-rootfs"
                ;;
            *)
                usage; exit 1 ;;
        esac
        ;;
    fex-rootfs)
        if ! command -v FEXRootFSFetcher >/dev/null 2>&1; then
            echo "[!] FEXRootFSFetcher not found. Install fex-emu first." >&2
            exit 1
        fi
        exec FEXRootFSFetcher
        ;;
    disable)
        require_root "$@"
        rm -f "${BINFMT_DST}/imagineos-box64.conf" "${BINFMT_DST}/imagineos-fex.conf"
        systemctl restart systemd-binfmt.service 2>/dev/null || true
        echo "[+] Disabled automatic x86_64 binfmt_misc emulation."
        ;;
    *)
        usage ;;
esac
EMU_EOF
chmod +x "${OVERLAY_ARM}/usr/bin/imagineos-x86-emu"

# 4. Low-RAM friendly ZRAM defaults for 4 GB ARM Chromebooks (100% RAM zstd ZRAM up to 8 GiB)
mkdir -p "${OVERLAY_ARM}/etc/systemd"
cat <<'ZRAM_ARM_EOF' > "${OVERLAY_ARM}/etc/systemd/zram-generator.conf"
[zram0]
zram-size = min(ram, 8192)
compression-algorithm = zstd
swap-priority = 100
ZRAM_ARM_EOF

# 5. First-boot rootfs auto-grow service (used on Depthcharge Chromebook raw .img.xz images)
cat <<'GROW_EOF' > "${OVERLAY_ARM}/usr/sbin/imagineos-growroot.sh"
#!/usr/bin/env bash
set -euo pipefail
ROOT_SRC="$(findmnt -n -o SOURCE / | sed 's/\[.*\]//')"
[[ -b "$ROOT_SRC" ]] || exit 0
DISK="/dev/$(lsblk -no PKNAME "$ROOT_SRC" | head -n1)"
PARTNUM="$(lsblk -no PARTN "$ROOT_SRC" | head -n1)"
[[ -b "$DISK" && -n "$PARTNUM" ]] || exit 0
sgdisk -e "$DISK" >/dev/null 2>&1 || true
parted -s "$DISK" resizepart "$PARTNUM" 100% >/dev/null 2>&1 || true
partprobe "$DISK" >/dev/null 2>&1 || true
btrfs filesystem resize max / >/dev/null 2>&1 || true
systemctl disable imagineos-growroot.service >/dev/null 2>&1 || true
GROW_EOF
chmod +x "${OVERLAY_ARM}/usr/sbin/imagineos-growroot.sh"

cat <<'GROW_UNIT_EOF' > "${OVERLAY_ARM}/etc/systemd/system/imagineos-growroot.service"
[Unit]
Description=ImagineOS ARM64 First-Boot Root Partition Auto-Expand
ConditionPathExists=!/run/overlay/rootfsbase
ConditionPathExists=!/run/rootfsbase
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/sbin/imagineos-growroot.sh

[Install]
WantedBy=multi-user.target
GROW_UNIT_EOF

# 6. Helper to copy a booted USB/SD Chromebook image permanently onto internal eMMC
cat <<'EMMC_EOF' > "${OVERLAY_ARM}/usr/sbin/imagineos-install-to-emmc"
#!/usr/bin/env bash
# Safely install a running ImagineOS ARM64 Chromebook USB/SD system to internal eMMC
set -euo pipefail
if [[ $EUID -ne 0 ]]; then
    exec sudo "$0" "$@"
fi
ROOT_SRC="$(findmnt -n -o SOURCE / | sed 's/\[.*\]//')"
BOOT_DISK="/dev/$(lsblk -no PKNAME "$ROOT_SRC" | head -n1)"
echo "=== ImagineOS ARM64 Chromebook Internal eMMC Installer ==="
echo "Currently booted from: ${BOOT_DISK}"
echo ""
lsblk -d -o NAME,SIZE,MODEL,TRAN | grep -E "NAME|mmcblk|nvme" || true
echo ""
read -rp "Enter target internal device (e.g. /dev/mmcblk0) to ERASE and install ImagineOS onto: " TARGET
[[ -b "$TARGET" ]] || { echo "[!] ${TARGET} is not a valid block device."; exit 1; }
[[ "$TARGET" != "$BOOT_DISK" ]] || { echo "[!] Refusing to overwrite the currently booted disk (${BOOT_DISK})!"; exit 1; }
echo "WARNING: ALL DATA ON ${TARGET} WILL BE PERMANENTLY ERASED!"
read -rp "Type INSTALL to confirm: " CONFIRM
[[ "$CONFIRM" == "INSTALL" ]] || { echo "Aborted."; exit 1; }

# Determine exact used bytes of boot disk (partitions 1 + 2) or copy partitions cleanly
echo "[*] Cloning GPT layout + signed Depthcharge kernel partition..."
sgdisk --zap-all "$TARGET"
PART1_SIZE_MB=64
cgpt create "$TARGET"
cgpt add -i 1 -t kernel -b 8192 -s $((PART1_SIZE_MB * 2048)) -l Kernel -P 10 -T 5 -S 1 "$TARGET"
END_SEC="$(blockdev --getsz "$TARGET")"
ROOT_START=$((8192 + PART1_SIZE_MB * 2048))
ROOT_SECTORS=$((END_SEC - ROOT_START - 64))
cgpt add -i 2 -t data -b "$ROOT_START" -s "$ROOT_SECTORS" -l ImagineOS-Root "$TARGET"
partprobe "$TARGET"
sleep 2

P1="${TARGET}p1"
P2="${TARGET}p2"
[[ -b "$P1" ]] || { P1="${TARGET}1"; P2="${TARGET}2"; }

BOOT_P1="${BOOT_DISK}p1"
[[ -b "$BOOT_P1" ]] || BOOT_P1="${BOOT_DISK}1"
echo "[*] Copying signed ChromeOS Depthcharge kernel partition (${BOOT_P1} -> ${P1})..."
dd if="$BOOT_P1" of="$P1" bs=4M status=progress conv=fsync

echo "[*] Formatting ${P2} as Btrfs and syncing ImagineOS rootfs..."
mkfs.btrfs -f -L "ImagineOS-ARM64" "$P2"
MNT="$(mktemp -d /tmp/emmc-mnt.XXXXXX)"
mount -o compress=zstd:1 "$P2" "$MNT"
btrfs subvolume create "${MNT}/@"
btrfs subvolume create "${MNT}/@/home"
btrfs subvolume create "${MNT}/@/var"
umount "$MNT"

mount -o subvol=@,compress=zstd:1 "$P2" "$MNT"
rsync -aAXH --info=progress2 \
    --exclude='/dev/*' --exclude='/proc/*' --exclude='/sys/*' \
    --exclude='/tmp/*' --exclude='/run/*' --exclude='/mnt/*' \
    --exclude='/media/*' --exclude='/lost+found' \
    / "${MNT}/"
mkdir -p "${MNT}"/{dev,proc,sys,tmp,run,mnt,media}

NEW_UUID="$(blkid -s UUID -o value "$P2")"
cat <<FSTAB_EOF > "${MNT}/etc/fstab"
UUID=${NEW_UUID}  /      btrfs  subvol=@,compress=zstd:1,noatime  0 0
UUID=${NEW_UUID}  /home  btrfs  subvol=@/home,compress=zstd:1,noatime  0 0
UUID=${NEW_UUID}  /var   btrfs  subvol=@/var,compress=zstd:1,noatime  0 0
FSTAB_EOF

sync
umount "$MNT"
rmdir "$MNT"
echo "[+] ImagineOS ARM64 installed cleanly to ${TARGET}! Power off, remove USB/SD, and boot normally (Ctrl+D)."
EMMC_EOF
chmod +x "${OVERLAY_ARM}/usr/sbin/imagineos-install-to-emmc"

# 7. Generate KIWI config.xml (supports both uefi-live ISO and rootfs tarball profiles!)
KIWI_VER="$(python3 -c '
import sys, re
nums = re.findall(r"\d+", sys.argv[1])
while len(nums) < 3: nums.append("0")
print(".".join(str(int(n)) for n in nums[:3]))
' "$DISTRO_VERSION")"

IMM="${IMAGINEOS_IMMUTABLE:-0}"
if [[ "$IMM" == "1" ]]; then
    touch "${OVERLAY_ARM}/etc/imagineos-immutable"
fi
IMG_BASE="$([[ "$IMM" == "1" ]] && echo "${DISTRO_ID}-Immutable-ARM64" || echo "${DISTRO_ID}-ARM64")"
VOL_ID="$(echo "$([[ "$IMM" == "1" ]] && echo "IMAGINEOS_IMM_ARM64" || echo "IMAGINEOS_ARM64")" | cut -c 1-30)"

PATTERNS_XML=""
for p in "${ARM64_PATTERNS[@]}"; do
    PATTERNS_XML+="        <namedCollection name=\"${p}\"/>"$'\n'
done

ALL_PKGS=("${ARM64_PACKAGES[@]}")
if [[ "$IMM" == "1" ]]; then
    ALL_PKGS+=("${ARM64_IMMUTABLE_EXTRA_PACKAGES[@]}")
fi
PACKAGES_XML=""
for pkg in "${ALL_PKGS[@]}"; do
    PACKAGES_XML+="        <package name=\"${pkg}\"/>"$'\n'
done

xml_esc() {
    python3 -c 'import sys, xml.sax.saxutils as x; print(x.escape(sys.argv[1]))' "$1"
}
DISTRO_NAME_XML="$(xml_esc "$DISTRO_NAME")"
DISTRO_VENDOR_XML="$(xml_esc "$DISTRO_VENDOR")"
DISTRO_TAGLINE_XML="$(xml_esc "$DISTRO_TAGLINE")"

cat <<XML_EOF > "${KIWI_ARM_DIR}/config.xml"
<?xml version="1.0" encoding="utf-8"?>
<image schemaversion="7.4" name="${IMG_BASE}" displayname="${DISTRO_NAME_XML} ARM64 ${DISTRO_VERSION}">
    <description type="system">
        <author>${DISTRO_VENDOR_XML}</author>
        <contact>releases@imagineos.net</contact>
        <specification>${DISTRO_NAME_XML} ARM64 (aarch64) ${DISTRO_VERSION} — ${DISTRO_TAGLINE_XML}</specification>
    </description>

    <profiles>
        <profile name="uefi-live" description="Generic ARM64 UEFI Live Desktop + Calamares ISO"/>
        <profile name="rootfs" description="ARM64 RootFS Tarball for Depthcharge ARM Chromebooks &amp; SBCs"/>
    </profiles>

    <preferences profiles="uefi-live">
        <type image="iso" primary="true" flags="overlay" squashfscompression="zstd"
              firmware="uefi"
              kernelcmdline="splash=silent quiet security=${KERNEL_SECURITY} mitigations=auto ${KERNEL_VT_ARGS}"
              mediacheck="true"
              publisher="${DISTRO_VENDOR_XML}"
              volid="${VOL_ID}"/>
        <version>${KIWI_VER}</version>
        <packagemanager>zypper</packagemanager>
        <bootloader-theme>${DISTRO_ID}</bootloader-theme>
        <locale>en_US</locale>
        <keytable>us</keytable>
        <timezone>UTC</timezone>
        <rpm-check-signatures>false</rpm-check-signatures>
        <rpm-excludedocs>false</rpm-excludedocs>
    </preferences>

    <preferences profiles="rootfs">
        <type image="tbz" primary="true"/>
        <version>${KIWI_VER}</version>
        <packagemanager>zypper</packagemanager>
        <locale>en_US</locale>
        <keytable>us</keytable>
        <timezone>UTC</timezone>
        <rpm-check-signatures>false</rpm-check-signatures>
        <rpm-excludedocs>false</rpm-excludedocs>
    </preferences>

    <users>
        <user name="root" password="${LIVE_PASSWORD}" pwdformat="plain" home="/root" shell="/bin/bash"/>
        <user name="${LIVE_USER}" password="${LIVE_PASSWORD}" pwdformat="plain" home="/home/${LIVE_USER}" shell="/bin/bash" groups="wheel,video,audio,users,dialout"/>
    </users>

    <repository type="rpm-md" alias="imagineos" priority="75">
        <source path="${IMAGINEOS_REPO_URL}"/>
    </repository>
    <repository type="rpm-md" alias="tumbleweed-oss" priority="99">
        <source path="${ARM64_OSS_REPO}"/>
    </repository>
    <repository type="rpm-md" alias="tumbleweed-non-oss" priority="99">
        <source path="${ARM64_NONOSS_REPO}"/>
    </repository>
    <repository type="rpm-md" alias="tumbleweed-update" priority="90">
        <source path="${ARM64_UPDATE_REPO}"/>
    </repository>
    <repository type="rpm-md" alias="games-tools" priority="105">
        <source path="${ARM64_GAMES_TOOLS_REPO}"/>
    </repository>

    <packages type="image">
${PATTERNS_XML}${PACKAGES_XML}    </packages>

    <packages type="image" profiles="uefi-live">
        <package name="calamares"/>
        <package name="dracut-kiwi-live"/>
    </packages>

    <packages type="bootstrap">
        <package name="filesystem"/>
        <package name="glibc-locale"/>
        <package name="ca-certificates"/>
        <package name="ca-certificates-mozilla"/>
        <package name="openSUSE-release"/>
        <package name="zypper"/>
    </packages>
</image>
XML_EOF

# 8. Generate KIWI config.sh (runs inside the aarch64 image chroot)
cat <<'ARM_CFG_EOF' > "${KIWI_ARM_DIR}/config.sh"
#!/usr/bin/env bash
set -euxo pipefail

# 1. Install native aarch64 extras (Euro-Office, RustDesk, Helium, ArtCraft Launcher, AM-GUI, BentoPDF)
EXT="/tmp/imagineos-extras-arm64"
if [[ -s "${EXT}/euro-office-aarch64.rpm" ]]; then
    rpm -Uvh --nodeps --nosignature "${EXT}/euro-office-aarch64.rpm" || true
fi
if [[ -s "${EXT}/rustdesk-aarch64.rpm" ]]; then
    rpm -Uvh --nodeps --nosignature "${EXT}/rustdesk-aarch64.rpm" || true
fi
if [[ -s "${EXT}/helium-arm64.tar.xz" ]]; then
    mkdir -p /opt/helium
    tar -xJf "${EXT}/helium-arm64.tar.xz" --strip-components=1 -C /opt/helium
    ln -sfn /opt/helium/helium /usr/bin/helium 2>/dev/null || ln -sfn /opt/helium/chrome /usr/bin/helium 2>/dev/null || true
fi
if [[ -s "${EXT}/artcraft-launcher-aarch64.AppImage" ]]; then
    install -Dm0755 "${EXT}/artcraft-launcher-aarch64.AppImage" /opt/artcraft/artcraft-launcher.AppImage
fi
if [[ -s "${EXT}/am-gui-aarch64.AppImage" ]]; then
    install -Dm0755 "${EXT}/am-gui-aarch64.AppImage" /opt/am-gui/am-gui.AppImage
fi
if [[ -s "${EXT}/bentopdf-dist.zip" ]]; then
    mkdir -p /opt/bentopdf
    unzip -qo "${EXT}/bentopdf-dist.zip" -d /opt/bentopdf || true
fi
if [[ -s "${EXT}/am-cli.tar.gz" ]]; then
    mkdir -p /opt/am-cli
    tar -xzf "${EXT}/am-cli.tar.gz" --strip-components=1 -C /opt/am-cli || true
    [[ -f /opt/am-cli/APP-MANAGER ]] && install -Dm0755 /opt/am-cli/APP-MANAGER /usr/local/bin/am || true
fi
rm -rf "${EXT}"

# 2. Apply ImagineOS branding, Flatpak setup & desktop caches
if [[ -x /usr/sbin/imagineos-reapply-branding.sh ]]; then
    /usr/sbin/imagineos-reapply-branding.sh || true
fi
if [[ -x /usr/sbin/imagineos-setup-flatpaks.sh ]]; then
    /usr/sbin/imagineos-setup-flatpaks.sh || true
fi

# 3. Enable core services (match x86_64 security defaults: sshd, rustdesk & tailscaled stay off until user enables)
systemctl set-default graphical.target
systemctl enable NetworkManager.service firewalld.service systemd-resolved.service cockpit.socket ananicy-cpp.service imagineos-boot-optimizer.service imagineos-default-hostname.service imagineos-repo-refresh.timer 2>/dev/null || true
systemctl disable sshd.service rustdesk.service tailscaled.service 2>/dev/null || true
systemctl mask NetworkManager-wait-online.service 2>/dev/null || true

# 4. Refresh desktop & icon caches
update-desktop-database /usr/share/applications 2>/dev/null || true
gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true

# 5. Live user sudo & home permissions (removed post-install by Calamares shellprocess@cleanup_live)
echo "imagineos ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/live-user
chmod 440 /etc/sudoers.d/live-user
cp -a /etc/skel/. /home/imagineos/ 2>/dev/null || true
chown -R imagineos:users /home/imagineos 2>/dev/null || true

# 6. Ensure a portable Btrfs/MMC/USB initrd exists in /boot (needed by Depthcharge Chromebook FIT images!)
KVER="$(ls -1 /lib/modules 2>/dev/null | sort -V | tail -n1 || true)"
if [[ -n "$KVER" && ! -f "/boot/initrd-${KVER}" ]]; then
    echo "[*] Building portable ARM64 Chromebook/Btrfs initrd for ${KVER}..."
    dracut --force --no-hostonly \
        --add-drivers "btrfs mmc_block sdhci sdhci-pci sdhci-msm uas usb-storage xhci-hcd xhci-pci xhci-plat-hcd" \
        "/boot/initrd-${KVER}" "$KVER" || true
fi

exit 0
ARM_CFG_EOF
chmod +x "${KIWI_ARM_DIR}/config.sh"

echo "[+] ImagineOS ARM64 KIWI description generated in ${KIWI_ARM_DIR} (Immutable=${IMM})"
