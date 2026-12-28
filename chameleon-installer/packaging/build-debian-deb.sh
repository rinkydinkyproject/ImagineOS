#!/usr/bin/env bash
# ==============================================================================
# Build Debian / Ubuntu / Mint / Pop!_OS (.deb) Package for Chameleon Installer
# Includes APT + Pacstall + Flatpak + AppImage + Unified System Updater
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${APP_DIR}/dist"
DEB_VER="0.9.12~beta.20261228-1"
OUT_DEB="${DIST_DIR}/chameleon-installer_${DEB_VER}_all.deb"

WORK="$(mktemp -d /tmp/chameleon-deb.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR" "${WORK}/data" "${WORK}/control"

DATA="${WORK}/data"
install -d "${DATA}/usr/lib/chameleon-installer/chameleon" \
           "${DATA}/usr/lib/chameleon-installer/assets" \
           "${DATA}/usr/bin" \
           "${DATA}/usr/share/applications" \
           "${DATA}/usr/share/icons/hicolor/scalable/apps" \
           "${DATA}/usr/share/pixmaps" \
           "${DATA}/usr/share/polkit-1/actions" \
           "${DATA}/usr/share/polkit-1/rules.d"

install -m 0644 "${APP_DIR}/chameleon/"*.py "${DATA}/usr/lib/chameleon-installer/chameleon/"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${DATA}/usr/lib/chameleon-installer/assets/"
install -m 0644 "${APP_DIR}/pwa-catalog.json" "${DATA}/usr/lib/chameleon-installer/pwa-catalog.json"
install -m 0644 "${APP_DIR}/repo-catalog.json" "${DATA}/usr/lib/chameleon-installer/repo-catalog.json"
install -m 0755 "${APP_DIR}/bin/chameleon-installer" "${DATA}/usr/bin/chameleon-installer"
install -m 0755 "${APP_DIR}/bin/chameleon-tui" "${DATA}/usr/bin/chameleon-tui"
install -m 0755 "${APP_DIR}/bin/chameleon-tray" "${DATA}/usr/bin/chameleon-tray"
install -m 0755 "${APP_DIR}/bin/imos-chameleon" "${DATA}/usr/bin/imos-chameleon"
ln -sf /usr/bin/imos-chameleon "${DATA}/usr/bin/imos"
install -m 0755 "${APP_DIR}/bin/chameleon-askpass" "${DATA}/usr/bin/chameleon-askpass"
install -m 0755 "${APP_DIR}/bin/chameleon-pkg-helper" "${DATA}/usr/lib/chameleon-installer/chameleon-pkg-helper"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.desktop" "${DATA}/usr/share/applications/chameleon-installer.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-updater.desktop" "${DATA}/usr/share/applications/chameleon-updater.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-tray.desktop" "${DATA}/usr/share/applications/chameleon-tray.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${DATA}/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${DATA}/usr/share/pixmaps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/org.imagineos.chameleon.policy" "${DATA}/usr/share/polkit-1/actions/org.imagineos.chameleon.policy"
install -m 0644 "${APP_DIR}/assets/49-imagineos-chameleon.rules" "${DATA}/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules"

INSTALLED_KB="$(du -sk "$DATA" | awk '{print $1}')"

cat <<CONTROL_EOF > "${WORK}/control/control"
Package: chameleon-installer
Version: ${DEB_VER}
Section: admin
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_KB}
Maintainer: ImagineOS Project <https://imagineos.net>
Depends: python3 (>= 3.10), python3-pyqt6, policykit-1 | pkexec, apt
Recommends: flatpak, libfuse2t64 | libfuse2
Suggests: pacstall
Homepage: https://imagineos.net/
Description: Chameleon Installer — Unified App Store & System Updater
 All-in-one Qt6 macOS App Store-inspired software center and unified updater
 supporting Debian/Ubuntu APT, Pacstall community packages, Flatpaks, and
 automatic AppImage discovery & zero-rate-limit updates.
CONTROL_EOF

cat <<'POSTINST_EOF' > "${WORK}/control/postinst"
#!/bin/sh
set -e
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
exit 0
POSTINST_EOF
chmod 0755 "${WORK}/control/postinst"

printf '2.0\n' > "${WORK}/debian-binary"
tar -C "${WORK}/control" --owner=0 --group=0 -czf "${WORK}/control.tar.gz" .
tar -C "${DATA}" --owner=0 --group=0 -cJf "${WORK}/data.tar.xz" .

rm -f "${DIST_DIR}"/chameleon-installer_*.deb
ar rcs "$OUT_DEB" "${WORK}/debian-binary" "${WORK}/control.tar.gz" "${WORK}/data.tar.xz"
echo "[+] Built Debian/Ubuntu .deb package:"
ls -lh "$OUT_DEB"
