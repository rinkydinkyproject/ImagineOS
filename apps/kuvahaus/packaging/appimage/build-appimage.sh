#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BUILD_DIR="${1:-$ROOT_DIR/build/linux-release}"
APPDIR="$ROOT_DIR/dist/KuvaHaus.AppDir"
BUILD_VER="${KUVAHAUS_VERSION:-0.4.$(date +%Y%m%d.%H%M)}"
OUT_APPIMAGE="$ROOT_DIR/dist/KuvaHaus-${BUILD_VER}-x86_64.AppImage"

rm -rf "$APPDIR"
mkdir -p "$APPDIR"

echo "==> Installing KuvaHaus into AppDir..."
DESTDIR="$APPDIR" cmake --install "$BUILD_DIR" --prefix /usr

# Copy Lensfun open database so optical modules work offline inside the AppImage
if [[ -d /usr/share/lensfun ]]; then
  mkdir -p "$APPDIR/usr/share/lensfun"
  cp -a /usr/share/lensfun/. "$APPDIR/usr/share/lensfun/"
fi

# AppDir top-level desktop, icon, and AppRun entrypoint
cp "$APPDIR/usr/share/applications/org.kuvahaus.KuvaHaus.desktop" "$APPDIR/org.kuvahaus.KuvaHaus.desktop"
cp "$APPDIR/usr/share/icons/hicolor/scalable/apps/org.kuvahaus.KuvaHaus.svg" "$APPDIR/org.kuvahaus.KuvaHaus.svg"
ln -sf org.kuvahaus.KuvaHaus.svg "$APPDIR/.DirIcon"

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
export LD_LIBRARY_PATH="${HERE}/usr/lib:${LD_LIBRARY_PATH:-}"
export LENSFUN_DB_DIR="${HERE}/usr/share/lensfun"
export QT_PLUGIN_PATH="${HERE}/usr/lib/qt6/plugins:${QT_PLUGIN_PATH:-}"
export QML2_IMPORT_PATH="${HERE}/usr/lib/qt6/qml:${QML2_IMPORT_PATH:-}"
exec "${HERE}/usr/bin/kuvahaus" "$@"
EOF
chmod +x "$APPDIR/AppRun"

if command -v linuxdeploy >/dev/null 2>&1; then
  linuxdeploy --appdir "$APPDIR" --plugin qt --output appimage
elif command -v appimagetool >/dev/null 2>&1; then
  ARCH=x86_64 appimagetool "$APPDIR" "$OUT_APPIMAGE"
else
  echo "==> AppDir assembled cleanly at: $APPDIR"
  echo "    (Install appimagetool or linuxdeploy to compress AppDir into a standalone .AppImage)"
fi
