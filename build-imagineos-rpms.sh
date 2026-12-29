#!/usr/bin/env bash
# ==============================================================================
# ImagineOS Official RPM Repository Builder & Publisher
# Packages ImagineOS customizations from kiwi-desc/root into signed noarch RPMs
# and publishes them to https://rinkydinkyproject.github.io/imagineos-repo/
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$HOME/imagineos-repo}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
PUBLISH=0

for arg in "$@"; do
    case "$arg" in
        --publish) PUBLISH=1 ;;
        -h|--help)
            echo "Usage: $0 [--publish]"
            exit 0
            ;;
    esac
done

source "${PROJECT_DIR}/distro.conf"
RPM_VER="${DISTRO_RELEASE:-0.9}.$(date +%Y%m%d%H%M)"
WORK="$(mktemp -d /tmp/imagineos-rpmbuild.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "${WORK}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,overlay,dvd-remaster}
OVERLAY="${OVERLAY_DIR:-${WORK}/overlay}"

echo "[*] Generating fresh isolated overlay for ImagineOS RPMs (version ${RPM_VER})..."
OVERLAY_DIR="${OVERLAY}" DVD_DIR="${WORK}/dvd-remaster" "${PROJECT_DIR}/generate-branding.sh" >/dev/null

# Stage ImagineOS Conversion & Cross-Distro Migration Suite into overlay for imagineos-tools
if [[ -d "${PROJECT_DIR}/imagineos-migration/imagineos_migrate" ]]; then
    install -d "${OVERLAY}/usr/lib/imagineos-migration/imagineos_migrate"
    cp -a "${PROJECT_DIR}/imagineos-migration/imagineos_migrate/"*.py "${OVERLAY}/usr/lib/imagineos-migration/imagineos_migrate/"
    install -Dm 0755 "${PROJECT_DIR}/imagineos-migration/bin/imagineos-convert" "${OVERLAY}/usr/bin/imagineos-convert"
    install -Dm 0755 "${PROJECT_DIR}/imagineos-migration/bin/imagineos-migrate" "${OVERLAY}/usr/bin/imagineos-migrate"
    install -Dm 0644 "${PROJECT_DIR}/imagineos-migration/assets/imagineos-migrate.desktop" "${OVERLAY}/usr/share/applications/imagineos-migrate.desktop"
fi

# Stage ImagineOS Storage Onboarding Wizard (LVM / Software RAID / JBOD)
if [[ -f "${PROJECT_DIR}/tools/storage-wizard/imagineos_storage_wizard.py" ]]; then
    install -Dm 0644 "${PROJECT_DIR}/tools/storage-wizard/imagineos_storage_wizard.py" "${OVERLAY}/usr/lib/imagineos-storage-wizard/imagineos_storage_wizard.py"
    install -Dm 0755 "${PROJECT_DIR}/tools/storage-wizard/imagineos-storage-wizard" "${OVERLAY}/usr/bin/imagineos-storage-wizard"
    install -Dm 0644 "${PROJECT_DIR}/tools/storage-wizard/imagineos-storage-wizard.desktop" "${OVERLAY}/usr/share/applications/imagineos-storage-wizard.desktop"
fi

# Stage ImagineOS Sound Configurator (Experimental) — PipeWire Stereo / 2.1 / 5.1 / 7.1 Upmix Profiles
if [[ -f "${PROJECT_DIR}/tools/sound-configurator/imagineos_sound_config.py" ]]; then
    install -Dm 0644 "${PROJECT_DIR}/tools/sound-configurator/imagineos_sound_config.py" "${OVERLAY}/usr/lib/imagineos-sound-config/imagineos_sound_config.py"
    install -Dm 0755 "${PROJECT_DIR}/tools/sound-configurator/imagineos-sound-config" "${OVERLAY}/usr/bin/imagineos-sound-config"
    install -Dm 0644 "${PROJECT_DIR}/tools/sound-configurator/imagineos-sound-config.desktop" "${OVERLAY}/usr/share/applications/imagineos-sound-config.desktop"
    python3 "${PROJECT_DIR}/tools/sound-configurator/imagineos_sound_config.py" --export-presets "${OVERLAY}/usr/share/imagineos/sound-profiles" >/dev/null
fi

build_pkg() {
    local name="$1" summary="$2" requires="$3" post="$4" triggers="$5"
    shift 5
    local files_list=("$@")
    local src_root="${WORK}/stage-${name}"
    mkdir -p "$src_root"
    local manifest="${WORK}/${name}.files"
    : > "$manifest"

    for rel in "${files_list[@]}"; do
        local src="${OVERLAY}/${rel}"
        if [[ -d "$src" ]]; then
            mkdir -p "${src_root}/${rel}"
            cp -a "${src}/." "${src_root}/${rel}/"
            (cd "$src_root" && find "./${rel}" -type f -o -type l | sed 's|^\.|"|;s|$|"|' >> "$manifest")
        elif [[ -e "$src" || -L "$src" ]]; then
            mkdir -p "${src_root}/$(dirname "$rel")"
            cp -a "$src" "${src_root}/${rel}"
            echo "\"/${rel}\"" >> "$manifest"
        fi
    done

    local spec="${WORK}/SPECS/${name}.spec"
    cat <<SPEC_EOF > "$spec"
Name:           ${name}
Version:        ${RPM_VER}
Release:        1
Summary:        ${summary}
License:        GPL-3.0-or-later
URL:            https://rinkydinkyproject.github.io/ImagineOS/
BuildArch:      noarch
${requires}

%description
${summary} for ImagineOS (openSUSE Slowroll + KDE Plasma 6).

%install
cp -a ${src_root}/. %{buildroot}/

%files -f ${manifest}

${post}
${triggers}
SPEC_EOF

    rpmbuild --quiet --define "_topdir ${WORK}" -bb "$spec"
}

echo "[*] Building ImagineOS RPM packages (${RPM_VER})..."

build_pkg "imagineos-updater" \
    "ImagineOS Chameleon System Updater & Taskbar Update Notifier" \
    "Requires: python313-PyQt6, pkexec, polkit, zypper
Recommends: imagineos-chameleon" \
    "" "" \
    "usr/bin/imagineos-updater" \
    "usr/bin/imagineos-update-notifier" \
    "usr/sbin/imagineos-refresh-repos.sh" \
    "usr/sbin/imagineos-apply-updates.sh" \
    "usr/share/applications/imagineos-updater.desktop" \
    "etc/xdg/autostart/imagineos-update-notifier.desktop" \
    "etc/xdg/autostart/chameleon-tray.desktop" \
    "usr/share/polkit-1/actions/org.imagineos.updater.policy" \
    "usr/share/polkit-1/rules.d/49-imagineos-updater.rules"

build_pkg "imagineos-boot-optimizer" \
    "ImagineOS Adaptive First-Boot, Hardware-Change & x86-64-v3 Optimizer" \
    "Requires: dracut, systemd, pciutils, util-linux
Recommends: scx, ananicy-cpp, cachyos-ananicy-rules, schbench, sysbench, fio" \
    "%post
systemctl daemon-reload >/dev/null 2>&1 || true
systemctl enable imagineos-boot-optimizer.service >/dev/null 2>&1 || true
if [ -f /usr/lib/systemd/system/ananicy-cpp.service ] && ! systemctl is-enabled ananicy-cpp.service 2>/dev/null | grep -qi masked; then
    systemctl enable ananicy-cpp.service >/dev/null 2>&1 || true
fi
systemctl mask NetworkManager-wait-online.service >/dev/null 2>&1 || true
if [ -d /run/systemd/system ]; then
    sysctl --system >/dev/null 2>&1 || true
    systemd-tmpfiles --create /etc/tmpfiles.d/imagineos-kernel-tuning.conf >/dev/null 2>&1 || true
    udevadm control --reload >/dev/null 2>&1 || true
    modprobe ntsync >/dev/null 2>&1 || true
    (systemd-detect-virt 2>/dev/null | grep -qi oracle) || systemctl reset-failed vboxadd-service.service >/dev/null 2>&1 || true
    [ -x /usr/sbin/imagineos-hardware-tuning.sh ] && /usr/sbin/imagineos-hardware-tuning.sh >/dev/null 2>&1 || true
fi
" "" \
    "etc/systemd/system/vboxadd-service.service.d/10-virtualbox-only.conf" \
    "etc/systemd/user/app-vboxclient@autostart.service.d/10-virtualbox-only.conf" \
    "usr/sbin/imagineos-boot-optimizer.sh" \
    "usr/sbin/imagineos-hardware-tuning.sh" \
    "usr/sbin/imagineos-setup-secureboot.sh" \
    "usr/bin/imagineos-boot-opt-notify" \
    "etc/systemd/system/imagineos-boot-optimizer.service" \
    "etc/systemd/journald.conf.d/10-imagineos-fastboot.conf" \
    "etc/xdg/autostart/imagineos-boot-opt-notify.desktop" \
    "etc/sysctl.d/99-imagineos-tuning.conf" \
    "etc/modules-load.d/imagineos-ntsync.conf" \
    "etc/udev/rules.d/60-imagineos-ntsync.rules" \
    "etc/udev/rules.d/60-imagineos-iosched.rules" \
    "etc/tmpfiles.d/imagineos-kernel-tuning.conf" \
    "usr/lib/systemd/system-sleep/imagineos-broadcom-wl-resume.sh"

build_pkg "imagineos-repos" \
    "ImagineOS Official & Curated 3rd-Party Slowroll Repositories and GPG Keys" \
    "Requires: zypper" \
    "%post
for k in /etc/pki/imagineos-gpg/*.key; do
    [ -s \"\$k\" ] && rpm --import \"\$k\" >/dev/null 2>&1 || true
done
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl enable imagineos-repo-refresh.timer >/dev/null 2>&1 || true
    systemctl reset-failed imagineos-repo-refresh.service >/dev/null 2>&1 || true
fi
" "" \
    "etc/zypp/repos.d" \
    "etc/zypp/zypp.conf.d/10-imagineos-speed.conf" \
    "etc/pki/imagineos-gpg" \
    "usr/sbin/imagineos-configure-repos.sh" \
    "usr/sbin/imagineos-bg-repo-refresh.sh" \
    "etc/systemd/system/imagineos-repo-refresh.service" \
    "etc/systemd/system/imagineos-repo-refresh.timer"

build_pkg "imagineos-tools" \
    "ImagineOS Desktop Launchers and App Helpers (Chameleon Installer & TUI, Cockpit PWA, BentoPDF, AM-GUI, Bazaar, Aerion Mail)" \
    "Requires: python3, imagineos-chameleon, fastfetch
Recommends: opi" \
    "%post
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
systemctl enable imagineos-default-hostname.service >/dev/null 2>&1 || true
if [ ! -f /var/lib/imagineos/aerion-provisioned ] && ! flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1; then
    systemctl enable imagineos-flathub.service >/dev/null 2>&1 || true
    if [ -d /run/systemd/system ] && [ -z \"\${TRANSACTIONAL_UPDATE:-}\" ]; then
        systemctl daemon-reload >/dev/null 2>&1 || true
        systemctl start --no-block imagineos-flathub.service >/dev/null 2>&1 || true
    fi
fi
" "" \
    "usr/bin/imagineos-bentopdf" \
    "usr/bin/imagineos-artcraft" \
    "usr/bin/imagineos-cockpit" \
    "usr/bin/imagineos-am-gui" \
    "usr/bin/imagineos-bazaar" \
    "usr/bin/imagineos-appimagepool" \
    "usr/sbin/imagineos-setup-amgui.sh" \
    "usr/sbin/imagineos-theme-euro-office.sh" \
    "usr/share/applications/bentopdf.desktop" \
    "usr/share/applications/artcraft-launcher.desktop" \
    "usr/share/applications/imagineos-cockpit.desktop" \
    "usr/share/plasma/systemsettings/externalmodules/imagineos-cockpit-systemsettings.desktop" \
    "usr/share/applications/io.github.prateekmedia.appimagepool.desktop" \
    "usr/share/applications/am-gui.desktop" \
    "usr/bin/imagineos-welcome" \
    "usr/bin/imagineos-install-codecs" \
    "usr/sbin/imagineos-install-codecs.sh" \
    "usr/share/imagineos/changelog.json" \
    "usr/share/applications/imagineos-welcome.desktop" \
    "usr/share/applications/imagineos-install-codecs.desktop" \
    "etc/xdg/autostart/imagineos-codecs-firstboot.desktop" \
    "usr/share/polkit-1/actions/org.imagineos.codecs.policy" \
    "usr/sbin/imagineos-setup-helper.sh" \
    "usr/share/polkit-1/actions/org.imagineos.setup.policy" \
    "usr/sbin/imagineos-install-nvidia.sh" \
    "usr/sbin/imagineos-install-broadcom-wifi.sh" \
    "usr/bin/imagineos-broadcom-firstboot" \
    "etc/xdg/autostart/imagineos-broadcom-firstboot.desktop" \
    "usr/share/polkit-1/actions/org.imagineos.broadcom.policy" \
    "usr/sbin/imagineos-seal-immutable.sh" \
    "usr/bin/imagineos-install-options-gui" \
    "usr/bin/imos" \
    "usr/bin/imos-appimage" \
    "usr/bin/imos-bench" \
    "usr/share/imagineos/docs/imagineos-guide.html" \
    "usr/share/applications/imagineos-guide.desktop" \
    "usr/bin/imagineos-aerion" \
    "usr/share/applications/io.github.hkdb.Aerion.desktop" \
    "usr/share/icons/hicolor/128x128/apps/io.github.hkdb.Aerion.png" \
    "usr/share/pixmaps/io.github.hkdb.Aerion.png" \
    "etc/xdg/mimeapps.list" \
    "usr/sbin/imagineos-setup-flatpaks.sh" \
    "etc/systemd/system/imagineos-flathub.service" \
    "usr/sbin/imagineos-default-hostname.sh" \
    "etc/systemd/system/imagineos-default-hostname.service" \
    "usr/sbin/imagineos-update-github-apps.sh" \
    "usr/lib/imagineos-migration" \
    "usr/bin/imagineos-convert" \
    "usr/bin/imagineos-migrate" \
    "usr/share/applications/imagineos-migrate.desktop" \
    "usr/lib/imagineos-storage-wizard" \
    "usr/bin/imagineos-storage-wizard" \
    "usr/share/applications/imagineos-storage-wizard.desktop" \
    "usr/lib/imagineos-sound-config" \
    "usr/bin/imagineos-sound-config" \
    "usr/share/applications/imagineos-sound-config.desktop" \
    "usr/share/imagineos/sound-profiles"

build_pkg "imagineos-branding-themes" \
    "ImagineOS Purple Dark System Themes & Permanent Branding Guard (OS Identity, SDDM, Plymouth, GRUB, YaST2, Cockpit, Browsers, Euro-Office)" \
    "Requires: imagineos-tools, fastfetch, firewalld, systemd-resolved" \
    "%post
[ -x /usr/sbin/imagineos-reapply-branding.sh ] && /usr/sbin/imagineos-reapply-branding.sh >/dev/null 2>&1 || true
systemctl enable firewalld.service systemd-resolved.service >/dev/null 2>&1 || true
systemctl disable rustdesk.service >/dev/null 2>&1 || true
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl start firewalld.service >/dev/null 2>&1 || true
    systemctl restart systemd-resolved.service >/dev/null 2>&1 || true
    systemctl stop rustdesk.service >/dev/null 2>&1 || true
    systemctl try-restart cockpit.socket >/dev/null 2>&1 || true
    sysctl --system >/dev/null 2>&1 || true
    if systemctl is-active --quiet systemd-resolved.service 2>/dev/null; then
        ln -sfn /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf 2>/dev/null || true
        systemctl reload-or-restart NetworkManager.service >/dev/null 2>&1 || true
    fi
fi
" \
    "%triggerin -- openSUSE-release, branding-openSUSE, distribution-logos-openSUSE-Tumbleweed, distribution-logos-openSUSE-Slowroll, distribution-logos-openSUSE-Aeon, grub2-branding-openSUSE, grub2-branding-upstream, plymouth-branding-openSUSE, plymouth-branding-upstream, sddm-qt6, sddm-branding-openSUSE, sddm-qt6-branding-openSUSE, plasma6-sddm-theme-openSUSE, wallpaper-branding-openSUSE, desktop-data-openSUSE, yast2-theme, yast2-qt-branding-openSUSE, yast2-network, cockpit-ws, euro-office-euro-office
[ -x /usr/sbin/imagineos-reapply-branding.sh ] && /usr/sbin/imagineos-reapply-branding.sh >/dev/null 2>&1 || true
" \
    "usr/share/imagineos/branding" \
    "usr/sbin/imagineos-reapply-branding.sh" \
    "usr/lib/zypp/plugins/commit/imagineos-branding-guard" \
    "etc/sddm.conf.d/zz-99-imagineos.conf" \
    "etc/xdg/kscreenlockerrc" \
    "etc/xdg/ksplashrc" \
    "usr/share/sddm/themes/breeze/theme.conf.user" \
    "etc/plymouth/plymouthd.conf" \
    "etc/xdg/kcm-about-distrorc" \
    "usr/share/cockpit/branding/imagineos" \
    "usr/share/cockpit/branding/opensuse" \
    "usr/share/cockpit/branding/suse" \
    "usr/share/cockpit/branding/default" \
    "etc/cockpit/cockpit.conf" \
    "etc/systemd/system/cockpit.socket.d/10-imagineos-localhost.conf" \
    "etc/sysctl.d/99-imagineos-security.conf" \
    "etc/systemd/resolved.conf.d/10-imagineos-dns.conf" \
    "etc/systemd/system/systemd-resolved.service.d/10-imagineos-after-local-fs.conf" \
    "usr/share/plasma/look-and-feel/org.imagineos.desktop/contents/splash/Splash.qml" \
    "usr/share/plasma/layout-templates/org.imagineos.desktop.defaultPanel" \
    "usr/bin/imagineos-migrate-panel-chameleon" \
    "etc/xdg/autostart/imagineos-panel-chameleon-migrate.desktop" \
    "usr/share/plymouth/themes/imagineos/title.png" \
    "etc/NetworkManager/conf.d/20-imagineos-privacy-dns.conf" \
    "etc/xdg/PlasmaUserFeedback" \
    "etc/skel/.config/PlasmaUserFeedback" \
    "etc/librewolf/policies/policies.json" \
    "etc/librewolf/librewolf.overrides.cfg" \
    "etc/chromium/policies/managed/imagineos-extensions.json" \
    "usr/share/konsole/ImagineOS.colorscheme" \
    "usr/share/konsole/ImagineOS.profile" \
    "etc/profile.d/imagineos-prompt.sh" \
    "etc/profile.d/imagineos-fastfetch.sh" \
    "etc/profile.d/imagineos-fastfetch.csh" \
    "etc/bash.bashrc.local" \
    "etc/zsh.zshrc.local" \
    "etc/ksh.kshrc.local" \
    "etc/ash.ashrc.local" \
    "etc/fish/conf.d/99-imagineos-fastfetch.fish" \
    "etc/fastfetch/imagineos-logo.txt" \
    "etc/fastfetch/config.jsonc" \
    "etc/xdg/fastfetch/config.jsonc" \
    "etc/skel/.bashrc" \
    "etc/skel/.zshrc" \
    "etc/skel/.config/fish/config.fish" \
    "etc/motd.d/10-imagineos-opi.motd" \
    "etc/skel/.config/gtk-3.0" \
    "etc/skel/.config/gtk-4.0" \
    "etc/sudoers.d/10-imagineos-wheel"

# Also build & include Chameleon Installer (imagineos-chameleon) in the signed RPM repo!
if [[ -x "${PROJECT_DIR}/chameleon-installer/build-local-rpm.sh" ]]; then
    echo "[*] Building imagineos-chameleon RPM for ImagineOS repository..."
    "${PROJECT_DIR}/chameleon-installer/build-local-rpm.sh"
    cp -f "${PROJECT_DIR}/chameleon-installer/dist"/imagineos-chameleon-*.rpm "${WORK}/RPMS/noarch/"
fi
if [[ -f "${PROJECT_DIR}/website/sync-chameleon-release.py" ]]; then
    python3 "${PROJECT_DIR}/website/sync-chameleon-release.py" >/dev/null 2>&1 || true
fi

# Auto-rebuild & sign KuvaHaus RPM whenever apps/kuvahaus source changes
if [[ -x "${PROJECT_DIR}/tools/build-kuvahaus-rpm.sh" ]]; then
    "${PROJECT_DIR}/tools/build-kuvahaus-rpm.sh" --if-changed
fi

BUILT_RPMS=("${WORK}"/RPMS/noarch/*.rpm)
echo "[*] Signing ${#BUILT_RPMS[@]} RPM(s) with ImagineOS Release GPG Key..."
for r in "${BUILT_RPMS[@]}"; do
    GNUPGHOME="$GPG_HOME" rpmsign --addsign \
        --define "_gpg_name ${GPG_SIGNER}" \
        --define "__gpg /usr/bin/gpg" \
        --define "_gpg_sign_cmd %{__gpg} --batch --no-verbose --no-armor --no-secmem-warning -u \"%{_gpg_name}\" -sbo %{__signature_filename} --digest-algo sha256 %{__plaintext_filename}" \
        "$r"
done

mkdir -p "${REPO_DIR}/rpms"
rm -f "${REPO_DIR}/rpms"/imagineos-*.rpm
cp -f "${BUILT_RPMS[@]}" "${REPO_DIR}/rpms/"
ls -lh "${REPO_DIR}/rpms/"

echo "[*] Regenerating GPG-signed repodata in ${REPO_DIR}..."
(
    cd "$REPO_DIR"
    createrepo_c --no-database .
    gpg --homedir "$GPG_HOME" --batch --yes --detach-sign --armor -u "$GPG_SIGNER" repodata/repomd.xml
)

if [[ "$PUBLISH" -eq 1 ]]; then
    echo "[*] Publishing ImagineOS RPM repository to GitHub Pages..."
    (
        cd "$REPO_DIR"
        git add -A
        if git status --porcelain | grep -q .; then
            git commit -m "Publish ImagineOS RPMs ${RPM_VER}"
            git push origin main
            echo "[+] Published live -> https://rinkydinkyproject.github.io/imagineos-repo/"
        else
            echo "[*] No RPM repo changes to push."
        fi
    )
fi
