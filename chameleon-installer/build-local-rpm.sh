#!/usr/bin/env bash
# ==============================================================================
# Build Local-Only RPM for Chameleon Installer (NO Publishing!)
# Output: chameleon-installer/dist/imagineos-chameleon-<ver>-1.noarch.rpm
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="${APP_DIR}/dist"
RPM_VER="0.9.10.20261227"

if ! command -v rpmbuild >/dev/null 2>&1; then
    echo "[!] rpmbuild not found on this machine. Run this script on the openSUSE build box (192.168.50.130)." >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/chameleon-rpmbuild.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "${WORK}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS} "$DIST_DIR"

STAGE="${WORK}/stage"
mkdir -p \
    "${STAGE}/usr/lib/chameleon-installer/chameleon" \
    "${STAGE}/usr/lib/chameleon-installer/assets" \
    "${STAGE}/usr/bin" \
    "${STAGE}/usr/sbin" \
    "${STAGE}/usr/share/applications" \
    "${STAGE}/usr/share/icons/hicolor/scalable/apps" \
    "${STAGE}/usr/share/pixmaps" \
    "${STAGE}/usr/share/polkit-1/actions" \
    "${STAGE}/usr/share/polkit-1/rules.d"

cp -a "${APP_DIR}/chameleon/"*.py "${STAGE}/usr/lib/chameleon-installer/chameleon/"
cp -a "${APP_DIR}/assets/chameleon-installer.svg" "${STAGE}/usr/lib/chameleon-installer/assets/"
install -m 0644 "${APP_DIR}/pwa-catalog.json" "${STAGE}/usr/lib/chameleon-installer/pwa-catalog.json"
install -m 0644 "${APP_DIR}/repo-catalog.json" "${STAGE}/usr/lib/chameleon-installer/repo-catalog.json"
install -m 0755 "${APP_DIR}/bin/chameleon-installer" "${STAGE}/usr/bin/chameleon-installer"
install -m 0755 "${APP_DIR}/bin/chameleon-tui" "${STAGE}/usr/bin/chameleon-tui"
install -m 0755 "${APP_DIR}/bin/chameleon-tray" "${STAGE}/usr/bin/chameleon-tray"
install -m 0755 "${APP_DIR}/bin/imos-chameleon" "${STAGE}/usr/bin/imos-chameleon"
install -m 0755 "${APP_DIR}/bin/chameleon-askpass" "${STAGE}/usr/bin/chameleon-askpass"
install -m 0755 "${APP_DIR}/bin/chameleon-pkg-helper" "${STAGE}/usr/lib/chameleon-installer/chameleon-pkg-helper"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.desktop" "${STAGE}/usr/share/applications/chameleon-installer.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-updater.desktop" "${STAGE}/usr/share/applications/chameleon-updater.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-tray.desktop" "${STAGE}/usr/share/applications/chameleon-tray.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${STAGE}/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${STAGE}/usr/share/pixmaps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/org.imagineos.chameleon.policy" "${STAGE}/usr/share/polkit-1/actions/org.imagineos.chameleon.policy"
install -m 0644 "${APP_DIR}/assets/49-imagineos-chameleon.rules" "${STAGE}/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules"

SPEC="${WORK}/SPECS/imagineos-chameleon.spec"
cat <<SPEC_EOF > "$SPEC"
Name:           imagineos-chameleon
Version:        ${RPM_VER}
Release:        1
Summary:        Chameleon Installer — Unified GUI installer & updater for RPMs, Flatpaks, AppImages & OPI
License:        GPL-3.0-or-later
URL:            https://imagineos.net/
BuildArch:      noarch
Requires:       python3
Requires:       python313-PyQt6
Requires:       pkexec
Requires:       polkit
Requires:       zypper
Recommends:     flatpak
Recommends:     opi
Recommends:     imagineos-tools
Recommends:     imagineos-updater

%description
Chameleon Installer is ImagineOS's unified Qt6 software center and AppImage update manager.
Search and install across openSUSE RPM repositories (both Rolling zypper and Immutable
transactional-update), configured Flatpak remotes, AppImageHub/AM/GitHub AppImages, and
optional OPI OBS community packages (with dismissible warning), integrated with imos and
ImagineOS System Updater.

%install
cp -a ${STAGE}/. %{buildroot}/

%post
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

%files
/usr/lib/chameleon-installer/
/usr/bin/chameleon-installer
/usr/bin/chameleon-tui
/usr/bin/chameleon-tray
/usr/bin/imos-chameleon
/usr/bin/chameleon-askpass
/usr/share/applications/chameleon-installer.desktop
/usr/share/applications/chameleon-updater.desktop
/usr/share/applications/chameleon-tray.desktop
/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg
/usr/share/pixmaps/chameleon-installer.svg
/usr/share/polkit-1/actions/org.imagineos.chameleon.policy
/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules
SPEC_EOF

rpmbuild --quiet --define "_topdir ${WORK}" -bb "$SPEC"
rm -f "${DIST_DIR}"/imagineos-chameleon-*.rpm
cp -f "${WORK}"/RPMS/noarch/*.rpm "${DIST_DIR}/"
echo "[+] Local-only RPM built (NOT published):"
ls -lh "${DIST_DIR}"/imagineos-chameleon-*.rpm
