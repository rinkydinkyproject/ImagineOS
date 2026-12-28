#!/usr/bin/env bash
# ==============================================================================
# Build NixOS Flake Bundle (.tar.gz) & Standalone Nix Package Expression (.nix)
# Output:
#   chameleon-installer/dist/chameleon-installer-nixos-flake-<ver>.tar.gz
#   chameleon-installer/dist/chameleon-installer.nix
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${APP_DIR}/dist"
NIX_VER="0.9.10-BETA-20261227"
BUNDLE_NAME="chameleon-installer-nixos-flake-${NIX_VER}"
OUT_TAR="${DIST_DIR}/${BUNDLE_NAME}.tar.gz"
OUT_NIX="${DIST_DIR}/chameleon-installer.nix"

WORK="$(mktemp -d /tmp/chameleon-nixos.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR" "${WORK}/${BUNDLE_NAME}"

SRC="${WORK}/${BUNDLE_NAME}"
cp -a "${APP_DIR}/chameleon" "${SRC}/chameleon"
cp -a "${APP_DIR}/bin" "${SRC}/bin"
cp -a "${APP_DIR}/assets" "${SRC}/assets"
cp -a "${APP_DIR}/flake.nix" "${SRC}/flake.nix"
cp -a "${APP_DIR}/default.nix" "${SRC}/default.nix"
cp -f "${APP_DIR}/pwa-catalog.json" "${APP_DIR}/repo-catalog.json" "${SRC}/"
rm -rf "${SRC}/chameleon/__pycache__" "${SRC}/bin/__pycache__"

rm -f "${DIST_DIR}"/chameleon-installer-nixos-flake-*.tar.gz "${OUT_NIX}"
tar -C "$WORK" --owner=0 --group=0 -czf "$OUT_TAR" "$BUNDLE_NAME"
cp -f "${APP_DIR}/default.nix" "$OUT_NIX"

echo "[+] Built NixOS Flake bundle & standalone Nix expression:"
ls -lh "$OUT_TAR" "$OUT_NIX"
