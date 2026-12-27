#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${PROJECT_DIR}/distro.conf"

KIWI_DIR="${PROJECT_DIR}/kiwi-desc"
mkdir -p "$KIWI_DIR"

VOL_ID="$(echo "$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo "${DISTRO_ID^^}_IMM_LIVE" || echo "${DISTRO_ID^^}_LIVE")" | cut -c 1-30)"
# Ensure semantic X.Y.Z version required by KIWI schema
KIWI_VER="$(python3 -c '
import sys, re
v = sys.argv[1]
nums = re.findall(r"\d+", v)
while len(nums) < 3:
    nums.append("0")
print(".".join(str(int(n)) for n in nums[:3]))
' "$DISTRO_VERSION")"

PATTERNS_XML=""
for p in "${DISTRO_PATTERNS[@]}"; do
    PATTERNS_XML+="        <namedCollection name=\"${p}\"/>"$'\n'
done

PACKAGES_XML=""
for pkg in "${DISTRO_PACKAGES[@]}"; do
    PACKAGES_XML+="        <package name=\"${pkg}\"/>"$'\n'
done

LOCK_LIST="${DISTRO_REMOVE_AND_LOCK[*]}"
xml_esc() {
    python3 -c 'import sys, xml.sax.saxutils as x; print(x.escape(sys.argv[1]))' "$1"
}
DISTRO_NAME_XML="$(xml_esc "$DISTRO_NAME")"
DISTRO_VENDOR_XML="$(xml_esc "$DISTRO_VENDOR")"
DISTRO_TAGLINE_XML="$(xml_esc "$DISTRO_TAGLINE")"


# Generic Self-Healing build-time check: run an isolated non-root zypper --root dry-run
# against the exact KIWI repositories & package list from distro.conf. If upstream
# slowroll-update (priority 80) currently has ANY mid-sync dependency lag ("nothing provides" /
# solver Problem), demote slowroll-update to priority 100 (below slowroll-oss 99) during this
# KIWI build ONLY. config.sh still restores slowroll-update to priority 80 with ZERO locks on
# installed systems!
KIWI_SLOWROLL_UPDATE_PRIO="80"
PROBE_ROOT="$(mktemp -d /tmp/kiwi-selfheal-XXXXXX)"
mkdir -p "${PROBE_ROOT}/etc/zypp/repos.d"
cat <<PROBE_REPOS > "${PROBE_ROOT}/etc/zypp/repos.d/probe.repo"
[imagineos]
enabled=1
autorefresh=1
baseurl=https://rinkydinkyproject.github.io/imagineos-repo/
gpgcheck=0
priority=75

[slowroll-oss]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/slowroll/repo/oss/
gpgcheck=0
priority=99

[slowroll-non-oss]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/slowroll/repo/non-oss/
gpgcheck=0
priority=99

[slowroll-update]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/update/slowroll/repo/oss/
gpgcheck=0
priority=80

[openh264]
enabled=1
autorefresh=1
baseurl=https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/
gpgcheck=0
priority=90

[games-tools]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/
gpgcheck=0
priority=105

[games]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/repositories/games/openSUSE_Slowroll/
gpgcheck=0
priority=105

[emulators]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/repositories/Emulators/openSUSE_Slowroll/
gpgcheck=0
priority=105

[multimedia-apps]
enabled=1
autorefresh=1
baseurl=https://download.opensuse.org/repositories/multimedia:/apps/openSUSE_Slowroll/
gpgcheck=0
priority=105

[librewolf]
enabled=1
autorefresh=1
baseurl=https://rpm.librewolf.net/
gpgcheck=0
priority=105
PROBE_REPOS

PROBE_TARGETS=()
for p in "${DISTRO_PATTERNS[@]}"; do
    PROBE_TARGETS+=("pattern:${p}")
done
PROBE_TARGETS+=("${DISTRO_PACKAGES[@]}" "calamares" "dracut-kiwi-live")

if zypper --root "$PROBE_ROOT" --non-interactive --no-gpg-checks refresh >/dev/null 2>&1; then
    PROBE_OUT="$(zypper --root "$PROBE_ROOT" --non-interactive --no-gpg-checks install --dry-run --no-recommends "${PROBE_TARGETS[@]}" 2>&1 || true)"
    if echo "$PROBE_OUT" | grep -Eqi "(nothing provides|cannot be provided|Problem:)"; then
        echo "[Self-Heal] Upstream Slowroll mid-sync detected in KIWI solver probe:"
        echo "$PROBE_OUT" | grep -Ei "(Problem:|nothing provides|cannot be provided)" | head -n 8
        echo "[Self-Heal] Demoting KIWI build-time slowroll-update priority 80 -> 100 (installed OS remains 80, unpinned)."
        KIWI_SLOWROLL_UPDATE_PRIO="100"
    fi
fi
rm -rf "$PROBE_ROOT"


cat <<XML_EOF > "${KIWI_DIR}/config.xml"
<?xml version="1.0" encoding="utf-8"?>
<image schemaversion="7.4" name="${DISTRO_ID}-Live" displayname="${DISTRO_NAME_XML} ${DISTRO_VERSION}">
    <description type="system">
        <author>${DISTRO_VENDOR_XML}</author>
        <contact>builder@localhost</contact>
        <specification>${DISTRO_NAME_XML} ${DISTRO_VERSION} — ${DISTRO_TAGLINE_XML} (Live + Calamares Installer)</specification>
    </description>

    <preferences>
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
        <rpm-excludedocs>true</rpm-excludedocs>
        <rpm-check-signatures>false</rpm-check-signatures>
    </preferences>

    <users>
        <user password="\$6\$rounds=65536\$saltsalt\$3vP5.k/O.I2U7/X.W5s2O1g9.p6V3U4e/i7h1N1a8A2z9m0B6d/0k6K2w5J8p/A4T.m8Y2Z1"
              home="/root" name="root" groups="root"/>
        <user password="${LIVE_PASSWORD:-imagineos}" pwdformat="plain" home="/home/${LIVE_USER}" name="${LIVE_USER}"
              groups="users,wheel,video,audio" realname="${LIVE_USER_REALNAME}"/>
    </users>

    <!-- 0. Official ImagineOS Repository (Priority 75) -->
    <repository type="rpm-md" alias="imagineos" imageinclude="true" priority="75">
        <source path="https://rinkydinkyproject.github.io/imagineos-repo/"/>
    </repository>

    <!-- 1. Official openSUSE Slowroll Repositories -->
    <repository type="rpm-md" alias="slowroll-oss" imageinclude="true" priority="99">
        <source path="https://download.opensuse.org/slowroll/repo/oss/"/>
    </repository>
    <repository type="rpm-md" alias="slowroll-non-oss" imageinclude="true" priority="99">
        <source path="https://download.opensuse.org/slowroll/repo/non-oss/"/>
    </repository>
    <repository type="rpm-md" alias="slowroll-update" imageinclude="true" priority="${KIWI_SLOWROLL_UPDATE_PRIO}">
        <source path="https://download.opensuse.org/update/slowroll/repo/oss/"/>
    </repository>

    <!-- 2. Packman Essentials intentionally excluded from ISO image (offered on-demand via first-boot Media Codecs prompt) -->

    <!-- 3. OpenH264 (90) & Slowroll Community/OBS Repos (105 so core Slowroll libraries always take precedence) -->
    <repository type="rpm-md" alias="openh264" imageinclude="true" priority="90">
        <source path="https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/"/>
    </repository>
    <repository type="rpm-md" alias="games-tools" imageinclude="true" priority="105">
        <source path="https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/"/>
    </repository>
    <repository type="rpm-md" alias="games" imageinclude="true" priority="105">
        <source path="https://download.opensuse.org/repositories/games/openSUSE_Slowroll/"/>
    </repository>
    <repository type="rpm-md" alias="emulators" imageinclude="true" priority="105">
        <source path="https://download.opensuse.org/repositories/Emulators/openSUSE_Slowroll/"/>
    </repository>
    <repository type="rpm-md" alias="multimedia-apps" imageinclude="true" priority="105">
        <source path="https://download.opensuse.org/repositories/multimedia:/apps/openSUSE_Slowroll/"/>
    </repository>

    <!-- 4. LibreWolf Official RPM Repo -->
    <repository type="rpm-md" alias="librewolf" imageinclude="true" priority="105">
        <source path="https://rpm.librewolf.net/"/>
    </repository>

    <packages type="image" patternType="onlyRequired">
        <!-- Base Live System, Kernel, Bootloader, Filesystems & Calamares Runtime -->
        <package name="kernel-default"/>
        <package name="kernel-firmware-all"/>
        <package name="dracut"/>
        <package name="dracut-kiwi-live"/>
        <package name="grub2"/>
        <package name="grub2-x86_64-efi" arch="x86_64"/>
        <package name="grub2-i386-pc"/>
        <package name="shim" arch="x86_64"/>
        <package name="syslinux"/>
        <package name="zypper"/>
        <package name="openSUSE-release"/>
        <package name="systemd"/>
        <package name="NetworkManager"/>
        <package name="sudo"/>
        <package name="shadow"/>
        <package name="polkit"/>
        <package name="plymouth"/>
        <package name="plymouth-theme-spinner"/>
        <package name="selinux-policy-targeted"/>
        <package name="squashfs"/>
        <package name="btrfsprogs"/>
        <package name="dosfstools"/>
        <package name="e2fsprogs"/>
        <package name="xfsprogs"/>
        <package name="parted"/>
        <package name="gptfdisk"/>
        <package name="lvm2"/>
        <package name="mdadm"/>
        <package name="efibootmgr"/>
        <package name="rsync"/>
        <package name="tar"/>
        <package name="xz"/>

        <!-- Live-to-Disk GUI Installer (Calamares) -->
        <package name="calamares"/>
        <package name="calamares-branding-upstream"/>
        <package name="calamares-lang"/>

        <!-- Distro Patterns & Packages from distro.conf -->
${PATTERNS_XML}${PACKAGES_XML}    </packages>

    <packages type="bootstrap">
        <package name="filesystem"/>
        <package name="glibc-locale-base"/>
        <package name="ca-certificates"/>
        <package name="ca-certificates-mozilla"/>
        <package name="openSUSE-release"/>
    </packages>
</image>
XML_EOF

cat <<CONFIG_SH_EOF > "${KIWI_DIR}/config.sh"
#!/usr/bin/env bash
set -euxo pipefail

# Load KIWI & branding environment
test -f /.kconfig && . /.kconfig
test -f /.profile && . /.profile
test -f /etc/remix-branding.env && . /etc/remix-branding.env

echo "Configure Live image: [\${DISTRO_NAME:-ImagineOS} \${DISTRO_VERSION:-}]..."

# 1. Configure ALL 43 pre-trusted Core + Tier 1-3 repositories & import GPG keys so Myrlyn & zypper never prompt
if [ -x /usr/sbin/imagineos-configure-repos.sh ]; then
    /usr/sbin/imagineos-configure-repos.sh / || true
fi

# 1b. Explicitly remove & lock Firefox, LibreOffice, OnlyOffice, and Discover
zypper --non-interactive rm --clean-deps MozillaFirefox* libreoffice* onlyoffice-desktopeditors discover6* || true
zypper addlock ${LOCK_LIST} || true

# 2. Install Euro-Office Desktop Editors RPM (from staged cache or GitHub fallback)
EURO_RPM="/tmp/imagineos-extras/euro-office.rpm"
if [ ! -s "\$EURO_RPM" ]; then
    mkdir -p /tmp/imagineos-extras
    curl -fL --retry 3 -o "\$EURO_RPM" "${EURO_OFFICE_FALLBACK_URL}"
fi
# OpenSUSE runtime libraries are installed by config.xml; --nodeps bypasses Fedora package names
rpm -Uvh --nodeps --nosignature "\$EURO_RPM"
[ -x /usr/sbin/imagineos-theme-euro-office.sh ] && /usr/sbin/imagineos-theme-euro-office.sh || true

# 3. Install Helium Browser into /opt/helium (from staged cache or GitHub fallback)
HELIUM_TAR="/tmp/imagineos-extras/helium-linux.tar.xz"
if [ ! -s "\$HELIUM_TAR" ]; then
    mkdir -p /tmp/imagineos-extras
    curl -fL --retry 3 -o "\$HELIUM_TAR" "${HELIUM_FALLBACK_URL}"
fi
rm -rf /opt/helium
mkdir -p /opt/helium
tar -xJf "\$HELIUM_TAR" --strip-components=1 -C /opt/helium
ln -sf /opt/helium/helium /usr/bin/helium
if [ -f /opt/helium/helium.desktop ]; then
    install -Dm644 /opt/helium/helium.desktop /usr/share/applications/helium.desktop
fi
if [ -f /opt/helium/product_logo_256.png ]; then
    install -Dm644 /opt/helium/product_logo_256.png /usr/share/icons/hicolor/256x256/apps/helium.png
    install -Dm644 /opt/helium/product_logo_256.png /usr/share/pixmaps/helium.png
fi

# 3b. Install rttx, BentoPDF, ArtCraft Launcher AppImage, DaVinci Resolve Flatpak & browser extensions if staged
if [ -s /tmp/imagineos-extras/davinci-resolve.flatpak ]; then
    install -Dm644 /tmp/imagineos-extras/davinci-resolve.flatpak /opt/imagineos-extras/davinci-resolve.flatpak
fi
if [ -s /tmp/imagineos-extras/rttx.rpm ]; then
    rpm -Uvh --nodeps --nosignature /tmp/imagineos-extras/rttx.rpm || true
fi
if [ -s /tmp/imagineos-extras/rustdesk-suse.rpm ]; then
    rpm -Uvh --nodeps --nosignature /tmp/imagineos-extras/rustdesk-suse.rpm || true
fi
if [ -s /tmp/imagineos-extras/bentopdf-dist.zip ]; then
    rm -rf /opt/bentopdf && mkdir -p /opt/bentopdf
    unzip -q /tmp/imagineos-extras/bentopdf-dist.zip -d /opt/bentopdf || true
    chmod -R a+rX /opt/bentopdf
fi
if [ -s /tmp/imagineos-extras/artcraft-launcher.AppImage ]; then
    install -Dm755 /tmp/imagineos-extras/artcraft-launcher.AppImage /opt/appimages/ArtCraft-Launcher.AppImage
fi
if [ -s /tmp/imagineos-extras/am-gui.AppImage ]; then
    install -Dm755 /tmp/imagineos-extras/am-gui.AppImage /opt/appimages/AM-GUI.AppImage
    [ -x /usr/sbin/imagineos-setup-amgui.sh ] && /usr/sbin/imagineos-setup-amgui.sh /opt/appimages/AM-GUI.AppImage || true
fi
if [ -s /tmp/imagineos-extras/am-cli.tar.gz ]; then
    rm -rf /opt/am /usr/bin/am /usr/bin/appman
    AM_TMP="\$(mktemp -d)"
    tar -xzf /tmp/imagineos-extras/am-cli.tar.gz --strip-components=1 -C "\$AM_TMP" || true
    if [ -s "\$AM_TMP/APP-MANAGER" ]; then
        install -Dm755 "\$AM_TMP/APP-MANAGER" /usr/bin/appman
        mkdir -p /etc/skel/Applications/appman/modules
        cp -a "\$AM_TMP/modules/." /etc/skel/Applications/appman/modules/ 2>/dev/null || true
        chmod +x /etc/skel/Applications/appman/modules/*.am 2>/dev/null || true
    fi
    rm -rf "\$AM_TMP"
fi
if [ -d /usr/share/cockpit/branding/imagineos ]; then
    for bdir in /usr/share/cockpit/branding/opensuse /usr/share/cockpit/branding/suse /usr/share/cockpit/branding/default; do
        [ -d "\$bdir" ] || continue
        cp -f /usr/share/cockpit/branding/imagineos/branding.css "\$bdir/branding.css" 2>/dev/null || true
        cp -f /usr/share/cockpit/branding/imagineos/css-overrides.css "\$bdir/css-overrides.css" 2>/dev/null || true
        cp -f /usr/share/cockpit/branding/imagineos/logo.png "\$bdir/logo.png" 2>/dev/null || true
    done
fi
if [ -d /tmp/imagineos-extras/extensions/librewolf ]; then
    mkdir -p /usr/share/librewolf/distribution/extensions
    cp -f /tmp/imagineos-extras/extensions/librewolf/*.xpi /usr/share/librewolf/distribution/extensions/ 2>/dev/null || true
    chmod 644 /usr/share/librewolf/distribution/extensions/*.xpi 2>/dev/null || true
fi
if [ -d /tmp/imagineos-extras/extensions/chromium ]; then
    mkdir -p /opt/imagineos-extensions/chromium /usr/share/chromium/extensions
    cp -f /tmp/imagineos-extras/extensions/chromium/*.crx /opt/imagineos-extensions/chromium/ 2>/dev/null || true
    chmod 644 /opt/imagineos-extensions/chromium/*.crx 2>/dev/null || true
    python3 - <<'PYCRX' || true
import glob, json, os, zipfile
for crx in glob.glob("/opt/imagineos-extensions/chromium/*.crx"):
    ext_id = os.path.splitext(os.path.basename(crx))[0]
    try:
        with zipfile.ZipFile(crx) as zf:
            ver = json.loads(zf.read("manifest.json"))["version"]
        with open(f"/usr/share/chromium/extensions/{ext_id}.json", "w") as out:
            json.dump({"external_crx": crx, "external_version": ver}, out, indent=2)
    except Exception:
        pass
PYCRX
fi

# Clean staged extras so they don't bloat the SquashFS
rm -rf /tmp/imagineos-extras

# 4. Configure verified Flatpak remotes & install Bazaar, ProtonUp-Qt, and DaVinci Resolve Flatpak
if [ -x /usr/sbin/imagineos-setup-flatpaks.sh ]; then
    /usr/sbin/imagineos-setup-flatpaks.sh || true
fi

# 5. Default browser & desktop caches
if [ -x /usr/bin/librewolf ]; then
    update-alternatives --install /usr/bin/x-www-browser x-www-browser /usr/bin/librewolf 200 || true
fi
update-desktop-database /usr/share/applications 2>/dev/null || true
gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true

# 6. Patch YaST2 control.xml and ensure os-release permissions
if [ -f /etc/YaST2/control.xml ]; then
    sed -i "s/openSUSE Tumbleweed/\${DISTRO_NAME:-ImagineOS}/g; s/openSUSE Slowroll/\${DISTRO_NAME:-ImagineOS}/g" /etc/YaST2/control.xml
fi
chmod 644 /usr/lib/os-release

# 7. Hostname, Services, SDDM Wayland Auto-login & Live User Setup
echo "${LIVE_HOSTNAME}" > /etc/hostname
systemctl set-default graphical.target
systemctl enable NetworkManager.service
systemctl enable firewalld.service 2>/dev/null || true
systemctl enable systemd-resolved.service 2>/dev/null || true
systemctl enable tailscaled.service 2>/dev/null || true
systemctl disable rustdesk.service 2>/dev/null || true
systemctl enable cockpit.socket 2>/dev/null || true
if command -v flatpak >/dev/null 2>&1; then
    flatpak override --system --filesystem=xdg-config/gtk-4.0:ro --filesystem=xdg-config/gtk-3.0:ro --unset-env=GTK_THEME 2>/dev/null || true
fi
systemctl enable irqbalance.service 2>/dev/null || true
systemctl enable fstrim.timer 2>/dev/null || true
systemctl mask NetworkManager-wait-online.service 2>/dev/null || true
systemctl disable cups.service 2>/dev/null || true
systemctl enable cups.socket 2>/dev/null || true
systemctl enable imagineos-boot-optimizer.service 2>/dev/null || true
systemctl enable imagineos-default-hostname.service 2>/dev/null || true
systemctl enable imagineos-repo-refresh.timer 2>/dev/null || true
systemctl disable sshd.service 2>/dev/null || true
if [[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]]; then
    printf 'IMAGINEOS_EDITION="immutable"\n' > /etc/imagineos-immutable-live
    sed -i 's/PRETTY_NAME="ImagineOS /PRETTY_NAME="ImagineOS Immutable /' /usr/lib/os-release 2>/dev/null || true
    sed -i 's/GRUB_DISTRIBUTOR="ImagineOS /GRUB_DISTRIBUTOR="ImagineOS Immutable /' /etc/default/grub 2>/dev/null || true
    rpm -e --nodeps snapper-zypp-plugin 2>/dev/null || true
fi
systemctl enable --force sddm.service

LIVE_U="\${LIVE_USER:-${LIVE_USER}}"
echo "\${LIVE_U}:${LIVE_PASSWORD:-imagineos}" | chpasswd || true
echo "root:${LIVE_PASSWORD:-imagineos}" | chpasswd || true
if getent group gamemode >/dev/null 2>&1; then
    usermod -aG gamemode "\$LIVE_U" || true
fi
if getent group vboxsf >/dev/null 2>&1; then
    usermod -aG vboxsf "\$LIVE_U" || true
fi

mkdir -p /etc/sudoers.d
cat <<SUDO_EOF > /etc/sudoers.d/live-user
\${LIVE_U} ALL=(ALL) NOPASSWD: ALL
SUDO_EOF
chmod 440 /etc/sudoers.d/live-user

mkdir -p /etc/sddm.conf.d
cat <<SDDM_EOF > /etc/sddm.conf.d/autologin.conf
[Autologin]
User=\${LIVE_U}
Session=plasmawayland.desktop
SDDM_EOF

# Copy /etc/skel defaults & Install ImagineOS desktop icon for the live user
USER_HOME="/home/\${LIVE_U}"
mkdir -p "\${USER_HOME}/.config" "\${USER_HOME}/.local" "\${USER_HOME}/Desktop"
cp -rn /etc/skel/.config/. "\${USER_HOME}/.config/" 2>/dev/null || true
cp -rn /etc/skel/.local/. "\${USER_HOME}/.local/" 2>/dev/null || true
# Place Secure Boot MOK enrollment instructions on the Live Desktop (Live session only)
cat <<MOK_README_EOF > "\${USER_HOME}/Desktop/Secure-Boot-MOK-README.txt"
================================================================
  ImagineOS — Secure Boot (MOK) Enrollment Guide
================================================================

ImagineOS ships with Microsoft-signed shim and openSUSE-signed
GRUB + kernel packages so it works with UEFI Secure Boot enabled.

If Secure Boot is enabled on your PC, a blue "Perform MOK
management" (MokManager) screen may appear ONCE on your first
reboot after installing ImagineOS (or after installing NVIDIA /
VirtualBox kernel drivers).

What to do on the blue MokManager screen:
  1. Select:  Enroll MOK
  2. Select:  Continue  ->  Yes
  3. Enter the one-time enrollment password:

         imagineos

  4. Select:  Reboot

Notes:
  - "imagineos" is strictly a ONE-TIME UEFI key confirmation
    code cleared immediately after reboot (NOT your login
    password).
  - If your system boots straight to ImagineOS without showing
    the blue screen, your firmware already trusts the keys and
    no action is needed!
  - You can also check Secure Boot status or re-queue MOK keys
    anytime inside "ImagineOS Welcome -> Quick Setup".
================================================================
MOK_README_EOF
chmod 644 "\${USER_HOME}/Desktop/Secure-Boot-MOK-README.txt"

# Hide duplicate upstream calamares.desktop so Install ImagineOS is the single Live installer entry
if [ -f /usr/share/applications/calamares.desktop ]; then
    grep -q "^NoDisplay=" /usr/share/applications/calamares.desktop && sed -i "s/^NoDisplay=.*/NoDisplay=true/" /usr/share/applications/calamares.desktop || echo "NoDisplay=true" >> /usr/share/applications/calamares.desktop
fi
if [ -f /usr/share/applications/imagineos-installer.desktop ]; then
    cp /usr/share/applications/imagineos-installer.desktop "\${USER_HOME}/Desktop/"
    chmod +x "\${USER_HOME}/Desktop/imagineos-installer.desktop"
fi
chown -R "\${LIVE_U}:users" "\${USER_HOME}" || true

# 8. Plymouth theme
plymouth-set-default-theme ${DISTRO_ID} || plymouth-set-default-theme spinner || true

# 9. Surgical Live-ISO Freshness Pass: pull ALL healthy slowroll-update packages & register imagineos-* RPMs
#    (Packman stays disabled during build so the ISO remains 100% patent-clean; temporary mid-sync locks are removed!)
zypper --non-interactive mr -d packman-slowroll >/dev/null 2>&1 || true
if zypper --non-interactive --gpg-auto-import-keys refresh imagineos slowroll-update slowroll-oss slowroll-non-oss openh264 games-tools games emulators multimedia-apps librewolf >/dev/null 2>&1; then
    TEMP_LOCKS=()
    for pass in 1 2 3; do
        DRY_OUT="\$(zypper --non-interactive --no-refresh dup --dry-run --auto-agree-with-licenses 2>&1 || true)"
        if ! echo "\$DRY_OUT" | grep -qi "nothing provides"; then
            break
        fi
        BROKEN_PKGS="\$(echo "\$DRY_OUT" | grep -oE 'needed by the to be installed [A-Za-z0-9._+-]+' | awk '{print \$NF}' | sort -u)"
        [[ -z "\$BROKEN_PKGS" ]] && break
        for bpkg in \$BROKEN_PKGS; do
            pname="\${bpkg%-*-*}"
            if [[ -n "\$pname" && "\$pname" != "\$bpkg" ]]; then
                echo "[Self-Heal Live dup] Temporarily skipping broken upstream candidate: \${bpkg}"
                zypper --non-interactive addlock "\$pname" >/dev/null 2>&1 || true
                TEMP_LOCKS+=("\$pname")
            fi
        done
    done
    zypper --non-interactive --no-refresh dup --auto-agree-with-licenses || true
    zypper --non-interactive --no-refresh in --auto-agree-with-licenses \
        imagineos-updater imagineos-chameleon imagineos-boot-optimizer imagineos-repos imagineos-tools imagineos-branding-themes || true
    for tlock in "\${TEMP_LOCKS[@]}"; do
        zypper --non-interactive removelock "\$tlock" >/dev/null 2>&1 || true
    done
    PENDING_CNT="\$(zypper --non-interactive --no-refresh dup --dry-run 2>&1 | grep -oE '[0-9]+ packages? to upgrade' | head -n1 || echo '0 packages to upgrade')"
    echo "[Freshness] Live ISO post-build status: \${PENDING_CNT}"
fi
zypper --non-interactive mr -e packman-slowroll >/dev/null 2>&1 || true

# 10. Lock in ImagineOS branding from vault & enable systemd-resolved stub symlink (after all build network calls!)
[ -x /usr/sbin/imagineos-reapply-branding.sh ] && /usr/sbin/imagineos-reapply-branding.sh || true
ln -sfn /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf

exit 0
CONFIG_SH_EOF
chmod +x "${KIWI_DIR}/config.sh"

echo "[+] Generated KIWI-NG 10 config: ${KIWI_DIR}/config.xml & ${KIWI_DIR}/config.sh"
