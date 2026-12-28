#!/usr/bin/env bash
# ==============================================================================
# Build Slackware (.txz) Package for Chameleon Installer
# Includes slackpkg + SlackBuilds (SBo) + Flatpak + AppImage + Unified Updater
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${APP_DIR}/dist"
SLACK_VER="0.9.13_beta20261228"
OUT_TXZ="${DIST_DIR}/chameleon-installer-${SLACK_VER}-noarch-1_imos.txz"

WORK="$(mktemp -d /tmp/chameleon-slack.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR" "${WORK}/pkg/install"

PKG="${WORK}/pkg"
install -d "${PKG}/usr/lib/chameleon-installer/chameleon" \
           "${PKG}/usr/lib/chameleon-installer/assets" \
           "${PKG}/usr/bin" \
           "${PKG}/usr/share/applications" \
           "${PKG}/usr/share/icons/hicolor/scalable/apps" \
           "${PKG}/usr/share/pixmaps" \
           "${PKG}/usr/share/polkit-1/actions" \
           "${PKG}/usr/share/polkit-1/rules.d"

install -m 0644 "${APP_DIR}/chameleon/"*.py "${PKG}/usr/lib/chameleon-installer/chameleon/"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${PKG}/usr/lib/chameleon-installer/assets/"
install -m 0644 "${APP_DIR}/pwa-catalog.json" "${PKG}/usr/lib/chameleon-installer/pwa-catalog.json"
install -m 0644 "${APP_DIR}/repo-catalog.json" "${PKG}/usr/lib/chameleon-installer/repo-catalog.json"
install -m 0755 "${APP_DIR}/bin/chameleon-installer" "${PKG}/usr/bin/chameleon-installer"
install -m 0755 "${APP_DIR}/bin/chameleon-tui" "${PKG}/usr/bin/chameleon-tui"
install -m 0755 "${APP_DIR}/bin/chameleon-tray" "${PKG}/usr/bin/chameleon-tray"
install -m 0755 "${APP_DIR}/bin/imos-chameleon" "${PKG}/usr/bin/imos-chameleon"
ln -sf /usr/bin/imos-chameleon "${PKG}/usr/bin/imos"
install -m 0755 "${APP_DIR}/bin/chameleon-askpass" "${PKG}/usr/bin/chameleon-askpass"
install -m 0755 "${APP_DIR}/bin/chameleon-pkg-helper" "${PKG}/usr/lib/chameleon-installer/chameleon-pkg-helper"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.desktop" "${PKG}/usr/share/applications/chameleon-installer.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-updater.desktop" "${PKG}/usr/share/applications/chameleon-updater.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-tray.desktop" "${PKG}/usr/share/applications/chameleon-tray.desktop"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${PKG}/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/chameleon-installer.svg" "${PKG}/usr/share/pixmaps/chameleon-installer.svg"
install -m 0644 "${APP_DIR}/assets/org.imagineos.chameleon.policy" "${PKG}/usr/share/polkit-1/actions/org.imagineos.chameleon.policy"
install -m 0644 "${APP_DIR}/assets/49-imagineos-chameleon.rules" "${PKG}/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules"

cat <<'DESC_EOF' > "${PKG}/install/slack-desc"
                   |-----handy-ruler------------------------------------------------------|
chameleon-installer: chameleon-installer (Unified Linux App Store & Updater)
chameleon-installer:
chameleon-installer: Chameleon Installer is a unified macOS App Store-inspired Qt6 GUI
chameleon-installer: installer and system updater supporting Slackware (slackpkg),
chameleon-installer: SlackBuilds.org (sboinstall/sbopkg), Flatpak, and automatic AppImage
chameleon-installer: discovery & updates.
chameleon-installer:
chameleon-installer: Requires: python3, PyQt6, polkit (optional: flatpak, sbotools/sbopkg)
chameleon-installer: Homepage: https://imagineos.net/
chameleon-installer:
chameleon-installer:
DESC_EOF

cat <<'DOINST_EOF' > "${PKG}/install/doinst.sh"
if [ -x /usr/bin/update-desktop-database ]; then
  /usr/bin/update-desktop-database -q usr/share/applications >/dev/null 2>&1
fi
if [ -x /usr/bin/gtk-update-icon-cache ]; then
  /usr/bin/gtk-update-icon-cache -f usr/share/icons/hicolor >/dev/null 2>&1
fi
DOINST_EOF

rm -f "${DIST_DIR}"/chameleon-installer-*-noarch-*_imos.txz
tar -C "$PKG" --owner=0 --group=0 -cJf "$OUT_TXZ" .
echo "[+] Built Slackware .txz package:"
ls -lh "$OUT_TXZ"
