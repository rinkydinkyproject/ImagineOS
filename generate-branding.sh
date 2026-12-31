#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_FILE="${PROJECT_DIR}/distro.conf"
OVERLAY_DIR="${OVERLAY_DIR:-${PROJECT_DIR}/kiwi-desc/root}"
DVD_DIR="${DVD_DIR:-${PROJECT_DIR}/dvd-remaster}"
INSTSYS_DIR="${INSTSYS_DIR:-${DVD_DIR}/instsys-overlay}"

if [[ ! -f "$CONF_FILE" ]]; then
    echo "[!] Missing ${CONF_FILE}" >&2
    exit 1
fi

source "$CONF_FILE"

if [[ "${1:-}" == "--wizard" ]]; then
    echo "=================================================================="
    echo "   ImagineOS Distro Template Branding Wizard                      "
    echo "=================================================================="
    read -rp "1. Distro Full Name [${DISTRO_NAME}]: " v; DISTRO_NAME="${v:-$DISTRO_NAME}"
    read -rp "2. Distro Short ID (lowercase) [${DISTRO_ID}]: " v; DISTRO_ID="${v:-$DISTRO_ID}"
    read -rp "3. Distro Version [${DISTRO_VERSION}]: " v; DISTRO_VERSION="${v:-$DISTRO_VERSION}"
    read -rp "4. Vendor / Publisher [${DISTRO_VENDOR}]: " v; DISTRO_VENDOR="${v:-$DISTRO_VENDOR}"
    read -rp "5. Project URL [${DISTRO_URL}]: " v; DISTRO_URL="${v:-$DISTRO_URL}"
    read -rp "6. Default Live Username [${LIVE_USER}]: " v; LIVE_USER="${v:-$LIVE_USER}"
    read -rp "7. Main Background Color [${BG_COLOR}]: " v; BG_COLOR="${v:-$BG_COLOR}"
    read -rp "8. Panel Color [${PANEL_COLOR}]: " v; PANEL_COLOR="${v:-$PANEL_COLOR}"
    read -rp "9. Accent Color [${ACCENT_COLOR}]: " v; ACCENT_COLOR="${v:-$ACCENT_COLOR}"
    read -rp "10. Button Color [${BTN_COLOR}]: " v; BTN_COLOR="${v:-$BTN_COLOR}"
    read -rp "11. Text Color [${TEXT_COLOR}]: " v; TEXT_COLOR="${v:-$TEXT_COLOR}"
    read -rp "12. Custom Logo PNG path [${LOGO_PATH:-auto}]: " v; [[ -n "$v" ]] && LOGO_PATH="$v"
    read -rp "13. Custom Wallpaper PNG path [${WALLPAPER_PATH:-auto}]: " v; [[ -n "$v" ]] && WALLPAPER_PATH="$v"

    python3 - "$CONF_FILE" "$DISTRO_NAME" "$DISTRO_ID" "$DISTRO_VERSION" "$DISTRO_VENDOR" "$DISTRO_URL" "$LIVE_USER" "$BG_COLOR" "$PANEL_COLOR" "$ACCENT_COLOR" "$BTN_COLOR" "$TEXT_COLOR" "$LOGO_PATH" "$WALLPAPER_PATH" <<'PYEOF'
import sys, re
conf = sys.argv[1]
vals = {
    "DISTRO_NAME": sys.argv[2],
    "DISTRO_ID": sys.argv[3],
    "DISTRO_VERSION": sys.argv[4],
    "DISTRO_VENDOR": sys.argv[5],
    "DISTRO_URL": sys.argv[6],
    "LIVE_USER": sys.argv[7],
    "BG_COLOR": sys.argv[8],
    "PANEL_COLOR": sys.argv[9],
    "ACCENT_COLOR": sys.argv[10],
    "BTN_COLOR": sys.argv[11],
    "TEXT_COLOR": sys.argv[12],
    "LOGO_PATH": sys.argv[13],
    "WALLPAPER_PATH": sys.argv[14],
}
text = open(conf).read()
for k, v in vals.items():
    text = re.sub(rf'^export {k}=".*"$', f'export {k}="{v}"', text, flags=re.M)
open(conf, "w").write(text)
PYEOF
    source "$CONF_FILE"
fi

echo "=================================================================="
echo "   Generating Complete Branding Overlay for ${DISTRO_NAME} ${DISTRO_VERSION}"
echo "=================================================================="

rm -rf "$OVERLAY_DIR" "$INSTSYS_DIR"
mkdir -p "$OVERLAY_DIR/etc" "$DVD_DIR" "$INSTSYS_DIR"

# Save flat branding env inside the image for runtime scripts
cat <<INNER_EOF > "${OVERLAY_DIR}/etc/remix-branding.env"
export DISTRO_NAME="${DISTRO_NAME}"
export DISTRO_ID="${DISTRO_ID}"
export DISTRO_VERSION="${DISTRO_VERSION}"
export DISTRO_VENDOR="${DISTRO_VENDOR}"
export DISTRO_URL="${DISTRO_URL}"
export DISTRO_TAGLINE="${DISTRO_TAGLINE}"
export LIVE_USER="${LIVE_USER}"
export BG_COLOR="${BG_COLOR}"
export PANEL_COLOR="${PANEL_COLOR}"
export ACCENT_COLOR="${ACCENT_COLOR}"
export BTN_COLOR="${BTN_COLOR}"
export TEXT_COLOR="${TEXT_COLOR}"
export KERNEL_SECURITY="${KERNEL_SECURITY}"
export DEFAULT_BROWSER_DESKTOP="${DEFAULT_BROWSER_DESKTOP}"
INNER_EOF

# Helper: generate clean PNG (pure Python fallback for 9-slice tiles)
generate_png() {
    local out_file="$1"
    local width="$2"
    local height="$3"
    local hex_color="$4"
    python3 - "$out_file" "$width" "$height" "$hex_color" <<'PYEOF'
import sys, struct, zlib
out_file, w, h, hex_c = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4].lstrip('#')
r, g, b = int(hex_c[0:2], 16), int(hex_c[2:4], 16), int(hex_c[4:6], 16)
def chunk(c_type, data):
    return struct.pack('>I', len(data)) + c_type + data + struct.pack('>I', zlib.crc32(c_type + data) & 0xffffffff)
raw_row = b'\x00' + bytes([r, g, b, 255]) * w
raw_data = raw_row * h
with open(out_file, 'wb') as f:
    f.write(b'\x89PNG\r\n\x1a\n')
    f.write(chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)))
    f.write(chunk(b'IDAT', zlib.compress(raw_data, 9)))
    f.write(chunk(b'IEND', b''))
PYEOF
}

IM_CMD=""
if command -v magick >/dev/null 2>&1; then
    IM_CMD="magick"
elif command -v convert >/dev/null 2>&1; then
    IM_CMD="convert"
fi

resolve_asset() {
    local p="$1"
    if [[ -z "$p" ]]; then
        echo ""
    elif [[ -f "$p" ]]; then
        echo "$p"
    elif [[ -f "${PROJECT_DIR}/${p}" ]]; then
        echo "${PROJECT_DIR}/${p}"
    else
        echo ""
    fi
}

RESOLVED_LOGO="$(resolve_asset "${LOGO_PATH:-}")"
RESOLVED_WALLPAPER="$(resolve_asset "${WALLPAPER_PATH:-}")"

# ==============================================================================
# A. GRUB2 Theme, Real .pf2 Fonts & /etc/default/grub
# ==============================================================================
echo "[*] Generating GRUB2 theme (${DISTRO_ID}) with fonts..."
GRUB_BOOT_DIR="${OVERLAY_DIR}/boot/grub2/themes/${DISTRO_ID}"
GRUB_USR_DIR="${OVERLAY_DIR}/usr/share/grub2/themes/${DISTRO_ID}"
mkdir -p "$GRUB_BOOT_DIR" "$GRUB_USR_DIR"

if [[ -n "$RESOLVED_WALLPAPER" ]]; then
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "$RESOLVED_WALLPAPER" -resize 1920x1080^ -gravity center -extent 1920x1080 "PNG32:${GRUB_BOOT_DIR}/background.png"
    else
        cp "$RESOLVED_WALLPAPER" "${GRUB_BOOT_DIR}/background.png"
    fi
else
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" -size 1920x1080 "radial-gradient:#2a1848-#11111b" "PNG32:${GRUB_BOOT_DIR}/background.png"
    else
        generate_png "${GRUB_BOOT_DIR}/background.png" 1920 1080 "$BG_COLOR"
    fi
fi

if [[ -n "$RESOLVED_LOGO" ]]; then
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "$RESOLVED_LOGO" -resize 256x256 -background none -gravity center -extent 256x256 "PNG32:${GRUB_BOOT_DIR}/logo.png"
    else
        cp "$RESOLVED_LOGO" "${GRUB_BOOT_DIR}/logo.png"
    fi
else
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" -size 256x256 xc:none \
            -fill "$PANEL_COLOR" -stroke "$ACCENT_COLOR" -strokewidth 8 -draw "roundrectangle 16,16 240,240 44,44" \
            -fill "$ACCENT_COLOR" -stroke none -gravity center -pointsize 120 -annotate +0+4 "${DISTRO_NAME:0:1}" \
            "PNG32:${GRUB_BOOT_DIR}/logo.png"
    else
        generate_png "${GRUB_BOOT_DIR}/logo.png" 256 256 "$ACCENT_COLOR"
    fi
fi

if [[ -n "$IM_CMD" && -f "${GRUB_BOOT_DIR}/logo.png" ]]; then
    "$IM_CMD" "${GRUB_BOOT_DIR}/logo.png" -resize 96x96 -background none -gravity center -extent 96x96 "PNG32:${GRUB_BOOT_DIR}/logo_grub.png"
else
    cp "${GRUB_BOOT_DIR}/logo.png" "${GRUB_BOOT_DIR}/logo_grub.png"
fi

for pos in nw n ne w c e sw s se; do
    generate_png "${GRUB_BOOT_DIR}/menu_${pos}.png" 8 8 "$PANEL_COLOR"
    generate_png "${GRUB_BOOT_DIR}/terminal_box_${pos}.png" 8 8 "$PANEL_COLOR"
    generate_png "${GRUB_BOOT_DIR}/select_${pos}.png" 8 8 "#3b1f6e"
done

for font_src in \
    /usr/share/grub2/themes/openSUSE/DejaVuSans10.pf2 \
    /usr/share/grub2/themes/openSUSE/DejaVuSans12.pf2 \
    /usr/share/grub2/themes/openSUSE/DejaVuSans-Bold14.pf2 \
    /usr/share/grub2/themes/openSUSE/ascii.pf2 \
    /usr/share/grub2/unicode.pf2; do
    if [[ -f "$font_src" ]]; then
        cp "$font_src" "${GRUB_BOOT_DIR}/"
    fi
done

cat <<INNER_EOF > "${GRUB_BOOT_DIR}/theme.txt"
# Custom GRUB2 Theme for ${DISTRO_NAME} (${DISTRO_VERSION})
title-text: ""
desktop-image: "background.png"
desktop-color: "${BG_COLOR}"
terminal-font: "DejaVu Sans Regular 12"
terminal-box: "terminal_box_*.png"

+ image {
    top = 4%
    left = 50%-48
    width = 96
    height = 96
    file = "logo_grub.png"
}

+ label {
    top = 17%
    left = 15%
    width = 70%
    height = 36
    text = "${DISTRO_NAME} ${DISTRO_VERSION}"
    font = "DejaVu Sans Bold 14"
    color = "#c084fc"
    align = "center"
}

+ boot_menu {
    left = 15%
    width = 70%
    top = 24%
    height = 54%
    item_font = "DejaVu Sans Regular 12"
    item_color = "${TEXT_COLOR}"
    selected_item_font = "DejaVu Sans Bold 14"
    selected_item_color = "#e9d5ff"
    item_height = 34
    item_padding = 8
    item_spacing = 6
    menu_pixmap_style = "menu_*.png"
    selected_item_pixmap_style = "select_*.png"
}

+ progress_bar {
    id = "__timeout__"
    left = 20%
    width = 60%
    top = 82%
    height = 20
    font = "DejaVu Sans Regular 10"
    text_color = "${TEXT_COLOR}"
    fg_color = "${ACCENT_COLOR}"
    bg_color = "${PANEL_COLOR}"
    border_color = "${BTN_COLOR}"
    text = "@TIMEOUT_NOTIFICATION_LONG@"
}

+ label {
    top = 90%
    left = 15%
    width = 70%
    font = "DejaVu Sans Regular 10"
    text = "Arrow keys: select | Enter: boot | e: edit | c: command line"
    color = "${TEXT_COLOR}"
    align = "center"
}
INNER_EOF

cp -a "${GRUB_BOOT_DIR}/." "$GRUB_USR_DIR/"
rm -rf "${OVERLAY_DIR}/boot/grub2/themes/openSUSE" "${OVERLAY_DIR}/usr/share/grub2/themes/openSUSE"
mkdir -p "${OVERLAY_DIR}/boot/grub2/themes/openSUSE" "${OVERLAY_DIR}/usr/share/grub2/themes/openSUSE"
cp -a "${GRUB_BOOT_DIR}/." "${OVERLAY_DIR}/boot/grub2/themes/openSUSE/"
cp -a "${GRUB_BOOT_DIR}/." "${OVERLAY_DIR}/usr/share/grub2/themes/openSUSE/"

mkdir -p "${OVERLAY_DIR}/etc/default"
cat <<INNER_EOF > "${OVERLAY_DIR}/etc/default/grub"
GRUB_DISTRIBUTOR="${DISTRO_NAME} ${DISTRO_VERSION}"
GRUB_DEFAULT=saved
GRUB_HIDDEN_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT_QUIET=true
GRUB_TIMEOUT=3
GRUB_CMDLINE_LINUX_DEFAULT="splash splash=silent quiet loglevel=0 systemd.show_status=false rd.udev.log_level=3 vt.global_cursor_default=0 security=${KERNEL_SECURITY} mitigations=auto ${KERNEL_VT_ARGS}"
GRUB_CMDLINE_LINUX=""
GRUB_TERMINAL="gfxterm"
GRUB_GFXMODE="1920x1080,auto"
GRUB_THEME="/boot/grub2/themes/${DISTRO_ID}/theme.txt"
GRUB_BACKGROUND="/boot/grub2/themes/${DISTRO_ID}/background.png"
SUSE_BTRFS_SNAPSHOT_BOOTING="true"
INNER_EOF

# ==============================================================================
# B. Legacy BIOS ISOLINUX / gfxboot Splash (Real JPEGs!)
# ==============================================================================
echo "[*] Generating legacy BIOS ISOLINUX splash JPEGs..."
mkdir -p "${OVERLAY_DIR}/boot/x86_64/loader"
if [[ -n "$IM_CMD" ]]; then
    "$IM_CMD" "${GRUB_BOOT_DIR}/background.png" -resize 800x600^ -gravity center -extent 800x600 -quality 90 "JPEG:${OVERLAY_DIR}/boot/x86_64/loader/back.jpg"
    cp "${OVERLAY_DIR}/boot/x86_64/loader/back.jpg" "${OVERLAY_DIR}/boot/x86_64/loader/welcome.jpg"
else
    cp "${GRUB_BOOT_DIR}/background.png" "${OVERLAY_DIR}/boot/x86_64/loader/back.jpg"
    cp "${GRUB_BOOT_DIR}/background.png" "${OVERLAY_DIR}/boot/x86_64/loader/welcome.jpg"
fi

# ==============================================================================
# C. YaST2 Qt Stylesheets (Installed System + DVD inst-sys)
# ==============================================================================
echo "[*] Generating custom YaST2 Qt stylesheets..."
YAST_CURRENT="${OVERLAY_DIR}/usr/share/YaST2/theme/current/wizard"
YAST_OPENSUSE="${OVERLAY_DIR}/usr/share/YaST2/theme/openSUSE/wizard"
mkdir -p "$YAST_CURRENT" "$YAST_OPENSUSE"

cat <<INNER_EOF > "${YAST_CURRENT}/style.qss"
/* Auto-generated Custom YaST2 Theme for ${DISTRO_NAME} */

QWidget, QDialog, YQi2Wizard, #work_area {
    background-color: ${BG_COLOR};
    color: ${TEXT_COLOR};
    font-family: "Noto Sans", sans-serif;
}

#DialogBanner, #left_pane, #steps_pane {
    background-color: ${PANEL_COLOR};
    color: ${TEXT_COLOR};
    border-right: 1px solid ${BTN_COLOR};
}

#DialogLogo {
    qproperty-pixmap: url(/usr/share/YaST2/theme/current/wizard/logo.png);
    background-color: transparent;
    padding: 8px;
}

#DialogHeading, QLabel#heading {
    color: ${ACCENT_COLOR};
    font-size: 16pt;
    font-weight: bold;
}

QPushButton {
    background-color: ${BTN_COLOR};
    color: ${TEXT_COLOR};
    border: 1px solid ${ACCENT_COLOR};
    border-radius: 5px;
    padding: 5px 10px;
    min-height: 24px;
    min-width: 92px;
    font-weight: 600;
}

QPushButton:hover, QPushButton:focus {
    background-color: ${ACCENT_COLOR};
    color: ${PANEL_COLOR};
}

QPushButton:disabled {
    background-color: ${PANEL_COLOR};
    color: #6c7086;
    border-color: #45475a;
}

QProgressBar {
    border: 1px solid ${BTN_COLOR};
    border-radius: 4px;
    background-color: ${PANEL_COLOR};
    text-align: center;
    color: ${TEXT_COLOR};
}

QProgressBar::chunk {
    background-color: ${ACCENT_COLOR};
    border-radius: 3px;
}

QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox, QTreeWidget, QTableWidget, QListWidget {
    background-color: ${PANEL_COLOR};
    color: ${TEXT_COLOR};
    border: 1px solid ${BTN_COLOR};
    border-radius: 4px;
    selection-background-color: ${ACCENT_COLOR};
    selection-color: ${PANEL_COLOR};
}

QTabBar::tab:selected {
    background-color: ${ACCENT_COLOR};
    color: ${PANEL_COLOR};
}
INNER_EOF

cp "${YAST_CURRENT}/style.qss" "${YAST_CURRENT}/installation.qss"
cp "${YAST_CURRENT}/style.qss" "${YAST_OPENSUSE}/style.qss"
cp "${YAST_CURRENT}/style.qss" "${YAST_OPENSUSE}/installation.qss"
cp "${GRUB_BOOT_DIR}/logo.png" "${YAST_CURRENT}/logo.png"
cp "${GRUB_BOOT_DIR}/logo.png" "${YAST_OPENSUSE}/logo.png"

# ==============================================================================
# D. OS Identity, Plymouth, Icons, Wallpapers, SDDM & KDE Defaults
# ==============================================================================
echo "[*] Generating OS identity, Plymouth, KDE, and SDDM branding..."
mkdir -p "${OVERLAY_DIR}/etc/products.d" "${OVERLAY_DIR}/usr/lib" "${OVERLAY_DIR}/etc/xdg"

cat <<INNER_EOF > "${OVERLAY_DIR}/usr/lib/os-release"
NAME="${DISTRO_NAME}"
VERSION="${DISTRO_VERSION}"
ID="${DISTRO_ID}"
ID_LIKE="opensuse-slowroll opensuse-tumbleweed opensuse suse"
VERSION_ID="${DISTRO_VERSION}"
PRETTY_NAME="${DISTRO_NAME} ${DISTRO_VERSION}"
ANSI_COLOR="0;35"
CPE_NAME="cpe:/o:${DISTRO_ID}:${DISTRO_ID}:${DISTRO_VERSION}"
HOME_URL="${DISTRO_URL}"
DOCUMENTATION_URL="${DISTRO_URL}"
SUPPORT_URL="${DISTRO_URL}"
BUG_REPORT_URL="${DISTRO_URL}"
LOGO="distributor-logo"
INNER_EOF
ln -sfn ../usr/lib/os-release "${OVERLAY_DIR}/etc/os-release"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/SUSE-brand"
${DISTRO_NAME}
VERSION = ${DISTRO_VERSION}
INNER_EOF

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/issue"
Welcome to ${DISTRO_NAME} ${DISTRO_VERSION} (\l)

INNER_EOF
cp "${OVERLAY_DIR}/etc/issue" "${OVERLAY_DIR}/etc/issue.net"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/products.d/${DISTRO_ID}.prod"
<?xml version="1.0" encoding="UTF-8"?>
<product schemeversion="0">
  <vendor>${DISTRO_VENDOR}</vendor>
  <name>${DISTRO_ID}</name>
  <version>${DISTRO_VERSION}</version>
  <release>0</release>
  <arch>x86_64</arch>
  <cpeid>cpe:/o:${DISTRO_ID}:${DISTRO_ID}:${DISTRO_VERSION}</cpeid>
  <summary>${DISTRO_NAME}</summary>
  <shortsummary>${DISTRO_NAME}</shortsummary>
  <description>${DISTRO_NAME} (${DISTRO_VERSION})</description>
  <urls>
    <url name="repository">http://download.opensuse.org/slowroll/repo/oss/</url>
  </urls>
  <buildconfig>
    <producttheme>${DISTRO_ID}</producttheme>
  </buildconfig>
  <installconfig>
    <defaulttarget>graphical.target</defaulttarget>
    <datadir>suse</datadir>
    <descriptiondir>suse/setup/descr</descriptiondir>
    <distribution>${DISTRO_NAME}</distribution>
  </installconfig>
  <runtimeconfig/>
</product>
INNER_EOF
ln -sfn "${DISTRO_ID}.prod" "${OVERLAY_DIR}/etc/products.d/baseproduct"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/xdg/kcm-about-distrorc"
[General]
LogoPath=/usr/share/pixmaps/distributor-logo.png
Website=${DISTRO_URL}
INNER_EOF

# Plymouth watermark
PLYMOUTH_DIR="${OVERLAY_DIR}/usr/share/plymouth/themes/spinner"
mkdir -p "$PLYMOUTH_DIR"
cp "${GRUB_BOOT_DIR}/logo.png" "${PLYMOUTH_DIR}/watermark.png"
cp "${GRUB_BOOT_DIR}/logo.png" "${PLYMOUTH_DIR}/bgrt-fallback.png"

# System icons, Custom Start/Menu Icon, ImagineOS Logo Wallpaper, Bazaar Launcher,
# SDDM Theme, and Full KDE Plasma 6 Dark Mode + Darker Purple Look-and-Feel!
mkdir -p "${OVERLAY_DIR}/usr/share/pixmaps" \
         "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps" \
         "${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps" \
         "${OVERLAY_DIR}/usr/share/icons/hicolor/64x64/apps" \
         "${OVERLAY_DIR}/usr/share/icons/hicolor/48x48/apps" \
         "${OVERLAY_DIR}/usr/share/icons/hicolor/32x32/apps" \
         "${OVERLAY_DIR}/usr/share/icons/breeze-dark/places/64" \
         "${OVERLAY_DIR}/usr/share/icons/breeze-dark/places/48" \
         "${OVERLAY_DIR}/usr/share/icons/breeze-dark/places/32" \
         "${OVERLAY_DIR}/usr/share/wallpapers/${DISTRO_ID}/contents/images" \
         "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/contents/images" \
         "${OVERLAY_DIR}/usr/share/sddm/themes/breeze" \
         "${OVERLAY_DIR}/usr/share/sddm/themes/breeze-openSUSE" \
         "${OVERLAY_DIR}/usr/share/color-schemes" \
         "${OVERLAY_DIR}/usr/share/plasma/look-and-feel/org.${DISTRO_ID}.desktop/contents/splash/images" \
         "${OVERLAY_DIR}/usr/share/plasma/look-and-feel/org.${DISTRO_ID}.desktop/contents/layouts" \
         "${OVERLAY_DIR}/usr/share/plasma/layout-templates/org.${DISTRO_ID}.desktop.defaultPanel/contents" \
         "${OVERLAY_DIR}/usr/bin" \
         "${OVERLAY_DIR}/usr/sbin" \
         "${OVERLAY_DIR}/usr/share/applications" \
         "${OVERLAY_DIR}/usr/share/polkit-1/actions" \
         "${OVERLAY_DIR}/usr/share/polkit-1/rules.d" \
         "${OVERLAY_DIR}/etc/librewolf/policies" \
         "${OVERLAY_DIR}/etc/chromium/policies/managed" \
         "${OVERLAY_DIR}/usr/share/chromium/extensions" \
         "${OVERLAY_DIR}/etc/sysctl.d" \
         "${OVERLAY_DIR}/etc/systemd" \
         "${OVERLAY_DIR}/etc/udev/rules.d" \
         "${OVERLAY_DIR}/usr/lib/systemd/system-sleep" \
         "${OVERLAY_DIR}/etc/xdg/autostart" \
         "${OVERLAY_DIR}/etc/pki/imagineos-gpg" \
         "${OVERLAY_DIR}/etc/sudoers.d"

# Copy pre-fetched repo GPG signing keys & Endless OS Flatpak keyring for offline pre-trust
if [[ -d "${PROJECT_DIR}/cache/gpg-keys" ]]; then
    cp -f "${PROJECT_DIR}/cache/gpg-keys/"*.key "${OVERLAY_DIR}/etc/pki/imagineos-gpg/" 2>/dev/null || true
fi
if [[ -s "${PROJECT_DIR}/assets/imagineos-release.key" ]]; then
    cp -f "${PROJECT_DIR}/assets/imagineos-release.key" "${OVERLAY_DIR}/etc/pki/imagineos-gpg/imagineos.key"
elif [[ -s "$HOME/imagineos-repo/IMAGINEOS-GPG-KEY.asc" ]]; then
    cp -f "$HOME/imagineos-repo/IMAGINEOS-GPG-KEY.asc" "${OVERLAY_DIR}/etc/pki/imagineos-gpg/imagineos.key"
fi
if [[ -s "${PROJECT_DIR}/cache/eos-flatpak-keyring.gpg" ]]; then
    cp -f "${PROJECT_DIR}/cache/eos-flatpak-keyring.gpg" "${OVERLAY_DIR}/etc/pki/imagineos-gpg/eos-flatpak-keyring.gpg"
fi

# Multi-size crisp Start / Application Launcher icons generated from the ImagineOS logo
SRC_LOGO_ICON="${PROJECT_DIR}/assets/logo_frame2.png"
[[ -f "$SRC_LOGO_ICON" ]] || SRC_LOGO_ICON="${GRUB_BOOT_DIR}/logo.png"

for sz in 256 128 64 48 32; do
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "$SRC_LOGO_ICON" -resize "${sz}x${sz}" -background none -gravity center -extent "${sz}x${sz}" "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png"
    else
        cp "${GRUB_BOOT_DIR}/logo.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png"
    fi
    for icon_name in distributor-logo opensuse-logo suse-logo start-here-branding; do
        cp "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png" \
           "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/${icon_name}.png"
    done
done
for sz in 64 48 32; do
    cp "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png" \
       "${OVERLAY_DIR}/usr/share/icons/breeze-dark/places/${sz}/start-here-branding.png"
done
for icon_name in imagineos-start distributor-logo opensuse-logo suse-logo start-here-branding; do
    cp "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/imagineos-start.png" "${OVERLAY_DIR}/usr/share/pixmaps/${icon_name}.png"
done

# Generate default 1920x1080 ImagineOS dark-purple nebula wallpaper featuring the ImagineOS logo
WALLPAPER_OUT="${OVERLAY_DIR}/usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png"
if [[ -n "$RESOLVED_WALLPAPER" && -n "$IM_CMD" ]]; then
    "$IM_CMD" "$RESOLVED_WALLPAPER" -resize 1920x1080^ -gravity center -extent 1920x1080 "PNG32:${WALLPAPER_OUT}"
elif [[ -n "$IM_CMD" && -f "$SRC_LOGO_ICON" ]]; then
    "$IM_CMD" -size 1920x1080 "radial-gradient:#2d1654-#0e0e18" \
        \( -size 760x760 "radial-gradient:rgba(124,58,237,0.34)-rgba(124,58,237,0.0)" \) -gravity center -geometry +0-20 -compose screen -composite \
        -compose over \( "$SRC_LOGO_ICON" -resize 420x446 \) -gravity center -geometry +0-24 -composite \
        "PNG32:${WALLPAPER_OUT}"
else
    cp "${GRUB_BOOT_DIR}/background.png" "$WALLPAPER_OUT"
fi
mkdir -p "${OVERLAY_DIR}/usr/share/wallpapers/${DISTRO_ID}/contents/images_dark" \
         "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/contents/images" \
         "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/contents/images_dark"
cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/${DISTRO_ID}/contents/images_dark/1920x1080.png"
cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/default.png"
cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEtumbleweed.png"
for wp_name in 1920x1080.png 1920x1200.png default.png default-dark.png; do
    cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/contents/images/${wp_name}"
    cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/contents/images_dark/${wp_name}"
done
cp "$WALLPAPER_OUT" "${OVERLAY_DIR}/usr/share/wallpapers/openSUSEdefault/screenshot.png"

cat <<'SUDO_EOF' > "${OVERLAY_DIR}/etc/sudoers.d/10-imagineos-wheel"
Defaults:%wheel !targetpw
%wheel ALL=(ALL:ALL) ALL
SUDO_EOF
chmod 0440 "${OVERLAY_DIR}/etc/sudoers.d/10-imagineos-wheel"

cat <<INNER_EOF > "${OVERLAY_DIR}/usr/share/wallpapers/${DISTRO_ID}/metadata.json"
{
    "KPlugin": {
        "Authors": [
            {
                "Name": "${DISTRO_VENDOR}"
            }
        ],
        "Id": "${DISTRO_ID}",
        "License": "CC-BY-SA-4.0",
        "Name": "${DISTRO_NAME}"
    }
}
INNER_EOF

# Bazaar Flatpak App Store smart launcher & official icon (pinned to panel; background service pre-installs Flatpak)
if [[ -f "${PROJECT_DIR}/assets/bazaar.png" ]]; then
    cp "${PROJECT_DIR}/assets/bazaar.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/io.github.kolunmi.Bazaar.png"
    cp "${PROJECT_DIR}/assets/bazaar.png" "${OVERLAY_DIR}/usr/share/pixmaps/io.github.kolunmi.Bazaar.png"
fi
cat <<'BAZAAR_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-bazaar"
#!/usr/bin/env bash
if flatpak info io.github.kolunmi.Bazaar >/dev/null 2>&1; then
    exec flatpak run io.github.kolunmi.Bazaar "$@"
fi
exec konsole -e bash -c '
    echo "Installing Bazaar Flatpak App Store from Flathub..."
    flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
    if flatpak install --user -y flathub io.github.kolunmi.Bazaar; then
        nohup flatpak run io.github.kolunmi.Bazaar >/dev/null 2>&1 &
        sleep 1
    else
        echo "Could not install Bazaar right now. Please check your internet connection and try again."
        read -rp "Press Enter to close..."
    fi
'
BAZAAR_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-bazaar"

cat <<'BAZAAR_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/io.github.kolunmi.Bazaar.desktop"
[Desktop Entry]
Type=Application
Name=Bazaar FPAK
GenericName=App Store
Comment=Discover and install Flatpak apps
Exec=/usr/bin/imagineos-bazaar
Icon=io.github.kolunmi.Bazaar
Terminal=false
Categories=System;PackageManager;
StartupNotify=true
X-Chameleon-Shortcut-Tagged=FPAK
X-Chameleon-Orig-Name=Bazaar
BAZAAR_DESK_EOF

# ProtonUp-Qt smart launcher & official icon (launches system/user Flatpak immediately, or installs cleanly if clicked early)
if [[ -f "${PROJECT_DIR}/assets/protonup-qt.png" ]]; then
    cp "${PROJECT_DIR}/assets/protonup-qt.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/net.davidotek.pupgui2.png"
    cp "${PROJECT_DIR}/assets/protonup-qt.png" "${OVERLAY_DIR}/usr/share/pixmaps/net.davidotek.pupgui2.png"
fi
cat <<'PUPGUI_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-protonup-qt"
#!/usr/bin/env bash
if flatpak info net.davidotek.pupgui2 >/dev/null 2>&1; then
    exec flatpak run net.davidotek.pupgui2 "$@"
fi
exec konsole --title "Installing ProtonUp-Qt" -e bash -c '
    echo "Installing ProtonUp-Qt from Flathub..."
    flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
    if flatpak install --user -y flathub net.davidotek.pupgui2; then
        nohup flatpak run net.davidotek.pupgui2 >/dev/null 2>&1 &
        sleep 1
    else
        echo ""
        echo "Could not install ProtonUp-Qt right now. Please check your internet connection and try again."
        echo "Tip: Native CLI protonup-rs is also pre-installed!"
        read -rp "Press Enter to close..."
    fi
'
PUPGUI_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-protonup-qt"

cat <<'PUPGUI_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/net.davidotek.pupgui2.desktop"
[Desktop Entry]
Type=Application
Name=ProtonUp-Qt FPAK
GenericName=Compatibility Tool Manager
Comment=Install and manage Proton-GE and Wine-GE for Steam and Lutris
Exec=/usr/bin/imagineos-protonup-qt
Icon=net.davidotek.pupgui2
Terminal=false
Categories=Game;Utility;
StartupNotify=true
X-Chameleon-Shortcut-Tagged=FPAK
X-Chameleon-Orig-Name=ProtonUp-Qt
PUPGUI_DESK_EOF

# Aerion lightweight email client smart launcher & official icon (default mailto handler; background service pre-installs Flatpak)
if [[ -f "${PROJECT_DIR}/assets/aerion.png" ]]; then
    cp "${PROJECT_DIR}/assets/aerion.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/io.github.hkdb.Aerion.png"
    cp "${PROJECT_DIR}/assets/aerion.png" "${OVERLAY_DIR}/usr/share/pixmaps/io.github.hkdb.Aerion.png"
fi
cat <<'AERION_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-aerion"
#!/usr/bin/env bash
if flatpak info io.github.hkdb.Aerion >/dev/null 2>&1; then
    exec flatpak run io.github.hkdb.Aerion "$@"
fi
exec konsole --title "Installing Aerion Mail" -e bash -c '
    echo "Installing Aerion Email Client from Flathub..."
    flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
    if flatpak install --user -y flathub io.github.hkdb.Aerion; then
        nohup flatpak run io.github.hkdb.Aerion "$@" >/dev/null 2>&1 &
        sleep 1
    else
        echo ""
        echo "Could not install Aerion right now. Please check your internet connection and try again."
        read -rp "Press Enter to close..."
    fi
' _ "$@"
AERION_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-aerion"

cat <<'AERION_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/io.github.hkdb.Aerion.desktop"
[Desktop Entry]
Type=Application
Name=Aerion FPAK
GenericName=Email
Comment=A modern, lightweight open-source email client
Keywords=Mail;E-mail;email;IMAP;SMTP;CardDAV;
Exec=/usr/bin/imagineos-aerion %U
Icon=io.github.hkdb.Aerion
Terminal=false
Categories=Network;Email;
MimeType=x-scheme-handler/mailto;
StartupNotify=true
StartupWMClass=Aerion
X-Chameleon-Shortcut-Tagged=FPAK
X-Chameleon-Orig-Name=Aerion
AERION_DESK_EOF


# ImagineOS Pure Qt6 GUI System Updater (NO Konsole / NO terminal!) + Polkit helper + notifier
cat <<'APPLY_UPD_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-apply-updates.sh"
#!/usr/bin/env bash
set -uo pipefail

# Safe whitelisted service reload/restart mode invoked from PostUpdateActionDialog
if [[ "${1:-}" == "--restart-services" ]]; then
    shift
    for raw_svc in "$@"; do
        svc="${raw_svc%.service}"
        if [[ ! "$svc" =~ ^[A-Za-z0-9@._-]+$ ]]; then
            echo "SVC_FAIL:${svc}:invalid-name"
            continue
        fi
        case "$svc" in
            sddm|display-manager|dbus|dbus-broker|systemd-logind|systemd-journald|polkit|user@*)
                echo "SVC_SKIP:${svc}:session-critical"
                continue
                ;;
        esac
        if systemctl try-reload-or-restart "${svc}.service" >/dev/null 2>&1 || systemctl restart "${svc}.service" >/dev/null 2>&1; then
            echo "SVC_OK:${svc}"
        else
            echo "SVC_FAIL:${svc}:restart-error"
        fi
    done
    exit 0
fi

# Auto-remove stale offline installation-media repos (DVD/USB/Ventoy hd:/, cd:/, dvd:/, iso:/)
for _rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$_rf" ]] || continue
    if grep -qiE '^\s*baseurl\s*=\s*(cd|dvd|hd|iso):|dm-name-ventoy|imagineos-local' "$_rf" 2>/dev/null; then
        rm -f "$_rf" 2>/dev/null || true
    fi
done

# Give System Updater GUI immediate priority over background metadata refresh,
# and visualize live progress if another real zypper/Myrlyn/boot-optimizer task holds the lock.
acquire_zypper_priority() {
    # 1. Background metadata refresh only reads repodata — safe to yield immediately to GUI
    if systemctl is-active --quiet imagineos-repo-refresh.service 2>/dev/null; then
        echo "PROGRESS:8:Pausing background repository check so System Updater takes priority..."
        echo "[priority] Stopping background imagineos-repo-refresh.service so System Updater GUI runs immediately."
        systemctl stop imagineos-repo-refresh.service >/dev/null 2>&1 || true
        for _w in 1 2 3 4 5 6; do
            [[ -f /var/run/zypp.pid ]] || break
            _p="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
            [[ -n "$_p" && -d "/proc/${_p}" ]] || break
            sleep 1
        done
    fi

    # 2. If a real transaction holds /var/run/zypp.pid (e.g. boot optimizer, Myrlyn, manual zypper),
    #    stream live holder details & elapsed time into the GUI and auto-resume once clear.
    local waited=0
    local last_holder=""
    local last_opt_line=""
    while [[ -f /var/run/zypp.pid ]]; do
        local pid
        pid="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
        if [[ -z "$pid" || ! -d "/proc/${pid}" ]]; then
            break
        fi
        local comm args holder
        comm="$(ps -p "$pid" -o comm= 2>/dev/null | xargs || echo zypper)"
        args="$(ps -p "$pid" -o args= 2>/dev/null | cut -c1-120 || true)"
        if systemctl is-active --quiet imagineos-boot-optimizer.service 2>/dev/null || grep -qiE "boot-optimizer|x86_64_v3" <<< "$args"; then
            holder="ImagineOS First-Boot Optimizer (x86-64-v3)"
        elif grep -qi "myrlyn" <<< "$comm $args"; then
            holder="Myrlyn Package Manager"
        elif grep -qiE "y2start|yast" <<< "$comm $args"; then
            holder="YaST Software Manager"
        elif grep -qi "packagekit" <<< "$comm $args"; then
            holder="PackageKit"
        elif grep -qi "imagineos-install-codecs" <<< "$args"; then
            holder="ImagineOS Media Codecs Installer"
        else
            holder="${comm} (PID ${pid})"
        fi

        if [[ "$holder" != "$last_holder" ]]; then
            echo "[zypper lock] Waiting for ${holder} (PID ${pid}) — System Updater will resume automatically once finished."
            last_holder="$holder"
        fi

        if [[ "$holder" == "ImagineOS First-Boot Optimizer (x86-64-v3)" && -f /var/log/imagineos-boot-optimizer.log ]]; then
            local opt_line
            opt_line="$(tail -n 1 /var/log/imagineos-boot-optimizer.log 2>/dev/null || true)"
            if [[ -n "$opt_line" && "$opt_line" != "$last_opt_line" ]]; then
                echo "[boot-optimizer] ${opt_line}"
                last_opt_line="$opt_line"
            fi
        fi

        echo "PROGRESS:8:Waiting for ${holder} to finish... (${waited}s elapsed)"
        sleep 2
        waited=$((waited + 2))
        if [[ "$waited" -ge 300 ]]; then
            echo "[zypper lock] Still held by ${holder} after 5 minutes — proceeding to check zypper."
            break
        fi
    done

    if [[ "$waited" -gt 0 ]]; then
        echo "[zypper lock] Package manager lock released after ${waited}s — resuming System Updater."
    fi
}

acquire_zypper_priority

SOLUTIONS=""
DO_REFRESH=0
for arg in "$@"; do
    case "$arg" in
        --refresh-only)
            echo "PROGRESS:20:Refreshing system repositories..."
            zypper --non-interactive --gpg-auto-import-keys refresh 2>&1
            echo "PROGRESS:100:Repository metadata refreshed."
            exit 0
            ;;
        --with-refresh)
            DO_REFRESH=1
            ;;
        --solutions=*)
            SOLUTIONS="${arg#--solutions=}"
            ;;
    esac
done

if [[ "$DO_REFRESH" -eq 1 ]]; then
    echo "PROGRESS:10:Refreshing repositories..."
    zypper --non-interactive --gpg-auto-import-keys refresh 2>&1 || true
fi

IS_IMMUTABLE=0
if command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
    IS_IMMUTABLE=1
fi

if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    echo "PROGRESS:20:Building new atomic Btrfs snapshot (transactional-update dup)..."
    python3 - <<'PYTU_APPLY'
import re, subprocess, sys
ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
lock_hdr_re = re.compile(r"^The following \d+ items? (?:is|are) locked and will not be changed by any action:")
proc = subprocess.Popen(
    ["transactional-update", "--non-interactive", "--continue", "dup"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
)
assert proc.stdout is not None
skip_locked = False
for line in proc.stdout:
    plain = ansi_re.sub("", line).rstrip("\r\n")
    if lock_hdr_re.match(plain):
        skip_locked = True
        continue
    if skip_locked:
        if plain.strip() == "":
            skip_locked = False
            continue
        if plain.startswith((" ", "\t", "Available:", "Installed:")):
            continue
        skip_locked = False
    sys.stdout.write(line)
    sys.stdout.flush()
sys.exit(proc.wait())
PYTU_APPLY
    ZYP_RC=$?
else
echo "PROGRESS:20:Installing system RPM updates (using already-refreshed metadata)..."
python3 - "$SOLUTIONS" <<'PYAPPLY'
import os
import pty
import re
import select
import subprocess
import sys

solutions_arg = sys.argv[1].strip()
choices = [c.strip() for c in solutions_arg.split(",") if c.strip()]
ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
lock_hdr_re = re.compile(r"^The following \d+ items? (?:is|are) locked and will not be changed by any action:")

if not choices:
    # Fast non-interactive path when no dependency conflicts were detected
    proc = subprocess.Popen(
        ["zypper", "--non-interactive", "--no-refresh", "dup", "--auto-agree-with-licenses"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    skip_locked = False
    for line in proc.stdout:
        plain = ansi_re.sub("", line).rstrip("\r\n")
        if lock_hdr_re.match(plain):
            skip_locked = True
            continue
        if skip_locked:
            if plain.strip() == "":
                skip_locked = False
                continue
            if plain.startswith((" ", "\t", "Available:", "Installed:")):
                continue
            skip_locked = False
        sys.stdout.write(line)
        sys.stdout.flush()
    rc = proc.wait()
    sys.exit(rc)

# Interactive PTY path: feed user's chosen conflict solutions cleanly to zypper
master_fd, slave_fd = pty.openpty()
env = os.environ.copy()
env["LC_ALL"] = "C"
env["TERM"] = "dumb"
proc = subprocess.Popen(
    ["zypper", "--no-refresh", "dup", "--auto-agree-with-licenses"],
    stdin=slave_fd,
    stdout=slave_fd,
    stderr=slave_fd,
    env=env,
    close_fds=True,
)
os.close(slave_fd)

buf = ""
choice_idx = 0
prompt_re = re.compile(r"Choose from above solutions by number.*?:|Continue\? \[y/n", re.IGNORECASE)
conflict_prompt_re = re.compile(r"Choose from above solutions by number", re.IGNORECASE)
continue_re = re.compile(r"Continue\? \[y/n", re.IGNORECASE)

try:
    while True:
        r, _, _ = select.select([master_fd], [], [], 0.25)
        if master_fd in r:
            try:
                chunk = os.read(master_fd, 4096).decode("utf-8", errors="replace")
            except OSError:
                break
            if not chunk:
                break
            sys.stdout.write(chunk)
            sys.stdout.flush()
            buf = (buf + chunk)[-2048:]
            if conflict_prompt_re.search(buf):
                if choice_idx < len(choices):
                    ans = choices[choice_idx]
                    choice_idx += 1
                else:
                    ans = "c"
                os.write(master_fd, (ans + "\n").encode("utf-8"))
                buf = ""
            elif continue_re.search(buf):
                os.write(master_fd, b"y\n")
                buf = ""
        elif proc.poll() is not None:
            break
finally:
    try:
        os.close(master_fd)
    except OSError:
        pass

sys.exit(proc.wait())
PYAPPLY
ZYP_RC=$?
fi

echo "PROGRESS:80:Updating system Flatpak applications..."
if command -v flatpak >/dev/null 2>&1; then
    flatpak update --system -y --noninteractive 2>&1 || true
fi

echo "PROGRESS:88:Checking upstream GitHub apps (Euro-Office, Helium, ArtCraft, AM-GUI, BentoPDF)..."
if [[ -x /usr/sbin/imagineos-update-github-apps.sh ]]; then
    /usr/sbin/imagineos-update-github-apps.sh --apply 2>&1 || true
fi

echo "PROGRESS:95:Updating ImagineOS branding & GRUB boot menu version..."
if [[ -x /usr/sbin/imagineos-reapply-branding.sh ]]; then
    /usr/sbin/imagineos-reapply-branding.sh 2>&1 || true
fi

if [[ "$ZYP_RC" -eq 0 || "$ZYP_RC" -eq 102 || "$ZYP_RC" -eq 103 ]]; then
    echo "PROGRESS:97:Checking for reboot requirements and affected services/apps..."
    NEED_REBOOT=0
    REBOOT_REASON=""
    if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
        NEED_REBOOT=1
        REBOOT_REASON="A new atomic Btrfs snapshot was created — reboot to boot into your updated system."
    elif [[ "$ZYP_RC" -eq 102 || -f /run/reboot-required ]]; then
        NEED_REBOOT=1
        REBOOT_REASON="Core kernel or system packages were updated."
    else
        zypper --non-interactive needs-rebooting >/dev/null 2>&1
        NR_RC=$?
        if [[ "$NR_RC" -eq 102 ]]; then
            NEED_REBOOT=1
            REBOOT_REASON="Core kernel, glibc, systemd, or graphics driver packages were updated (zypper needs-rebooting)."
        fi
    fi

    # Detect running services & user desktop apps holding deleted shared libraries (Mutable)
    if [[ "$IS_IMMUTABLE" -eq 0 ]] && command -v zypper >/dev/null 2>&1; then
        declare -A SEEN_SVCS=()
        while IFS= read -r svc; do
            svc="$(echo "$svc" | tr -d '[:space:]')"
            [[ -z "$svc" || "$svc" == \#* ]] && continue
            [[ ! "$svc" =~ ^[A-Za-z0-9@._-]+$ ]] && continue
            svc="${svc%.service}"
            [[ -n "${SEEN_SVCS[$svc]:-}" ]] && continue
            SEEN_SVCS["$svc"]=1
            case "$svc" in
                sddm|display-manager|dbus|dbus-broker|systemd-logind|systemd-journald|polkit|user@*)
                    NEED_REBOOT=1
                    [[ -z "$REBOOT_REASON" ]] && REBOOT_REASON="Core session/system daemon (${svc}) was updated."
                    ;;
                *)
                    echo "RESTART_SERVICE:${svc}"
                    ;;
            esac
        done < <(zypper --non-interactive ps -sss 2>/dev/null || true)

        python3 - <<'PYPS' 2>/dev/null || true
import subprocess, re
proc = subprocess.run(["zypper", "--non-interactive", "ps", "-s"], capture_output=True, text=True)
skip = {
    "imagineos-updater", "imagineos-update-notifier", "zypper", "systemd", "dbus-daemon",
    "dbus-broker", "sddm", "sddm-helper", "polkitd", "udevd", "systemd-udevd",
    "systemd-journald", "systemd-logind", "agetty", "login", "sshd", "bash", "sh", "zsh",
    "kwin_wayland", "plasmashell", "Xwayland", "pipewire", "wireplumber", "pipewire-pulse"
}
seen = {}
for line in proc.stdout.splitlines():
    if "|" not in line or line.strip().startswith("PID") or line.strip().startswith("-"):
        continue
    cols = [c.strip() for c in line.split("|")]
    if len(cols) < 4:
        continue
    pid_s, ppid_s, uid_s, user_s = cols[0], cols[1], cols[2], cols[3]
    cmd_s = cols[4] if len(cols) > 4 else ""
    if not pid_s.isdigit() or not uid_s.isdigit():
        continue
    uid = int(uid_s)
    if uid < 1000 or uid >= 65534 or not cmd_s or cmd_s in skip:
        continue
    if cmd_s in seen:
        seen[cmd_s]["pids"].append(pid_s)
    else:
        seen[cmd_s] = {"user": user_s, "pids": [pid_s]}
for name, info in sorted(seen.items()):
    print(f"RESTART_APP:{name}|{','.join(info['pids'])}|{info['user']}")
PYPS
    fi

    if [[ "$NEED_REBOOT" -eq 1 ]]; then
        echo "REBOOT_RECOMMENDED=1"
        [[ -n "$REBOOT_REASON" ]] && echo "REBOOT_REASON:${REBOOT_REASON}"
    fi
    if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
        echo "PROGRESS:100:New atomic snapshot ready — reboot to activate updates!"
    else
        echo "PROGRESS:100:All updates installed successfully!"
    fi
    exit 0
fi

echo "PROGRESS:100:Finished with warnings (exit code ${ZYP_RC})."
exit "$ZYP_RC"
APPLY_UPD_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-apply-updates.sh"

cat <<'APPLY_UPD_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-update-github-apps.sh"
#!/usr/bin/env python3
"""ImagineOS Upstream GitHub App Updater (Euro-Office, Helium, ArtCraft, AM-GUI, BentoPDF).

Checks GitHub Releases for large (>100 MB) bundled ImagineOS applications that live
outside openSUSE repos, verifies SHA-256 digests & archive path containment, and
updates them cleanly on both Rolling and Immutable (x86_64 and aarch64).
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

STATE_FILE = Path("/var/lib/imagineos/github-apps.json")
ARCH = platform.machine()
IS_ARM = ARCH in ("aarch64", "arm64")

APPS = [
    {
        "id": "euro-office",
        "name": "Euro-Office",
        "repo": "Euro-Office/DesktopEditors",
        "regex": r"\.aarch64\.rpm$" if IS_ARM else r"\.x86_64\.rpm$",
        "kind": "rpm",
        "rpm_name": "euro-office-euro-office",
    },
    {
        "id": "helium",
        "name": "Helium Browser",
        "repo": "imputnet/helium-linux",
        "regex": r"arm64_linux\.tar\.xz$" if IS_ARM else r"x86_64_linux\.tar\.xz$",
        "kind": "tar_opt",
        "dest": "/opt/helium",
    },
    {
        "id": "artcraft",
        "name": "ArtCraft Launcher",
        "repo": "storytold/craft-launcher",
        "regex": r"linux-aarch64\.AppImage$" if IS_ARM else r"linux-x86_64\.AppImage$",
        "kind": "appimage",
        "dest": "/opt/artcraft/artcraft-launcher.AppImage",
    },
    {
        "id": "am-gui",
        "name": "AM-GUI",
        "repo": "Shikakiben/AM-GUI",
        "regex": r"aarch64\.AppImage$" if IS_ARM else r"x86_64\.AppImage$",
        "kind": "appimage",
        "dest": "/opt/am-gui/am-gui.AppImage",
    },
    {
        "id": "bentopdf",
        "name": "BentoPDF",
        "repo": "alam00000/bentopdf",
        "regex": r"^dist-.*\.zip$",
        "kind": "zip_opt",
        "dest": "/opt/bentopdf",
    },
]


def is_immutable() -> bool:
    if Path("/etc/imagineos-immutable").exists():
        return True
    try:
        out = subprocess.check_output(["findmnt", "-n", "-o", "OPTIONS", "/"], text=True)
        return "ro" in out.strip().split(",")
    except Exception:
        return False


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(st: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def norm_ver(v: str) -> str:
    return v.strip().lstrip("vV").split("@")[0]


def get_installed_ver(app: dict, state: dict) -> str:
    if app["kind"] == "rpm":
        try:
            out = subprocess.check_output(
                ["rpm", "-q", "--qf", "%{VERSION}", app["rpm_name"]],
                stderr=subprocess.DEVNULL, text=True,
            ).strip()
            if out:
                return norm_ver(out)
        except Exception:
            return ""
    else:
        if not Path(app["dest"]).exists():
            return ""
    return norm_ver(state.get(app["id"], ""))


def fetch_latest(repo: str, regex: str):
    """Return (tag, asset_name, asset_url, expected_sha256, sums_url) from GitHub Releases."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"User-Agent": "ImagineOS-Updater/1.1", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    tag = norm_ver(d.get("tag_name") or "")
    rx = re.compile(regex)
    assets = d.get("assets", []) or []
    sums_url = ""
    for a in assets:
        an = (a.get("name") or "").lower()
        if an in ("sha256sums", "sha256sums.txt", "checksums.txt") or an.endswith(".sha256"):
            sums_url = a.get("browser_download_url") or ""
            break
    for a in assets:
        if rx.search(a.get("name", "")):
            digest = str(a.get("digest") or "")
            sha256 = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
            return tag, a["name"], a["browser_download_url"], sha256, sums_url
    return tag, "", "", "", ""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _verify_download_sha256(dl: Path, fname: str, expected_sha256: str, sums_url: str) -> bool:
    exp = (expected_sha256 or "").strip().lower()
    if not exp and sums_url:
        try:
            req = urllib.request.Request(sums_url, headers={"User-Agent": "ImagineOS-Updater/1.1"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
            for ln in txt.splitlines():
                m = re.match(r"^\s*([a-fA-F0-9]{64})\s+\*?(.+?)\s*$", ln)
                if m and os.path.basename(m.group(2).strip()) == fname:
                    exp = m.group(1).lower()
                    break
        except Exception:
            pass
    if not exp:
        print(f"[!] Warning: upstream release for {fname} did not publish a SHA-256 digest; verifying HTTPS download only.", flush=True)
        return True
    actual = _sha256_file(dl)
    if actual != exp:
        print(f"[!] SHA-256 MISMATCH for {fname}: expected {exp[:16]}..., got {actual[:16]}... — aborting!", flush=True)
        return False
    print(f"[+] Verified SHA-256 for {fname} ({actual[:16]}...)", flush=True)
    return True


def _safe_extract_tar(archive: Path, dest_dir: Path, strip_top: bool = True) -> bool:
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            raw_parts = [p for p in Path(member.name).parts if p not in ("", ".")]
            if strip_top:
                raw_parts = raw_parts[1:]
            if not raw_parts:
                continue
            if any(p == ".." or p.startswith("/") for p in raw_parts):
                print(f"[!] Refusing suspicious tar member path: {member.name}", flush=True)
                return False
            if member.isdev() or member.isfifo():
                continue
            target = (dest_resolved / Path(*raw_parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                print(f"[!] Tar path escape blocked: {member.name}", flush=True)
                return False
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.issym():
                # Only allow relative symlinks that stay inside dest_resolved
                link_t = Path(member.linkname)
                if link_t.is_absolute() or not (target.parent / link_t).resolve().is_relative_to(dest_resolved):
                    print(f"[!] Refusing unsafe symlink in tar: {member.name} -> {member.linkname}", flush=True)
                    return False
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    target.unlink()
                os.symlink(member.linkname, target)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is not None:
                    with open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                    os.chmod(target, (member.mode & 0o777) or 0o644)
    return True


def _safe_extract_zip(archive: Path, dest_dir: Path) -> bool:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            # Reject symlinks encoded in Unix external_attr
            if (info.external_attr >> 16) & 0o120000 == 0o120000:
                print(f"[!] Refusing symlink in zip: {info.filename}", flush=True)
                return False
            rel = info.filename.lstrip("/")
            parts = [p for p in Path(rel).parts if p not in ("", ".")]
            if not parts or any(p == ".." for p in parts):
                print(f"[!] Refusing unsafe zip member path: {info.filename}", flush=True)
                return False
            target = (dest_resolved / Path(*parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                print(f"[!] Zip path escape blocked: {info.filename}", flush=True)
                return False
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    return True


def run_cmd(cmd: list[str], immutable: bool) -> int:
    if immutable and shutil.which("transactional-update"):
        return subprocess.call(["transactional-update", "--continue", "run", *cmd])
    return subprocess.call(cmd)


def _atomic_swap_dir(stage: Path, dest_str: str, immutable: bool) -> int:
    if immutable and shutil.which("transactional-update"):
        return run_cmd(
            [
                "python3",
                "-c",
                "import shutil, sys; from pathlib import Path; "
                "s, d = Path(sys.argv[1]), Path(sys.argv[2]); n = Path(str(d) + '.new'); "
                "shutil.rmtree(n, ignore_errors=True); shutil.copytree(s, n, symlinks=True); "
                "shutil.rmtree(d, ignore_errors=True); n.rename(d)",
                str(stage),
                dest_str,
            ],
            True,
        )
    dest = Path(dest_str)
    new_d = Path(f"{dest_str}.new")
    shutil.rmtree(new_d, ignore_errors=True)
    shutil.copytree(stage, new_d, symlinks=True)
    shutil.rmtree(dest, ignore_errors=True)
    new_d.rename(dest)
    return 0


def apply_update(app: dict, ver: str, fname: str, url: str, expected_sha256: str, sums_url: str, immutable: bool) -> bool:
    print(f"[*] Updating {app['name']} -> {ver} ({fname})...", flush=True)
    with tempfile.TemporaryDirectory(prefix="imagineos-ghapp-") as td:
        safe_fname = os.path.basename(fname)
        dl = Path(td) / safe_fname
        rc = subprocess.call(["curl", "-fLsS", "--proto", "=https", "--tlsv1.2", "--retry", "3", "-o", str(dl), url])
        if rc != 0 or not dl.exists() or dl.stat().st_size == 0:
            print(f"[!] Download failed for {app['name']}", flush=True)
            return False

        if not _verify_download_sha256(dl, safe_fname, expected_sha256, sums_url):
            return False

        kind = app["kind"]
        if kind == "rpm":
            # Verify RPM payload digest integrity before installing
            if subprocess.call(["rpm", "-K", "--nosignature", str(dl)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) != 0:
                print(f"[!] RPM digest integrity check failed for {safe_fname}", flush=True)
                return False
            rc = run_cmd(["rpm", "-Uvh", "--nodeps", "--nosignature", str(dl)], immutable)
            if rc == 0 and Path("/usr/sbin/imagineos-theme-euro-office.sh").exists():
                subprocess.call(["/usr/sbin/imagineos-theme-euro-office.sh"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return rc == 0
        if kind == "appimage":
            dest = app["dest"]
            rc = run_cmd(["install", "-Dm0755", str(dl), dest], immutable)
            return rc == 0
        if kind == "tar_opt":
            dest = app["dest"]
            stage = Path(td) / "stage"
            stage.mkdir()
            if not _safe_extract_tar(dl, stage, strip_top=True):
                return False
            return _atomic_swap_dir(stage, dest, immutable) == 0
        if kind == "zip_opt":
            dest = app["dest"]
            stage = Path(td) / "stage"
            stage.mkdir()
            if not _safe_extract_zip(dl, stage):
                return False
            return _atomic_swap_dir(stage, dest, immutable) == 0
    return False


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    apply_mode = mode in ("--apply", "apply", "update")
    if apply_mode and os.geteuid() != 0:
        print("[!] Run as root (or via `imos update-apps`) to apply GitHub app updates.", file=sys.stderr)
        return 1

    state = load_state()
    imm = is_immutable()
    updated_any = 0

    for app in APPS:
        inst = get_installed_ver(app, state)
        # Only manage apps that are actually installed on this system
        if app["kind"] == "rpm" and not inst:
            continue
        if app["kind"] != "rpm" and not Path(app["dest"]).exists():
            continue
        try:
            latest, fname, url, exp_sha, sums_url = fetch_latest(app["repo"], app["regex"])
        except Exception as exc:
            print(f"[!] Skipping {app['name']} (GitHub unreachable: {exc})", flush=True)
            continue
        if not latest or not url:
            continue
        if inst == latest:
            if not apply_mode:
                print(f"  [ok]     {app['name']:18s} {latest} (up to date)")
            continue
        if not apply_mode:
            print(f"  [update] {app['name']:18s} {inst or 'bundled'} -> {latest}")
            continue
        if apply_update(app, latest, fname, url, exp_sha, sums_url, imm):
            state[app["id"]] = latest
            save_state(state)
            updated_any += 1
            print(f"[+] Updated {app['name']} to {latest}!", flush=True)

    if apply_mode and updated_any == 0:
        print("[=] All bundled GitHub apps are already at latest upstream versions.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
APPLY_UPD_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-update-github-apps.sh"

cat <<'REFRESH_UPD_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-refresh-repos.sh"
#!/usr/bin/env bash
set -uo pipefail

# Auto-remove stale offline installation-media repos (DVD/USB/Ventoy hd:/, cd:/, dvd:/, iso:/)
for _rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$_rf" ]] || continue
    if grep -qiE '^\s*baseurl\s*=\s*(cd|dvd|hd|iso):|dm-name-ventoy|imagineos-local' "$_rf" 2>/dev/null; then
        rm -f "$_rf" 2>/dev/null || true
    fi
done

# Give System Updater GUI immediate priority over background metadata refresh,
# and visualize live progress if another real zypper/Myrlyn/boot-optimizer task holds the lock.
acquire_zypper_priority() {
    # 1. Background metadata refresh only reads repodata — safe to yield immediately to GUI
    if systemctl is-active --quiet imagineos-repo-refresh.service 2>/dev/null; then
        echo "STATUS:Pausing background repository check so System Updater takes priority..."
        echo "LOG:[priority] Stopping background imagineos-repo-refresh.service so System Updater GUI runs immediately."
        systemctl stop imagineos-repo-refresh.service >/dev/null 2>&1 || true
        for _w in 1 2 3 4 5 6; do
            [[ -f /var/run/zypp.pid ]] || break
            _p="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
            [[ -n "$_p" && -d "/proc/${_p}" ]] || break
            sleep 1
        done
    fi

    # 2. If a real transaction holds /var/run/zypp.pid (e.g. boot optimizer, Myrlyn, manual zypper),
    #    stream live holder details & elapsed time into the GUI and auto-resume once clear.
    local waited=0
    local last_holder=""
    local last_opt_line=""
    while [[ -f /var/run/zypp.pid ]]; do
        local pid
        pid="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
        if [[ -z "$pid" || ! -d "/proc/${pid}" ]]; then
            break
        fi
        local comm args holder
        comm="$(ps -p "$pid" -o comm= 2>/dev/null | xargs || echo zypper)"
        args="$(ps -p "$pid" -o args= 2>/dev/null | cut -c1-120 || true)"
        if systemctl is-active --quiet imagineos-boot-optimizer.service 2>/dev/null || grep -qiE "boot-optimizer|x86_64_v3" <<< "$args"; then
            holder="ImagineOS First-Boot Optimizer (x86-64-v3)"
        elif grep -qi "myrlyn" <<< "$comm $args"; then
            holder="Myrlyn Package Manager"
        elif grep -qiE "y2start|yast" <<< "$comm $args"; then
            holder="YaST Software Manager"
        elif grep -qi "packagekit" <<< "$comm $args"; then
            holder="PackageKit"
        elif grep -qi "imagineos-install-codecs" <<< "$args"; then
            holder="ImagineOS Media Codecs Installer"
        else
            holder="${comm} (PID ${pid})"
        fi

        if [[ "$holder" != "$last_holder" ]]; then
            echo "LOG:[zypper lock] Waiting for ${holder} (PID ${pid}) — System Updater will resume automatically once finished."
            last_holder="$holder"
        fi

        if [[ "$holder" == "ImagineOS First-Boot Optimizer (x86-64-v3)" && -f /var/log/imagineos-boot-optimizer.log ]]; then
            local opt_line
            opt_line="$(tail -n 1 /var/log/imagineos-boot-optimizer.log 2>/dev/null || true)"
            if [[ -n "$opt_line" && "$opt_line" != "$last_opt_line" ]]; then
                echo "LOG:[boot-optimizer] ${opt_line}"
                last_opt_line="$opt_line"
            fi
        fi

        echo "STATUS:Waiting for ${holder} to finish... (${waited}s elapsed)"
        sleep 2
        waited=$((waited + 2))
        if [[ "$waited" -ge 300 ]]; then
            echo "LOG:[zypper lock] Still held by ${holder} after 5 minutes — proceeding to check zypper."
            break
        fi
    done

    if [[ "$waited" -gt 0 ]]; then
        echo "LOG:[zypper lock] Package manager lock released after ${waited}s — resuming System Updater."
    fi
}

if [[ "${1:-}" != "--check-conflicts" ]]; then
    acquire_zypper_priority
else
    if systemctl is-active --quiet imagineos-repo-refresh.service 2>/dev/null; then
        systemctl stop imagineos-repo-refresh.service >/dev/null 2>&1 || true
        sleep 1
    fi
fi

if [[ "${1:-}" == "--check-conflicts" ]]; then
    python3 - <<'PYCONFLICT'
import json
import os
import pty
import re
import select
import subprocess
import sys

master_fd, slave_fd = pty.openpty()
env = os.environ.copy()
env["LC_ALL"] = "C"
env["TERM"] = "dumb"
proc = subprocess.Popen(
    ["zypper", "--no-refresh", "dup", "--dry-run", "--auto-agree-with-licenses"],
    stdin=slave_fd,
    stdout=slave_fd,
    stderr=slave_fd,
    env=env,
    close_fds=True,
)
os.close(slave_fd)

chunks = []
buf = ""
try:
    while True:
        r, _, _ = select.select([master_fd], [], [], 0.25)
        if master_fd in r:
            try:
                data = os.read(master_fd, 4096).decode("utf-8", errors="replace")
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
            buf = (buf + data)[-2048:]
            if re.search(r"Choose from above solutions by number", buf, re.IGNORECASE):
                os.write(master_fd, b"c\n")
                buf = ""
            elif re.search(r"Continue\? \[y/n", buf, re.IGNORECASE):
                os.write(master_fd, b"n\n")
                buf = ""
        elif proc.poll() is not None:
            break
finally:
    try:
        os.close(master_fd)
    except OSError:
        pass
proc.wait()

text = "".join(chunks).replace("\r\n", "\n").replace("\r", "\n")
conflicts = []
current = None
current_sol = None
for line in text.splitlines():
    m_prob = re.match(r"^\s*Problem:\s*(?:\d+:\s*)?(.*)$", line)
    m_sol = re.match(r"^\s*Solution\s+(\d+):\s*(.*)$", line)
    if m_prob:
        if current and current["solutions"]:
            conflicts.append(current)
        current = {"problem": m_prob.group(1).strip(), "solutions": []}
        current_sol = None
    elif m_sol and current is not None:
        current_sol = {"num": m_sol.group(1), "text": m_sol.group(2).strip()}
        current["solutions"].append(current_sol)
    elif current is not None:
        if re.match(r"^\s*Choose from above solutions", line):
            if current["solutions"]:
                conflicts.append(current)
            current = None
            current_sol = None
        elif current_sol is not None and line.strip():
            current_sol["text"] += "\n  " + line.strip()
        elif current_sol is None and line.strip():
            current["problem"] += "\n" + line.strip()
if current and current["solutions"]:
    conflicts.append(current)

sys.stdout.write("CONFLICTS_JSON:" + json.dumps(conflicts) + "\n")
sys.stdout.flush()
PYCONFLICT
    exit 0
fi

# Stream ONE single zypper refresh (reusing HTTP/2 connections & libzypp cache) in parallel with Flatpak appstream refreshes!
python3 - <<'PYREFRESH'
import concurrent.futures
import os
import re
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET

emit_lock = threading.Lock()


def emit(line: str):
    with emit_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


repos = []
alias_to_name = {}
name_to_display = {}
try:
    res = subprocess.run(
        ["zypper", "--non-interactive", "--xmlout", "lr"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    xml_text = res.stdout.strip()
    idx = xml_text.find("<stream>")
    if idx >= 0:
        root = ET.fromstring(xml_text[idx:])
        for r in root.findall(".//repo"):
            if r.attrib.get("enabled") == "1":
                alias = r.attrib.get("alias", "").strip()
                name = r.attrib.get("name", alias).strip() or alias
                if alias:
                    repos.append((alias, name))
                    alias_to_name[alias] = name
                    name_to_display[name] = name
                    name_to_display[alias] = name
except Exception as exc:
    emit(f"LOG:Repo list enumeration warning: {exc}")

fp_remotes = []
try:
    res = subprocess.run(
        ["flatpak", "remotes", "--system", "--columns=name,title"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    for line in res.stdout.splitlines():
        cols = [c.strip() for c in line.split("\t")]
        if cols and cols[0]:
            fp_remotes.append((cols[0], cols[1] if len(cols) > 1 and cols[1] else cols[0]))
except Exception:
    pass

total = max(1, len(repos) + len(fp_remotes) + 1)
step_lock = threading.Lock()
step = 0


def next_step() -> int:
    global step
    with step_lock:
        step += 1
        return min(step, total)


def refresh_flatpak_remote(rname: str, rtitle: str):
    s = next_step()
    emit(f"REPO_START|{rtitle}|Flatpak (System)|{s}|{total}")
    try:
        r = subprocess.run(
            ["flatpak", "update", "--appstream", "--system", "-y", "--noninteractive", rname],
            capture_output=True,
            text=True,
            timeout=60,
        )
        status = "Refreshed" if r.returncode == 0 else "Skipped"
        emit(f"REPO_DONE|{rtitle}|{status}|{s}|{total}")
    except Exception:
        emit(f"REPO_DONE|{rtitle}|Skipped|{s}|{total}")


def refresh_zypper_single_stream():
    if not repos:
        s = next_step()
        emit(f"REPO_START|All System RPM Repositories|System RPM|{s}|{total}")
        subprocess.run(
            ["zypper", "--non-interactive", "--gpg-auto-import-keys", "refresh"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        emit(f"REPO_DONE|All System RPM Repositories|Refreshed|{s}|{total}")
        return

    started = set()
    finished = set()
    repo_step = {}

    def resolve_display(raw_name: str) -> str:
        raw = raw_name.strip()
        if raw in name_to_display:
            return name_to_display[raw]
        return raw

    def mark_start(disp: str) -> int:
        if disp not in started:
            started.add(disp)
            s = next_step()
            repo_step[disp] = s
            emit(f"REPO_START|{disp}|System RPM|{s}|{total}")
        return repo_step[disp]

    def mark_done(disp: str, status: str):
        if disp in finished:
            return
        s = mark_start(disp)
        finished.add(disp)
        emit(f"REPO_DONE|{disp}|{status}|{s}|{total}")

    env = os.environ.copy()
    env["LC_ALL"] = "C"

    re_retrieving = re.compile(r"Retrieving repository '([^']+)' metadata")
    re_uptodate = re.compile(r"Repository '([^']+)' is up to date\.")
    re_building = re.compile(r"Building repository '([^']+)' cache")
    re_skip = re.compile(r"(?:Skipping|Error retrieving|Timeout exceeded|Valid metadata not found).*?'([^']+)'")

    try:
        proc = subprocess.Popen(
            ["zypper", "--non-interactive", "--gpg-auto-import-keys", "refresh"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            m = re_retrieving.search(line)
            if m:
                mark_start(resolve_display(m.group(1)))
                continue
            m = re_uptodate.search(line)
            if m:
                mark_done(resolve_display(m.group(1)), "Up to date")
                continue
            m = re_building.search(line)
            if m:
                mark_done(resolve_display(m.group(1)), "Refreshed")
                continue
            m = re_skip.search(line)
            if m:
                disp = resolve_display(m.group(1))
                emit(f"LOG:[{disp}] {line}")
                mark_done(disp, "Skipped (unreachable)")
                continue
            if "error" in line.lower() or "warning" in line.lower():
                emit(f"LOG:{line}")
        proc.wait(timeout=300)
    except Exception as exc:
        emit(f"LOG:zypper refresh warning: {exc}")

    # Account for any repo refreshed cleanly or skipped via repo.refresh.delay cache
    for _, name in repos:
        if name not in finished:
            mark_done(name, "Up to date (cached)")


# Run single-stream zypper refresh AND parallel Flatpak remote refreshes simultaneously!
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    futs = [pool.submit(refresh_zypper_single_stream)]
    for rname, rtitle in fp_remotes:
        futs.append(pool.submit(refresh_flatpak_remote, rname, rtitle))
    for fut in futs:
        try:
            fut.result()
        except Exception as exc:
            emit(f"LOG:Refresh worker warning: {exc}")

step = next_step()
emit(f"STATUS:Analyzing Slowroll & 3rd party package updates (zypper dup)...")
seen = {}

# 1. Primary: zypper dup --dry-run (authoritative on openSUSE Slowroll)
try:
    res = subprocess.run(
        ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "dup", "--dry-run"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    xml_text = res.stdout.strip()
    idx = xml_text.find("<stream>")
    if idx >= 0:
        root = ET.fromstring(xml_text[idx:])
        for section in ("to-upgrade", "to-install", "to-change-vendor", "to-downgrade"):
            for node in root.findall(f".//{section}/solvable"):
                if node.attrib.get("type", "package") != "package":
                    continue
                name = node.attrib.get("name", "").strip()
                new_ver = node.attrib.get("edition", "").strip()
                old_ver = node.attrib.get("edition-old", "").strip()
                if not name or not new_ver:
                    continue
                ver_disp = f"{old_ver} -> {new_ver}" if old_ver and old_ver != new_ver else new_ver
                if section == "to-install" and not old_ver:
                    ver_disp = f"New ({new_ver})"
                seen[name] = ver_disp
except Exception as exc:
    emit(f"LOG:zypper dup check warning: {exc}")

# 2. Supplement: zypper list-updates
try:
    res = subprocess.run(
        ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "list-updates"],
        capture_output=True,
        text=True,
        timeout=90,
    )
    xml_text = res.stdout.strip()
    idx = xml_text.find("<stream>")
    if idx >= 0:
        root = ET.fromstring(xml_text[idx:])
        for node in root.findall(".//update"):
            if node.attrib.get("kind", "package") != "package":
                continue
            name = node.attrib.get("name", "").strip()
            new_ver = node.attrib.get("edition", "").strip()
            old_ver = node.attrib.get("edition-old", "").strip()
            if not name or not new_ver or name in seen:
                continue
            ver_disp = f"{old_ver} -> {new_ver}" if old_ver and old_ver != new_ver else new_ver
            seen[name] = ver_disp
except Exception as exc:
    emit(f"LOG:zypper list-updates warning: {exc}")

for name in sorted(seen.keys(), key=str.lower):
    emit(f"RPM_UPDATE|{name}|{seen[name]}")

# 3. Check system Flatpak updates as root (prevents any Flatpak Polkit password prompts!)
try:
    res = subprocess.run(
        ["flatpak", "remote-ls", "--system", "--updates", "--columns=name,application,version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    fp_sys_seen = set()
    for line in res.stdout.splitlines():
        cols = [c.strip() for c in line.split("\t")]
        if not cols or not cols[0]:
            continue
        app_id = cols[1] if len(cols) >= 2 and cols[1] else cols[0]
        if app_id in fp_sys_seen:
            continue
        fp_sys_seen.add(app_id)
        ver = cols[2] if len(cols) >= 3 and cols[2] else "Latest"
        emit(f"FP_SYS_UPDATE|{cols[0]}|{app_id}|{ver}")
except Exception as exc:
    emit(f"LOG:System Flatpak check warning: {exc}")
PYREFRESH
exit 0
REFRESH_UPD_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-refresh-repos.sh"

cat <<'POLKIT_UPD_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/actions/org.imagineos.updater.policy"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>ImagineOS Project</vendor>
  <vendor_url>https://imagineos.net</vendor_url>
  <action id="org.imagineos.updater.refresh">
    <description>Refresh ImagineOS Package Repositories</description>
    <message>Refresh system repository metadata and check for available updates.</message>
    <icon_name>system-software-update</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>yes</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-refresh-repos.sh</annotate>
  </action>
  <action id="org.imagineos.updater.apply">
    <description>Update ImagineOS System Packages</description>
    <message>Authentication is required to install ImagineOS system updates.</message>
    <icon_name>system-software-update</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-apply-updates.sh</annotate>
  </action>
</policyconfig>
POLKIT_UPD_EOF

# Polkit rules: read-only repo refresh & Flatpak appstream checks are passwordless for active local users;
# applying updates prompts ONCE (AUTH_ADMIN_KEEP) for active local wheel/admin sessions.
cat <<'POLKIT_UPD_RULES_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/rules.d/49-imagineos-updater.rules"
polkit.addRule(function(action, subject) {
    if ((action.id == "org.imagineos.updater.refresh" ||
         action.id == "org.freedesktop.Flatpak.appstream-update") &&
        subject.local && subject.active) {
        return polkit.Result.YES;
    }
    if (action.id == "org.imagineos.updater.apply" && subject.local && subject.active) {
        return polkit.Result.AUTH_ADMIN_KEEP;
    }
    return polkit.Result.NOT_HANDLED;
});
POLKIT_UPD_RULES_EOF

cat <<'UPDATER_GUI_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-updater"
#!/usr/bin/env python3
import os
import shutil
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPixmap
import json
import textwrap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class CheckUpdatesWorker(QThread):
    status_update = pyqtSignal(str)
    progress_update = pyqtSignal(int)
    repo_start = pyqtSignal(str, str)
    repo_done = pyqtSignal(str, str)
    log_line = pyqtSignal(str)
    finished_check = pyqtSignal(list, str)

    def __init__(self, refresh_repos=True):
        super().__init__()
        self.refresh_repos = refresh_repos
        self._proc = None

    def cancel(self):
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def run(self):
        updates = []
        rpm_seen = {}
        fp_sys_updates = []
        note = ""
        try:
            pkexec_bin = shutil.which("pkexec") or ("/usr/bin/pkexec" if os.path.exists("/usr/bin/pkexec") else None)
            if self.refresh_repos and pkexec_bin:
                self.status_update.emit("Refreshing zypper & Flatpak repositories...")
                proc = subprocess.Popen(
                    [pkexec_bin, "/usr/sbin/imagineos-refresh-repos.sh"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self._proc = proc
                assert proc.stdout is not None
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    if line.startswith("REPO_START|"):
                        parts = line.split("|")
                        if len(parts) >= 5:
                            name, rtype = parts[1], parts[2]
                            idx, tot = int(parts[3]), max(1, int(parts[4]))
                            pct = min(90, int((idx - 1) * 85 / tot) + 2)
                            self.repo_start.emit(name, rtype)
                            self.progress_update.emit(pct)
                            self.status_update.emit(f"Refreshing repository ({idx}/{tot}): {name}...")
                    elif line.startswith("REPO_DONE|"):
                        parts = line.split("|")
                        if len(parts) >= 5:
                            name, st = parts[1], parts[2]
                            idx, tot = int(parts[3]), max(1, int(parts[4]))
                            pct = min(92, int(idx * 85 / tot) + 2)
                            self.repo_done.emit(name, st)
                            self.progress_update.emit(pct)
                    elif line.startswith("STATUS:"):
                        self.status_update.emit(line[7:].strip())
                    elif line.startswith("RPM_UPDATE|"):
                        parts = line.split("|", 2)
                        if len(parts) == 3 and parts[1]:
                            rpm_seen[parts[1]] = parts[2]
                    elif line.startswith("FP_SYS_UPDATE|"):
                        parts = line.split("|", 3)
                        if len(parts) == 4 and parts[1]:
                            fp_sys_updates.append((parts[1], parts[2], parts[3]))
                    elif line.startswith("LOG:"):
                        txt = line[4:].strip()
                        if txt:
                            self.log_line.emit(txt)
                    elif line.strip():
                        self.log_line.emit(line.strip())
                rc = proc.wait()
                if rc != 0:
                    note = "Repository refresh completed with warnings; showing available updates."
            elif self.refresh_repos and not pkexec_bin:
                note = "pkexec not found; showing cached repository metadata."

            # Fallback non-root XML check if helper produced no RPMs
            if not rpm_seen:
                self.status_update.emit("Checking cached RPM package metadata...")
                try:
                    res = subprocess.run(
                        ["zypper", "--non-interactive", "--no-refresh", "--xmlout", "list-updates"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    xml_text = res.stdout.strip()
                    idx = xml_text.find("<stream>")
                    if idx >= 0:
                        root = ET.fromstring(xml_text[idx:])
                        for node in root.findall(".//update"):
                            if node.attrib.get("kind", "package") != "package":
                                continue
                            name = node.attrib.get("name", "").strip()
                            new_ver = node.attrib.get("edition", "").strip()
                            old_ver = node.attrib.get("edition-old", "").strip()
                            if name and new_ver:
                                rpm_seen[name] = f"{old_ver} -> {new_ver}" if old_ver and old_ver != new_ver else new_ver
                except Exception as exc:
                    if not note:
                        note = f"RPM check warning: {exc}"

            for name in sorted(rpm_seen.keys(), key=str.lower):
                updates.append((name, "System RPM", rpm_seen[name]))

            # Refresh user Flatpak appstream & check BOTH system and user Flatpak updates
            self.status_update.emit("Checking Flatpak & Flathub updates...")
            self.progress_update.emit(95)
            if self.refresh_repos and shutil.which("flatpak"):
                try:
                    self.repo_start.emit("User Flatpak Remotes", "Flatpak (User)")
                    fp_ref = subprocess.run(
                        ["flatpak", "update", "--appstream", "--user", "-y", "--noninteractive"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    self.repo_done.emit("User Flatpak Remotes", "Refreshed" if fp_ref.returncode == 0 else "Skipped")
                    if fp_ref.stdout.strip():
                        self.log_line.emit(fp_ref.stdout.strip())
                except Exception:
                    self.repo_done.emit("User Flatpak Remotes", "Skipped")

            fp_seen = set()
            for name, app_id, ver in fp_sys_updates:
                key = (app_id, "--system")
                if key not in fp_seen:
                    fp_seen.add(key)
                    updates.append((name, "Flatpak (System)", ver or "Latest"))

            if shutil.which("flatpak"):
                try:
                    res = subprocess.run(
                        ["flatpak", "remote-ls", "--user", "--updates", "--columns=name,application,version"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    for line in res.stdout.splitlines():
                        cols = [c.strip() for c in line.split("\t")]
                        if not cols or not cols[0]:
                            continue
                        app_id = cols[1] if len(cols) >= 2 and cols[1] else cols[0]
                        key = (app_id, "--user")
                        if key in fp_seen:
                            continue
                        fp_seen.add(key)
                        ver = cols[2] if len(cols) >= 3 and cols[2] else "Latest"
                        updates.append((cols[0], "Flatpak (User)", ver))
                except Exception:
                    pass

            # Check tracked user AppImages (shared registry with Chameleon Installer & imos-appimage)
            if os.path.exists("/usr/bin/imos-appimage"):
                self.status_update.emit("Checking tracked AppImages for updates...")
                try:
                    ai_res = subprocess.run(
                        ["/usr/bin/imos-appimage", "check"],
                        capture_output=True,
                        text=True,
                        timeout=45,
                    )
                    for line in ai_res.stdout.splitlines():
                        if line.startswith("APPIMAGE_UPDATE|"):
                            parts = line.split("|", 3)
                            if len(parts) >= 4 and parts[1]:
                                updates.append((parts[1], "AppImage (Tracked)", parts[3]))
                except Exception:
                    pass

            # Check bundled upstream GitHub apps (Euro-Office, Helium, ArtCraft, AM-GUI, BentoPDF)
            if os.path.exists("/usr/sbin/imagineos-update-github-apps.sh"):
                try:
                    gh_res = subprocess.run(
                        ["/usr/sbin/imagineos-update-github-apps.sh", "--check"],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    for line in gh_res.stdout.splitlines():
                        if line.startswith("GITHUB_APP_UPDATE|"):
                            parts = line.split("|", 3)
                            if len(parts) >= 4 and parts[1]:
                                updates.append((parts[1], "Bundled GitHub App", f"{parts[2]} -> {parts[3]}"))
                except Exception:
                    pass
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            note = f"Check warning: {exc}"

        self.progress_update.emit(100)
        self.finished_check.emit(updates, note)


class ConflictProbeWorker(QThread):
    finished_probe = pyqtSignal(list)

    def run(self):
        conflicts = []
        try:
            pkexec_bin = shutil.which("pkexec") or ("/usr/bin/pkexec" if os.path.exists("/usr/bin/pkexec") else None)
            if pkexec_bin:
                res = subprocess.run(
                    [pkexec_bin, "/usr/sbin/imagineos-refresh-repos.sh", "--check-conflicts"],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                for line in res.stdout.splitlines():
                    if line.startswith("CONFLICTS_JSON:"):
                        conflicts = json.loads(line[len("CONFLICTS_JSON:"):])
                        break
        except Exception:
            pass
        self.finished_probe.emit(conflicts)


class ConflictResolutionDialog(QDialog):
    def __init__(self, conflicts, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Resolve Package Conflicts — ImagineOS Updater")
        self.resize(740, 480)
        self.open_myrlyn_requested = False
        self._groups = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hdr = QLabel("Package Dependency Conflicts Detected")
        hdr.setStyleSheet("font-size: 13pt; font-weight: bold; color: #e9d5ff;")
        layout.addWidget(hdr)

        sub = QLabel(
            "Select how you want zypper to resolve each conflict below, or open Myrlyn for advanced package control."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a6adc8;")
        layout.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: 1px solid #313244; border-radius: 8px; background: #161128; }")
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(12)

        for idx, c in enumerate(conflicts, 1):
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #1e1e2e; border: 1px solid #43376e; border-radius: 8px; padding: 10px; }"
            )
            cl = QVBoxLayout(card)
            prob_txt = str(c.get("problem", ""))
            is_midsync = "nothing provides" in prob_txt.lower()
            plbl = QLabel(f"Conflict {idx}: {prob_txt}")
            plbl.setWordWrap(True)
            plbl.setStyleSheet("font-weight: bold; color: #f3ecff; border: none; padding: 0;")
            cl.addWidget(plbl)

            if is_midsync:
                hint = QLabel(
                    "Upstream repo mid-sync detected — keeping the current package version is recommended; "
                    "it will update automatically once the upstream mirror finishes syncing."
                )
                hint.setWordWrap(True)
                hint.setStyleSheet("color: #a6e3a1; font-size: 9pt; border: none; padding: 2px 0 4px 0;")
                cl.addWidget(hint)

            sols = c.get("solutions", [])

            def _sol_score(sol_obj):
                t = str(sol_obj.get("text", "")).lower()
                if "break " in t or "ignoring some of its dependencies" in t:
                    return -100
                if "deinstallation" in t or "remove " in t:
                    return -20
                if is_midsync and ("keep obsolete" in t or "do not install" in t or t.startswith("keep ")):
                    return 50
                if "keep obsolete" in t or "do not install" in t:
                    return 20
                return 10

            best_idx = 0
            if sols:
                best_idx = max(range(len(sols)), key=lambda i: _sol_score(sols[i]))

            grp = QButtonGroup(self)
            for s_idx, sol in enumerate(sols):
                wrapped = "\n".join(textwrap.fill(ln, width=80) for ln in str(sol["text"]).splitlines())
                low = str(sol["text"]).lower()
                badge = ""
                if s_idx == best_idx and is_midsync:
                    badge = "  [Recommended — safe mid-sync hold]"
                elif "break " in low or "ignoring some of its dependencies" in low:
                    badge = "  [Not recommended]"
                rb = QRadioButton(f"Solution {sol['num']}: {wrapped}{badge}")
                rb.setStyleSheet(
                    "color: #a6e3a1; font-weight: 600; border: none; padding: 2px;"
                    if (s_idx == best_idx and is_midsync)
                    else ("color: #f38ba8; border: none; padding: 2px;" if "Not recommended" in badge else "color: #cdd6f4; border: none; padding: 2px;")
                )
                rb.setProperty("sol_num", str(sol["num"]))
                if s_idx == best_idx:
                    rb.setChecked(True)
                grp.addButton(rb)
                cl.addWidget(rb)
            self._groups.append(grp)
            inner_layout.addWidget(card)

        inner_layout.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        chameleon_btn = QPushButton("Open in Chameleon")
        chameleon_btn.clicked.connect(self._on_myrlyn)
        btn_row.addWidget(chameleon_btn)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        apply_btn = QPushButton("Apply Solutions & Install")
        apply_btn.setObjectName("primaryBtn")
        apply_btn.clicked.connect(self.accept)
        btn_row.addWidget(apply_btn)
        layout.addLayout(btn_row)

    def _on_myrlyn(self):
        self.open_myrlyn_requested = True
        self.reject()

    def selected_solutions(self):
        out = []
        for grp in self._groups:
            btn = grp.checkedButton()
            out.append(btn.property("sol_num") if btn else "1")
        return out


class ServiceRestartWorker(QThread):
    result_line = pyqtSignal(str, bool, str)
    done = pyqtSignal(int, int)

    def __init__(self, services: list[str]):
        super().__init__()
        self.services = services

    def run(self):
        ok_cnt = 0
        fail_cnt = 0
        pkexec_bin = shutil.which("pkexec") or "/usr/bin/pkexec"
        cmd = [pkexec_bin, "/usr/sbin/imagineos-apply-updates.sh", "--restart-services"] + self.services
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if line.startswith("SVC_OK:"):
                    svc = line.split(":", 1)[1]
                    ok_cnt += 1
                    self.result_line.emit(svc, True, "Restarted")
                elif line.startswith("SVC_FAIL:"):
                    parts = line.split(":", 2)
                    svc = parts[1] if len(parts) > 1 else "?"
                    fail_cnt += 1
                    self.result_line.emit(svc, False, parts[2] if len(parts) > 2 else "Failed")
                elif line.startswith("SVC_SKIP:"):
                    parts = line.split(":", 2)
                    svc = parts[1] if len(parts) > 1 else "?"
                    self.result_line.emit(svc, False, "Requires reboot")
            proc.wait()
        except Exception as exc:
            fail_cnt += len(self.services) - ok_cnt
            self.result_line.emit("pkexec", False, str(exc))
        self.done.emit(ok_cnt, fail_cnt)


class PostUpdateActionDialog(QDialog):
    def __init__(self, post_info: dict, parent=None):
        super().__init__(parent)
        self.post_info = post_info
        self._svc_worker = None
        self.svc_checks: dict[str, tuple[QCheckBox, QLabel]] = {}
        self.app_checks: list[tuple[QCheckBox, dict, QLabel]] = []

        reboot_needed = bool(post_info.get("reboot_needed"))
        reboot_reason = post_info.get("reboot_reason", "")
        services = list(post_info.get("services") or [])
        apps = list(post_info.get("apps") or [])

        self.setWindowTitle("ImagineOS Updates Installed — Action Recommended")
        self.setMinimumWidth(560)
        self.setStyleSheet(
            "QDialog { background: #141122; color: #ece6ff; }"
            "QFrame#box { background: #1e1933; border: 1px solid #3c2f68; border-radius: 8px; }"
            "QLabel { color: #ece6ff; background: transparent; }"
            "QCheckBox { color: #e2d8ff; spacing: 8px; background: transparent; }"
            "QPushButton { background: #2c234d; color: #f3ecff; border: 1px solid #5b4399; border-radius: 6px; padding: 7px 14px; font-weight: 600; }"
            "QPushButton:hover { background: #3b2f68; }"
            "QPushButton#primary { background: #7c3aed; border-color: #a855f7; color: #ffffff; }"
            "QPushButton#primary:hover { background: #9333ea; }"
            "QPushButton#danger { background: #9333ea; border-color: #c084fc; color: #ffffff; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        if reboot_needed:
            rb_box = QFrame()
            rb_box.setObjectName("box")
            rb_lay = QVBoxLayout(rb_box)
            rb_lay.setContentsMargins(14, 12, 14, 12)
            rb_lay.setSpacing(6)
            rb_t = QLabel("System Reboot Recommended")
            rb_t.setStyleSheet("font-size: 12pt; font-weight: bold; color: #d8b4fe;")
            rb_lay.addWidget(rb_t)
            rb_d = QLabel(reboot_reason or "Core system or kernel packages were updated. Reboot to activate all changes cleanly.")
            rb_d.setWordWrap(True)
            rb_d.setStyleSheet("color: #c4b5e0;")
            rb_lay.addWidget(rb_d)
            root.addWidget(rb_box)

        if services:
            sv_box = QFrame()
            sv_box.setObjectName("box")
            sv_lay = QVBoxLayout(sv_box)
            sv_lay.setContentsMargins(14, 12, 14, 12)
            sv_lay.setSpacing(6)
            sv_t = QLabel(f"Background Services Using Updated Libraries ({len(services)})")
            sv_t.setStyleSheet("font-size: 10.5pt; font-weight: bold; color: #e9d5ff;")
            sv_lay.addWidget(sv_t)
            sv_sub = QLabel("Optional: restart selected services now so they pick up newly installed libraries without waiting for a reboot.")
            sv_sub.setWordWrap(True)
            sv_sub.setStyleSheet("color: #a99bc9; font-size: 9pt;")
            sv_lay.addWidget(sv_sub)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setMaximumHeight(160)
            scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            ilay = QVBoxLayout(inner)
            ilay.setContentsMargins(2, 2, 2, 2)
            ilay.setSpacing(4)
            for svc in services:
                row = QHBoxLayout()
                cb = QCheckBox(f"{svc}.service")
                cb.setChecked(True)
                st = QLabel("pending")
                st.setStyleSheet("color: #a99bc9; font-size: 8.8pt;")
                row.addWidget(cb)
                row.addStretch(1)
                row.addWidget(st)
                ilay.addLayout(row)
                self.svc_checks[svc] = (cb, st)
            ilay.addStretch(1)
            scroll.setWidget(inner)
            sv_lay.addWidget(scroll)

            sv_btn_row = QHBoxLayout()
            self.restart_svcs_btn = QPushButton("Restart Selected Services")
            self.restart_svcs_btn.clicked.connect(self.on_restart_services)
            sv_btn_row.addWidget(self.restart_svcs_btn)
            self.svc_summary_lbl = QLabel("")
            self.svc_summary_lbl.setStyleSheet("color: #c4b5fd; font-size: 9pt;")
            sv_btn_row.addWidget(self.svc_summary_lbl)
            sv_btn_row.addStretch(1)
            sv_lay.addLayout(sv_btn_row)
            root.addWidget(sv_box)

        if apps:
            ap_box = QFrame()
            ap_box.setObjectName("box")
            ap_lay = QVBoxLayout(ap_box)
            ap_lay.setContentsMargins(14, 12, 14, 12)
            ap_lay.setSpacing(6)
            ap_t = QLabel(f"Running Applications Using Updated Libraries ({len(apps)})")
            ap_t.setStyleSheet("font-size: 10.5pt; font-weight: bold; color: #e9d5ff;")
            ap_lay.addWidget(ap_t)
            ap_sub = QLabel("Optional: close selected apps (save your work first!) so they reload updated libraries next time you open them.")
            ap_sub.setWordWrap(True)
            ap_sub.setStyleSheet("color: #a99bc9; font-size: 9pt;")
            ap_lay.addWidget(ap_sub)

            ascroll = QScrollArea()
            ascroll.setWidgetResizable(True)
            ascroll.setMaximumHeight(130)
            ascroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
            ainner = QWidget()
            ainner.setStyleSheet("background: transparent;")
            alay = QVBoxLayout(ainner)
            alay.setContentsMargins(2, 2, 2, 2)
            alay.setSpacing(4)
            for app_item in apps:
                row = QHBoxLayout()
                cb = QCheckBox(f"{app_item['name']} (PID {', '.join(app_item['pids'])})")
                cb.setChecked(False)
                st = QLabel("running")
                st.setStyleSheet("color: #a99bc9; font-size: 8.8pt;")
                row.addWidget(cb)
                row.addStretch(1)
                row.addWidget(st)
                alay.addLayout(row)
                self.app_checks.append((cb, app_item, st))
            alay.addStretch(1)
            ascroll.setWidget(ainner)
            ap_lay.addWidget(ascroll)

            ap_btn_row = QHBoxLayout()
            self.close_apps_btn = QPushButton("Close Selected Apps")
            self.close_apps_btn.clicked.connect(self.on_close_apps)
            ap_btn_row.addWidget(self.close_apps_btn)
            ap_btn_row.addStretch(1)
            ap_lay.addLayout(ap_btn_row)
            root.addWidget(ap_box)

        # Bottom action buttons
        btns = QHBoxLayout()
        btns.addStretch(1)
        if reboot_needed:
            later_btn = QPushButton("Reboot Later")
            later_btn.clicked.connect(self.accept)
            btns.addWidget(later_btn)
            rb_btn = QPushButton("Reboot Now")
            rb_btn.setObjectName("primary")
            rb_btn.clicked.connect(self.on_reboot_now)
            btns.addWidget(rb_btn)
        else:
            close_btn = QPushButton("Done")
            close_btn.setObjectName("primary")
            close_btn.clicked.connect(self.accept)
            btns.addWidget(close_btn)
        root.addLayout(btns)

    def on_restart_services(self):
        selected = [svc for svc, (cb, _st) in self.svc_checks.items() if cb.isChecked()]
        if not selected:
            self.svc_summary_lbl.setText("No services selected.")
            return
        self.restart_svcs_btn.setEnabled(False)
        self.svc_summary_lbl.setText("Restarting selected services...")
        w = ServiceRestartWorker(selected)
        w.result_line.connect(self._on_svc_line)
        w.done.connect(self._on_svc_done)
        self._svc_worker = w
        w.start()

    def _on_svc_line(self, svc: str, ok: bool, txt: str):
        if svc in self.svc_checks:
            _cb, st = self.svc_checks[svc]
            st.setText(f"✓ {txt}" if ok else f"✗ {txt}")
            st.setStyleSheet(f"color: {'#4ade80' if ok else '#f87171'}; font-size: 8.8pt; font-weight: 600;")

    def _on_svc_done(self, ok_cnt: int, fail_cnt: int):
        self.restart_svcs_btn.setEnabled(True)
        self.svc_summary_lbl.setText(f"Done: {ok_cnt} restarted" + (f", {fail_cnt} skipped/failed" if fail_cnt else "."))

    def on_close_apps(self):
        import signal
        for cb, item, st in self.app_checks:
            if not cb.isChecked():
                continue
            closed = 0
            for pid_s in item["pids"]:
                try:
                    os.kill(int(pid_s), signal.SIGTERM)
                    closed += 1
                except Exception:
                    pass
            if closed:
                st.setText("✓ Close signal sent")
                st.setStyleSheet("color: #4ade80; font-size: 8.8pt; font-weight: 600;")
                cb.setChecked(False)
            else:
                st.setText("Already closed")

    def on_reboot_now(self):
        # Prefer clean KDE Plasma 6 session shutdown/reboot; fallback to systemctl reboot
        qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
        if qdbus:
            r = subprocess.run(
                [qdbus, "org.kde.Shutdown", "/Shutdown", "logoutAndReboot"],
                capture_output=True,
                text=True,
            )
            if r.returncode == 0:
                self.accept()
                return
        subprocess.Popen(["systemctl", "reboot"], start_new_session=True)
        self.accept()


class ApplyUpdatesWorker(QThread):
    progress = pyqtSignal(int, str)
    log_line = pyqtSignal(str)
    finished_apply = pyqtSignal(bool, dict, str)

    def __init__(self, solutions=None):
        super().__init__()
        self._proc = None
        self.solutions = solutions or []

    def cancel(self):
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def run(self):
        post_info = {
            "reboot_needed": False,
            "reboot_reason": "",
            "services": [],
            "apps": [],
        }
        try:
            pkexec_bin = shutil.which("pkexec") or ("/usr/bin/pkexec" if os.path.exists("/usr/bin/pkexec") else None)
            if not pkexec_bin:
                self.finished_apply.emit(False, post_info, "pkexec is missing — please run 'sudo zypper in pkexec'.")
                return
            cmd = [pkexec_bin, "/usr/sbin/imagineos-apply-updates.sh"]
            if self.solutions:
                cmd.append("--solutions=" + ",".join(self.solutions))
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self._proc = proc
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if line.startswith("PROGRESS:"):
                    parts = line.split(":", 2)
                    if len(parts) == 3:
                        try:
                            self.progress.emit(int(parts[1]), parts[2])
                        except ValueError:
                            pass
                elif line == "REBOOT_RECOMMENDED=1":
                    post_info["reboot_needed"] = True
                elif line.startswith("REBOOT_REASON:"):
                    post_info["reboot_reason"] = line.split(":", 1)[1].strip()
                elif line.startswith("RESTART_SERVICE:"):
                    svc = line.split(":", 1)[1].strip()
                    if svc and svc not in post_info["services"]:
                        post_info["services"].append(svc)
                elif line.startswith("RESTART_APP:"):
                    parts = line.split(":", 1)[1].split("|")
                    if len(parts) >= 3:
                        post_info["apps"].append({
                            "name": parts[0].strip(),
                            "pids": [x for x in parts[1].split(",") if x.strip()],
                            "user": parts[2].strip(),
                        })
                else:
                    self.log_line.emit(line)
            rc = proc.wait()
            if rc != 0:
                self.finished_apply.emit(False, post_info, f"Update cancelled or returned code {rc}.")
                return

            if shutil.which("flatpak"):
                self.progress.emit(90, "Updating user Flatpak applications...")
                fp = subprocess.run(
                    ["flatpak", "update", "--user", "-y", "--noninteractive"],
                    capture_output=True,
                    text=True,
                )
                if fp.stdout.strip():
                    self.log_line.emit(fp.stdout.strip())
            if os.path.exists("/usr/bin/imos-appimage"):
                self.progress.emit(95, "Updating tracked user AppImages...")
                ai = subprocess.run(
                    ["/usr/bin/imos-appimage", "update"],
                    capture_output=True,
                    text=True,
                )
                if ai.stdout.strip():
                    self.log_line.emit(ai.stdout.strip())
            self.progress.emit(100, "All updates installed successfully!")
            self.finished_apply.emit(True, post_info, "Your ImagineOS system is up to date.")
        except Exception as exc:
            self.log_line.emit(traceback.format_exc())
            self.finished_apply.emit(False, post_info, str(exc))


class ImagineOSUpdaterWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ImagineOS System Updater")
        self.resize(820, 560)
        self.setMinimumSize(680, 460)
        for icon_path in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(icon_path):
                self.setWindowIcon(QIcon(icon_path))
                break

        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #1e1e2e;
                color: #cdd6f4;
                font-family: "Noto Sans", sans-serif;
                font-size: 10pt;
            }
            QTableWidget {
                background-color: #181825;
                alternate-background-color: #202033;
                border: 1px solid #313244;
                border-radius: 8px;
                gridline-color: #313244;
                selection-background-color: #6d28d9;
            }
            QHeaderView::section {
                background-color: #242438;
                color: #c084fc;
                padding: 6px 10px;
                border: none;
                font-weight: bold;
            }
            QPushButton {
                background-color: #313244;
                color: #cdd6f4;
                border: 1px solid #45475a;
                border-radius: 6px;
                padding: 7px 14px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #3b1f6e;
                border-color: #7c3aed;
            }
            QPushButton#primaryBtn {
                background-color: #7c3aed;
                color: #ffffff;
                border: 1px solid #9333ea;
            }
            QPushButton#primaryBtn:hover {
                background-color: #8b5cf6;
            }
            QPushButton:disabled {
                background-color: #242438;
                color: #6c7086;
                border-color: #313244;
            }
            QProgressBar {
                background-color: #181825;
                border: 1px solid #313244;
                border-radius: 6px;
                text-align: center;
                color: #ffffff;
                height: 20px;
            }
            QProgressBar::chunk {
                background-color: #7c3aed;
                border-radius: 5px;
            }
            QPlainTextEdit {
                background-color: #11111b;
                color: #a6adc8;
                border: 1px solid #313244;
                border-radius: 6px;
                font-family: "Hack", monospace;
                font-size: 9pt;
            }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # Header
        hdr_row = QHBoxLayout()
        logo_lbl = QLabel()
        for icon_path in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(icon_path):
                logo_lbl.setPixmap(QPixmap(icon_path).scaled(42, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                break
        hdr_row.addWidget(logo_lbl)
        title_box = QVBoxLayout()
        title_lbl = QLabel("ImagineOS System Updater")
        title_lbl.setStyleSheet("font-size: 15pt; font-weight: bold; color: #e9d5ff;")
        self.status_lbl = QLabel("Starting repository refresh...")
        self.status_lbl.setStyleSheet("color: #a6adc8;")
        title_box.addWidget(title_lbl)
        title_box.addWidget(self.status_lbl)
        hdr_row.addLayout(title_box, 1)
        layout.addLayout(hdr_row)

        # Progress bar
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        # Dual-mode table: live Repo Refresh progress (Myrlyn-style) -> Available Updates list
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Repository", "Type", "Status"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        # Expandable details log
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(160)
        self.log_box.setVisible(False)
        layout.addWidget(self.log_box)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        self.details_btn = QPushButton("Show Details")
        self.details_btn.setCheckable(True)
        self.details_btn.toggled.connect(self.toggle_details)
        btn_row.addWidget(self.details_btn)

        self.chameleon_btn = QPushButton("Chameleon Store")
        self.chameleon_btn.clicked.connect(lambda _checked=False: self._launch_detached(["chameleon-installer"]))
        btn_row.addWidget(self.chameleon_btn)

        btn_row.addStretch(1)

        self.refresh_btn = QPushButton("Refresh Repos")
        self.refresh_btn.clicked.connect(lambda _checked=False: self.start_check(refresh_repos=True))
        btn_row.addWidget(self.refresh_btn)

        self.install_btn = QPushButton("Install All Updates")
        self.install_btn.setObjectName("primaryBtn")
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(lambda _checked=False: self.start_apply())
        btn_row.addWidget(self.install_btn)

        layout.addLayout(btn_row)
        self._workers = []
        self._active_worker = None
        self._repo_rows = {}
        QTimer.singleShot(100, lambda: self.start_check(refresh_repos=True))

    def _launch_detached(self, cmd):
        try:
            subprocess.Popen(cmd, start_new_session=True)
        except Exception as exc:
            self.log_box.appendPlainText(f"Could not launch {' '.join(cmd)}: {exc}")
            self.details_btn.setChecked(True)

    def _track_worker(self, w):
        self._workers.append(w)
        self._active_worker = w

        def _cleanup():
            if w in self._workers:
                self._workers.remove(w)
            if self._active_worker is w:
                self._active_worker = None
            w.deleteLater()

        w.finished.connect(_cleanup)

    def toggle_details(self, checked):
        self.log_box.setVisible(checked)
        self.details_btn.setText("Hide Details" if checked else "Show Details")

    def set_busy(self, busy, status_text):
        self.status_lbl.setText(status_text)
        self.refresh_btn.setEnabled(not busy)
        self.install_btn.setEnabled(not busy)

    def on_repo_start(self, name, rtype):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(rtype))
        st_item = QTableWidgetItem("Refreshing...")
        st_item.setForeground(QColor("#c084fc"))
        self.table.setItem(row, 2, st_item)
        self._repo_rows[name] = row
        self.table.scrollToBottom()

    def on_repo_done(self, name, status):
        row = self._repo_rows.get(name)
        if row is not None and row < self.table.rowCount():
            st_item = QTableWidgetItem(status)
            if status in ("Refreshed", "Up to date"):
                st_item.setForeground(QColor("#a6e3a1"))
            else:
                st_item.setForeground(QColor("#f9e2af"))
            self.table.setItem(row, 2, st_item)

    def start_check(self, refresh_repos=True):
        if self._active_worker is not None and self._active_worker.isRunning():
            return
        self.log_box.clear()
        self._repo_rows.clear()
        self.table.setRowCount(0)
        self.table.setHorizontalHeaderLabels(["Repository", "Type", "Status"])
        self.progress.setRange(0, 100)
        self.progress.setValue(2)
        self.set_busy(True, "Refreshing zypper & Flatpak repositories..." if refresh_repos else "Checking for system and Flatpak updates...")
        w = CheckUpdatesWorker(refresh_repos=refresh_repos)
        w.status_update.connect(self.status_lbl.setText)
        w.progress_update.connect(self.progress.setValue)
        w.repo_start.connect(self.on_repo_start)
        w.repo_done.connect(self.on_repo_done)
        w.log_line.connect(self.log_box.appendPlainText)
        w.finished_check.connect(self.on_check_done)
        self._track_worker(w)
        w.start()

    def on_check_done(self, updates, note):
        self.set_busy(False, "")
        self.progress.setValue(100)
        self.table.clearContents()
        self.table.setRowCount(0)
        self.table.setHorizontalHeaderLabels(["Package / Application", "Source", "Available Version"])
        self.table.setRowCount(len(updates))
        rpm_n = sum(1 for _, src, _ in updates if src == "System RPM")
        fp_n = sum(1 for _, src, _ in updates if src.startswith("Flatpak"))
        for row, (pkg, src, ver) in enumerate(updates):
            self.table.setItem(row, 0, QTableWidgetItem(pkg))
            self.table.setItem(row, 1, QTableWidgetItem(src))
            self.table.setItem(row, 2, QTableWidgetItem(ver))
        if updates:
            msg = f"{len(updates)} updates available ({rpm_n} System RPM, {fp_n} Flatpak)."
            self.install_btn.setEnabled(True)
        else:
            msg = "Your ImagineOS system is up to date! All zypper & Flatpak repos were checked."
            self.install_btn.setEnabled(False)
        if note:
            msg = f"{msg}  ({note})"
        self.status_lbl.setText(msg)

    def start_apply(self):
        if self._active_worker is not None and self._active_worker.isRunning():
            return
        self.log_box.clear()
        self.set_busy(True, "Checking for package dependency conflicts...")
        self.progress.setRange(0, 100)
        self.progress.setValue(8)
        pw = ConflictProbeWorker()
        pw.finished_probe.connect(self._on_conflict_probe_done)
        self._track_worker(pw)
        pw.start()

    def _on_conflict_probe_done(self, conflicts):
        solutions = []
        if conflicts:
            dlg = ConflictResolutionDialog(conflicts, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                solutions = dlg.selected_solutions()
            else:
                self.set_busy(False, "Update cancelled — resolve conflicts when ready.")
                self.progress.setValue(0)
                if dlg.open_myrlyn_requested:
                    self._launch_detached(["chameleon-installer"])
                return
        self.set_busy(True, "Authenticating and installing updates...")
        self.progress.setValue(15)
        w = ApplyUpdatesWorker(solutions=solutions)
        w.progress.connect(self.on_apply_progress)
        w.log_line.connect(self.log_box.appendPlainText)
        w.finished_apply.connect(self.on_apply_done)
        self._track_worker(w)
        w.start()

    def on_apply_progress(self, pct, msg):
        self.progress.setValue(pct)
        self.status_lbl.setText(msg)

    def closeEvent(self, event):
        # Gracefully stop any active QThread so Qt never aborts on exit
        for w in list(self._workers):
            if w.isRunning():
                if hasattr(w, "cancel"):
                    w.cancel()
                w.quit()
                w.wait(1000)
        super().closeEvent(event)

    def on_apply_done(self, ok, post_info, msg):
        self.set_busy(False, msg)
        self.progress.setValue(100 if ok else 0)
        if ok:
            reboot_needed = bool(post_info.get("reboot_needed")) if isinstance(post_info, dict) else bool(post_info)
            services = list(post_info.get("services") or []) if isinstance(post_info, dict) else []
            apps = list(post_info.get("apps") or []) if isinstance(post_info, dict) else []
            if reboot_needed:
                self.status_lbl.setText("Updates installed! A reboot is recommended to activate kernel/system updates.")
            elif services or apps:
                self.status_lbl.setText("Updates installed! Some services or apps can optionally be restarted.")
            QTimer.singleShot(300, lambda: self.start_check(refresh_repos=False))
            if reboot_needed or services or apps:
                dlg = PostUpdateActionDialog(post_info, parent=self)
                dlg.exec()
        else:
            self.details_btn.setChecked(True)


def _safe_excepthook(exc_type, exc_value, exc_tb):
    sys.stderr.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))


if __name__ == "__main__":
    # Route ImagineOS System Updater directly into Chameleon Installer's integrated Updater UI by default
    if "--legacy" not in sys.argv:
        cham_bin = shutil.which("chameleon-installer") or "/usr/bin/chameleon-installer"
        if os.path.isfile(cham_bin) and os.access(cham_bin, os.X_OK):
            os.execv(cham_bin, [cham_bin, "--updates"])
    sys.excepthook = _safe_excepthook
    app = QApplication(sys.argv)
    win = ImagineOSUpdaterWindow()
    win.show()
    sys.exit(app.exec())
UPDATER_GUI_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-updater"

# BentoPDF Offline Local Desktop App Launcher & Icon
if [[ -s "${PROJECT_DIR}/assets/bentopdf.png" ]]; then
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "${PROJECT_DIR}/assets/bentopdf.png" -resize 256x256 "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/bentopdf.png"
        "$IM_CMD" "${PROJECT_DIR}/assets/bentopdf.png" -resize 128x128 "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/bentopdf.png"
    else
        cp "${PROJECT_DIR}/assets/bentopdf.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/bentopdf.png"
    fi
    cp "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/bentopdf.png" "${OVERLAY_DIR}/usr/share/pixmaps/bentopdf.png"
fi

cat <<'BENTO_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-bentopdf"
#!/usr/bin/env python3
import functools
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = "/opt/bentopdf"
if not os.path.isdir(ROOT):
    sys.exit("BentoPDF files not found in /opt/bentopdf")

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("image/svg+xml", ".svg")

IMAGINEOS_BENTO_STYLE = r"""<style id="imagineos-purple-theme">
:root, html, body, body.lp {
  --lp-bg: #161128 !important;
  --lp-bg-2: #1e1e2e !important;
  --lp-bg-3: #2a2146 !important;
  --lp-well: #161128 !important;
  --lp-line: rgba(192, 132, 252, 0.18) !important;
  --lp-line-2: rgba(192, 132, 252, 0.34) !important;
  --lp-text: #f3ecff !important;
  --lp-text-2: #c4b5e0 !important;
  --lp-dim: #9283b8 !important;
  --lp-accent: #7c3aed !important;
  --lp-accent-hover: #6d28d9 !important;
  --lp-accent-2: #a855f7 !important;
  --lp-accent-3: #c084fc !important;
  --lp-white: #f3ecff !important;
  color-scheme: dark;
}
html, body {
  background-color: #161128 !important;
  color: #e6e1f5 !important;
}
body.lp ::selection, ::selection {
  background: rgba(124, 58, 237, 0.55) !important;
  color: #ffffff !important;
}
.lp-nav, header, nav {
  background-color: rgba(22, 17, 40, 0.92) !important;
  border-color: rgba(192, 132, 252, 0.22) !important;
}
.bg-gray-950, .bg-zinc-950, .bg-neutral-950, .bg-slate-950 {
  background-color: #120e21 !important;
}
.bg-gray-900, .bg-zinc-900, .bg-neutral-900, .bg-slate-900 {
  background-color: #161128 !important;
}
.bg-gray-800, .bg-zinc-800, .bg-neutral-800, .bg-slate-800 {
  background-color: #1e1e2e !important;
}
.bg-gray-700, .bg-zinc-700, .bg-neutral-700, .bg-slate-700 {
  background-color: #2a2146 !important;
}
.border-gray-800, .border-gray-700, .border-gray-600, .border-slate-700 {
  border-color: rgba(192, 132, 252, 0.25) !important;
}
.bg-indigo-600, .bg-blue-600, .hover\:bg-indigo-700:hover {
  background-color: #7c3aed !important;
}
.bg-indigo-700, .bg-blue-700, .bg-indigo-600:hover {
  background-color: #6d28d9 !important;
}
.text-indigo-400, .text-indigo-300, .text-blue-400 {
  color: #c084fc !important;
}
.text-indigo-500, .text-indigo-600 {
  color: #a855f7 !important;
}
.border-indigo-500, .border-indigo-600, .focus\:border-indigo-500:focus {
  border-color: #a855f7 !important;
}
.ring-indigo-500, .focus\:ring-indigo-500:focus {
  --tw-ring-color: #a855f7 !important;
}
</style>""".encode("utf-8")


class BentoHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            index_path = os.path.join(path, "index.html")
            if os.path.isfile(index_path):
                path = index_path
        if os.path.isfile(path) and path.lower().endswith(".html"):
            try:
                raw = open(path, "rb").read()
                if b"</head>" in raw:
                    raw = raw.replace(b"</head>", IMAGINEOS_BENTO_STYLE + b"</head>", 1)
                else:
                    raw = raw + IMAGINEOS_BENTO_STYLE
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            except Exception:
                pass
        super().do_GET()

    def log_message(self, format, *args):
        pass


handler = functools.partial(BentoHandler, directory=ROOT)
server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
port = server.server_address[1]
t = threading.Thread(target=server.serve_forever, daemon=True)
t.start()

url = f"http://127.0.0.1:{port}/"
profile_dir = os.path.expanduser("~/.local/share/imagineos-bentopdf")
os.makedirs(profile_dir, exist_ok=True)

helium = shutil.which("helium") or ("/opt/helium/helium" if os.path.exists("/opt/helium/helium") else None)
try:
    if helium:
        subprocess.run([helium, f"--app={url}", "--class=bentopdf", "--force-dark-mode", "--disable-extensions", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={profile_dir}"])
    elif shutil.which("librewolf"):
        subprocess.run(["librewolf", "--new-window", url])
    else:
        subprocess.run(["xdg-open", url])
finally:
    server.shutdown()
BENTO_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-bentopdf"

cat <<'BENTO_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/bentopdf.desktop"
[Desktop Entry]
Type=Application
Name=BentoPDF
GenericName=Offline PDF Toolkit
Comment=Privacy-first offline PDF editor, merger, splitter, converter and OCR toolkit
Exec=/usr/bin/imagineos-bentopdf
Icon=bentopdf
Terminal=false
StartupWMClass=bentopdf
Categories=Office;Utility;
StartupNotify=true
BENTO_DESK_EOF

# ArtCraft Launcher AppImage Desktop Integration & Official Icon
if [[ -s "${PROJECT_DIR}/assets/artcraft-launcher.png" ]]; then
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "${PROJECT_DIR}/assets/artcraft-launcher.png" -resize 256x256 "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/artcraft-launcher.png"
        "$IM_CMD" "${PROJECT_DIR}/assets/artcraft-launcher.png" -resize 128x128 "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/artcraft-launcher.png"
    else
        cp "${PROJECT_DIR}/assets/artcraft-launcher.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/artcraft-launcher.png"
    fi
    cp "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/artcraft-launcher.png" "${OVERLAY_DIR}/usr/share/pixmaps/artcraft-launcher.png"
fi

cat <<'ARTCRAFT_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-artcraft"
#!/usr/bin/env bash
# Prevent duplicate user-level desktop entry (already integrated system-wide)
export ARTCRAFT_LAUNCHER_NO_DESKTOP_INTEGRATION=1

# Inside VMs (VirtualBox VMSVGA / QEMU), wgpu Wayland/hardware swapchains render black;
# fall back to crisp Mesa software OpenGL while leaving bare-metal GPUs at full hardware speed.
if systemd-detect-virt -q 2>/dev/null; then
    export WGPU_BACKEND="${WGPU_BACKEND:-gl}"
    export LIBGL_ALWAYS_SOFTWARE="${LIBGL_ALWAYS_SOFTWARE:-1}"
fi

exec /opt/appimages/ArtCraft-Launcher.AppImage "$@"
ARTCRAFT_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-artcraft"

cat <<'ARTCRAFT_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/artcraft-launcher.desktop"
[Desktop Entry]
Type=Application
Name=ArtCraft Launcher AIMG
GenericName=Craft App Suite Manager
Comment=Launch and manage the ArtCraft creative application suite (AppImage)
Exec=/usr/bin/imagineos-artcraft %U
Icon=artcraft-launcher
Terminal=false
StartupWMClass=ai.storyteller.artcraft-launcher
Categories=Graphics;Utility;
StartupNotify=true
X-Chameleon-Shortcut-Tagged=AIMG
X-Chameleon-Orig-Name=ArtCraft Launcher
ARTCRAFT_DESK_EOF

# AppImagePool AppImage Store smart launcher & icon (pinned to taskbar/panel!)
if [[ -s "${PROJECT_DIR}/assets/appimagepool.png" ]]; then
    cp "${PROJECT_DIR}/assets/appimagepool.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/128x128/apps/io.github.prateekmedia.appimagepool.png"
    cp "${PROJECT_DIR}/assets/appimagepool.png" "${OVERLAY_DIR}/usr/share/pixmaps/io.github.prateekmedia.appimagepool.png"
fi
cat <<'AIP_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-appimagepool"
#!/usr/bin/env bash
if [ -x /usr/bin/appimagepool ]; then
    exec /usr/bin/appimagepool "$@"
fi
if flatpak info io.github.prateekmedia.appimagepool >/dev/null 2>&1; then
    exec flatpak run io.github.prateekmedia.appimagepool "$@"
fi
exec konsole --title "Installing AppImagePool" -e bash -c '
    echo "Installing AppImagePool from Flathub..."
    flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
    if flatpak install --user -y flathub io.github.prateekmedia.appimagepool; then
        nohup flatpak run io.github.prateekmedia.appimagepool >/dev/null 2>&1 &
        sleep 1
    else
        echo "Could not install AppImagePool right now. Please check your internet connection and try again."
        read -rp "Press Enter to close..."
    fi
'
AIP_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-appimagepool"

cat <<'AIP_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/io.github.prateekmedia.appimagepool.desktop"
[Desktop Entry]
Type=Application
Name=AppImagePool FPAK
GenericName=AppImage Store
Comment=Browse, download, and manage AppImage applications
Exec=/usr/bin/imagineos-appimagepool
Icon=io.github.prateekmedia.appimagepool
Terminal=false
Categories=System;PackageManager;
StartupNotify=true
X-Chameleon-Shortcut-Tagged=FPAK
X-Chameleon-Orig-Name=AppImagePool
AIP_DESK_EOF

# AM-GUI (Application Menu ONLY — not pinned to taskbar/panel)
if [[ -s "${PROJECT_DIR}/assets/am-gui.png" ]]; then
    if [[ -n "$IM_CMD" ]]; then
        "$IM_CMD" "${PROJECT_DIR}/assets/am-gui.png" -resize 256x256 "PNG32:${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/am-gui.png"
    else
        cp "${PROJECT_DIR}/assets/am-gui.png" "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/am-gui.png"
    fi
    cp "${OVERLAY_DIR}/usr/share/icons/hicolor/256x256/apps/am-gui.png" "${OVERLAY_DIR}/usr/share/pixmaps/am-gui.png"
fi

mkdir -p "${OVERLAY_DIR}/etc/skel/.config/AM-GUI" \
         "${OVERLAY_DIR}/etc/skel/.config/am-gui" \
         "${OVERLAY_DIR}/etc/skel/.local/share/AM" \
         "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0" \
         "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0"

cat <<'AMGUI_GPU_EOF' > "${OVERLAY_DIR}/etc/skel/.config/AM-GUI/gpu-pref.json"
{"disableGpu": true}
AMGUI_GPU_EOF
cp -f "${OVERLAY_DIR}/etc/skel/.config/AM-GUI/gpu-pref.json" "${OVERLAY_DIR}/etc/skel/.config/am-gui/gpu-pref.json"
touch "${OVERLAY_DIR}/etc/skel/.local/share/AM/disable-dependencies-prompt"

# System-Wide Consistent Dark-Purple Theme for GTK3, GTK4 & Libadwaita (Bazaar, AppImagePool, Gear Lever, rttx, Proton VPN, Trayscale, Flatpaks)
cat <<'GTK_SET_EOF' > "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/settings.ini"
[Settings]
gtk-application-prefer-dark-theme=1
gtk-theme-name=Breeze-Dark
gtk-icon-theme-name=breeze-dark
gtk-cursor-theme-name=breeze_cursors
gtk-font-name=Noto Sans 10
GTK_SET_EOF
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/settings.ini" "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/settings.ini"

cat <<'GTK4_CSS_EOF' > "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/gtk.css"
/* ImagineOS Unified Dark-Purple Theme for GTK4 & Libadwaita 1.6/1.7+ Apps (Bazaar, Baobab, Gear Lever, Flatpaks) */
:root {
    --accent-bg-color: #7c3aed;
    --accent-fg-color: #ffffff;
    --accent-color: #c084fc;
    --window-bg-color: #1e1e2e;
    --window-fg-color: #cdd6f4;
    --view-bg-color: #181825;
    --view-fg-color: #cdd6f4;
    --headerbar-bg-color: #161128;
    --headerbar-fg-color: #e9d5ff;
    --headerbar-border-color: rgba(192, 132, 252, 0.22);
    --sidebar-bg-color: #161128;
    --sidebar-fg-color: #cdd6f4;
    --secondary-sidebar-bg-color: #141024;
    --card-bg-color: #241d3a;
    --card-fg-color: #cdd6f4;
    --dialog-bg-color: #1e1834;
    --dialog-fg-color: #cdd6f4;
    --popover-bg-color: #1e1834;
    --popover-fg-color: #cdd6f4;
    --shade-color: rgba(10, 6, 20, 0.45);
}

/* Legacy GTK4 named color fallbacks */
@define-color accent_bg_color #7c3aed;
@define-color accent_fg_color #ffffff;
@define-color accent_color #c084fc;
@define-color window_bg_color #1e1e2e;
@define-color window_fg_color #cdd6f4;
@define-color view_bg_color #181825;
@define-color view_fg_color #cdd6f4;
@define-color headerbar_bg_color #161128;
@define-color headerbar_fg_color #e9d5ff;
@define-color headerbar_border_color rgba(192, 132, 252, 0.22);
@define-color sidebar_bg_color #161128;
@define-color sidebar_fg_color #cdd6f4;
@define-color secondary_sidebar_bg_color #141024;
@define-color card_bg_color #241d3a;
@define-color card_fg_color #cdd6f4;
@define-color dialog_bg_color #1e1834;
@define-color dialog_fg_color #cdd6f4;
@define-color popover_bg_color #1e1834;
@define-color popover_fg_color #cdd6f4;
@define-color shade_color rgba(10, 6, 20, 0.45);
GTK4_CSS_EOF

cat <<'GTK3_CSS_EOF' > "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/gtk.css"
/* ImagineOS Unified Dark-Purple Theme for GTK3 Apps (GNOME Disks, etc.) */
@define-color theme_selected_bg_color #7c3aed;
@define-color theme_selected_fg_color #ffffff;
@define-color accent_bg_color #7c3aed;
@define-color accent_color #c084fc;
@define-color theme_bg_color #1e1e2e;
@define-color theme_base_color #181825;
@define-color theme_fg_color #cdd6f4;
@define-color theme_text_color #cdd6f4;
@define-color headerbar_bg_color #161128;
@define-color headerbar_fg_color #e9d5ff;
@define-color borders #342a57;
@define-color unfocused_borders #2a2244;

window, dialog, messagedialog, .background {
    background-color: #1e1e2e;
    color: #cdd6f4;
}
headerbar, .titlebar {
    background-color: #161128;
    background-image: none;
    color: #e9d5ff;
    border-bottom: 1px solid #342a57;
}
list, treeview.view, iconview.view, textview text, .view {
    background-color: #181825;
    color: #cdd6f4;
}
list row:selected, treeview.view:selected, .view:selected, selection {
    background-color: #7c3aed;
    color: #ffffff;
}
entry, combobox button, spinbutton {
    background-color: #161128;
    color: #f3ecff;
    border: 1px solid #3c2f68;
}
entry:focus {
    border-color: #a855f7;
}
button {
    background-color: #261e40;
    background-image: none;
    color: #e6e1f5;
    border: 1px solid #3f3366;
}
button:hover {
    background-color: #352761;
    border-color: #a855f7;
}
button.suggested-action, button:checked {
    background-color: #7c3aed;
    color: #ffffff;
    border-color: #a855f7;
}
switch:checked, progressbar progress, scale highlight, checkbutton check:checked, radiobutton radio:checked {
    background-color: #7c3aed;
    border-color: #a855f7;
}
popover, popover.background, menu {
    background-color: #1e1834;
    color: #cdd6f4;
    border: 1px solid #3c2f68;
}
GTK3_CSS_EOF

mkdir -p "${OVERLAY_DIR}/etc/xdg/gtk-3.0" "${OVERLAY_DIR}/etc/xdg/gtk-4.0"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/settings.ini" "${OVERLAY_DIR}/etc/xdg/gtk-3.0/settings.ini"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/gtk.css" "${OVERLAY_DIR}/etc/xdg/gtk-3.0/gtk.css"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/settings.ini" "${OVERLAY_DIR}/etc/xdg/gtk-4.0/settings.ini"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/gtk.css" "${OVERLAY_DIR}/etc/xdg/gtk-4.0/gtk.css"

# Build-time / post-install AM-GUI extractor & patcher:
# 1) Extracts AM-GUI.AppImage into /opt/am-gui (fast launch, no FUSE mount)
# 2) Patches Node.js exec() maxBuffer to 50 MiB in src/main/appList.js (fixes 1.37 MB appman -l > 1 MiB bug!)
# 3) Applies ImagineOS Dark-Purple theme to AM-GUI style.css
cat <<'AMGUI_SETUP_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-setup-amgui.sh"
#!/usr/bin/env bash
set -euo pipefail

APPIMAGE="${1:-/opt/appimages/AM-GUI.AppImage}"
TARGET="/opt/am-gui"
[ -s "$APPIMAGE" ] || exit 0

TMP_EXT="$(mktemp -d)"
trap 'rm -rf "$TMP_EXT"' EXIT

(cd "$TMP_EXT" && "$APPIMAGE" --appimage-extract >/dev/null 2>&1)
[ -d "$TMP_EXT/squashfs-root" ] || exit 1

REAL_SRC="$(readlink -f "$TMP_EXT/squashfs-root")"
rm -rf "$TARGET"
mkdir -p "$TARGET"
cp -a "${REAL_SRC}/." "$TARGET/"
chmod -R a+rX "$TARGET" 2>/dev/null || true

RES_DIR="${TARGET}/bin/resources"
if [ -f "${RES_DIR}/app.asar" ]; then
    python3 - "${RES_DIR}" <<'PYASAR'
import json
import os
import shutil
import struct
import sys
from pathlib import Path

res_dir = Path(sys.argv[1])
asar_path = res_dir / "app.asar"
app_dir = res_dir / "app"
unpacked_dir = res_dir / "app.asar.unpacked"

data = asar_path.read_bytes()
hdr_len = struct.unpack("<I", data[12:16])[0]
hdr = json.loads(data[16:16 + hdr_len].decode("utf-8"))
base = 16 + hdr_len + ((4 - hdr_len % 4) % 4)

def extract(node, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    for name, entry in node.get("files", {}).items():
        target = dest / name
        if "files" in entry:
            extract(entry, target)
        elif entry.get("unpacked"):
            continue
        elif "link" in entry:
            try:
                if target.exists() or target.is_symlink():
                    target.unlink()
                target.symlink_to(entry["link"])
            except Exception:
                pass
        elif "offset" in entry and "size" in entry:
            off = base + int(entry["offset"])
            size = int(entry["size"])
            target.write_bytes(data[off:off + size])
            if entry.get("executable"):
                os.chmod(target, 0o755)

if app_dir.exists():
    shutil.rmtree(app_dir)
extract(hdr, app_dir)

if unpacked_dir.exists():
    shutil.copytree(unpacked_dir, app_dir, dirs_exist_ok=True)
    shutil.rmtree(unpacked_dir)

asar_path.unlink()

# Patch 1: Increase Node.js exec() maxBuffer to 50 MiB so appman -l (1.37+ MiB) never truncates!
applist = app_dir / "src" / "main" / "appList.js"
if applist.exists():
    s = applist.read_text(encoding="utf-8")
    s = s.replace(
        "exec(`${pm} -l`, { env: { ...process.env, XDG_CACHE_HOME: tmpDir1 } }",
        "exec(`${pm} -l`, { maxBuffer: 50 * 1024 * 1024, env: { ...process.env, XDG_CACHE_HOME: tmpDir1 } }",
    )
    s = s.replace(
        "exec(`${pm} -f`, { env: { ...process.env, XDG_CACHE_HOME: tmpDir2 } }",
        "exec(`${pm} -f`, { maxBuffer: 50 * 1024 * 1024, env: { ...process.env, XDG_CACHE_HOME: tmpDir2 } }",
    )
    applist.write_text(s, encoding="utf-8")

# Patch 2: Apply ImagineOS Dark-Purple Theme to AM-GUI style.css
style_css = app_dir / "style.css"
if style_css.exists():
    css = style_css.read_text(encoding="utf-8")
    if "/* ImagineOS Purple Theme */" not in css:
        css += """

/* ImagineOS Purple Theme */
:root,
body,
body.theme-dark,
[data-theme="dark"] {
  --bg: #161128 !important;
  --card: #1e1834 !important;
  --card-contrast: #271f42 !important;
  --border: #3b2d63 !important;
  --fg: #e6e1f5 !important;
  --muted: #b4acd0 !important;
  --primary: #7c3aed !important;
  --primary-600: #9333ea !important;
}

body.theme-dark .tab[aria-selected="true"],
.tab[aria-selected="true"],
.btn-primary,
button.primary {
  background-color: #7c3aed !important;
  border-color: #9333ea !important;
  color: #ffffff !important;
}

body.theme-dark .install-state-badge.installing,
.install-state-badge.installing {
  background: linear-gradient(135deg, #7c3aed, #9333ea) !important;
}

a, .link {
  color: #c084fc;
}
"""
        style_css.write_text(css, encoding="utf-8")
print("AMGUI_UNPACKED_AND_PATCHED_OK")
PYASAR
fi
chmod -R a+rX "$TARGET" 2>/dev/null || true
AMGUI_SETUP_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-setup-amgui.sh"

cat <<'AMGUI_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-am-gui"
#!/usr/bin/env bash
set -euo pipefail
# Ensure AppMan rootless config, modules, and zero-prompt flag exist for current user
mkdir -p "${HOME}/.config/appman" "${HOME}/Applications/appman/modules" "${HOME}/.local/share/AM" "${HOME}/.local/bin"
[ -f "${HOME}/.config/appman/appman-config" ] || printf 'Applications\n' > "${HOME}/.config/appman/appman-config"
touch "${HOME}/.local/share/AM/disable-dependencies-prompt"
if [ -d /etc/skel/Applications/appman/modules ] && [ -z "$(ls -A "${HOME}/Applications/appman/modules" 2>/dev/null || true)" ]; then
    cp -a /etc/skel/Applications/appman/modules/. "${HOME}/Applications/appman/modules/" 2>/dev/null || true
fi
case ":${PATH}:" in
    *":${HOME}/.local/bin:"*) ;;
    *) export PATH="${HOME}/.local/bin:${PATH}" ;;
esac
for d in "${HOME}/.config/AM-GUI" "${HOME}/.config/am-gui"; do
    mkdir -p "$d"
    [ -f "$d/gpu-pref.json" ] || printf '{"disableGpu": true}\n' > "$d/gpu-pref.json"
done
if [ -x /opt/am-gui/AppRun ]; then
    exec /opt/am-gui/AppRun --no-sandbox --disable-gpu "$@"
else
    exec /opt/appimages/AM-GUI.AppImage --no-sandbox --disable-gpu "$@"
fi
AMGUI_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-am-gui"

cat <<'AMGUI_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/am-gui.desktop"
[Desktop Entry]
Type=Application
Name=AM-GUI AIMG
GenericName=AM / AppMan Package Manager
Comment=Graphical frontend for AM & AppMan portable AppImage database
Exec=/usr/bin/imagineos-am-gui %U
Icon=am-gui
Terminal=false
StartupWMClass=am-gui
Categories=System;PackageManager;
StartupNotify=true
X-Chameleon-Shortcut-Tagged=AIMG
X-Chameleon-Orig-Name=AM-GUI
AMGUI_DESK_EOF

# Cockpit Web Console Branding (ImagineOS Purple + Dark Mode) & Helium Progressive Web App Launcher
mkdir -p "${OVERLAY_DIR}/etc/cockpit" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}"
cat <<COCKPIT_CONF_EOF > "${OVERLAY_DIR}/etc/cockpit/cockpit.conf"
[WebService]
LoginTitle = ${DISTRO_NAME} System Console
AllowUnencrypted = true
COCKPIT_CONF_EOF

# Bind Cockpit strictly to 127.0.0.1:9090 so it is NEVER exposed to LAN or public Wi-Fi!
mkdir -p "${OVERLAY_DIR}/etc/systemd/system/cockpit.socket.d"
cat <<'COCKPIT_LOCAL_EOF' > "${OVERLAY_DIR}/etc/systemd/system/cockpit.socket.d/10-imagineos-localhost.conf"
[Socket]
ListenStream=
ListenStream=127.0.0.1:9090
ListenStream=[::1]:9090
COCKPIT_LOCAL_EOF

if [[ -s "${LOGO_PNG:-}" ]]; then
    cp -f "${LOGO_PNG}" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/logo.png"
    cp -f "${LOGO_PNG}" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/apple-touch-icon.png"
    cp -f "${LOGO_PNG}" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/favicon.ico"
elif [[ -s "${PROJECT_DIR}/assets/logo.png" ]]; then
    cp -f "${PROJECT_DIR}/assets/logo.png" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/logo.png"
    cp -f "${PROJECT_DIR}/assets/logo.png" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/apple-touch-icon.png"
    cp -f "${PROJECT_DIR}/assets/logo.png" "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/favicon.ico"
fi

cat <<'COCKPIT_CSS_EOF' > "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/branding.css"
/* ImagineOS Cockpit Branding — Purple Accent (#7c3aed) & Dark Mode */
:root,
html,
.pf-v5-theme-dark,
.pf-v6-theme-dark {
    color-scheme: dark;
    --color-primary: #9333ea !important;
    --color-primary-active: #7c3aed !important;
    --color-link: #c084fc !important;
    --color-link-active: #d8b4fe !important;
    --ct-color-host-accent: #7c3aed !important;
    --pf-t--global--color--brand--100: #9333ea !important;
    --pf-t--global--color--brand--200: #7c3aed !important;
    --pf-t--global--color--brand--300: #6d28d9 !important;
    --pf-t--global--color--brand--default: #7c3aed !important;
    --pf-t--global--color--brand--hover: #9333ea !important;
    --pf-t--global--color--brand--clicked: #6d28d9 !important;
    --pf-t--global--dark--color--brand--100: #c084fc !important;
    --pf-t--global--dark--color--brand--200: #9333ea !important;
    --pf-t--global--dark--color--brand--300: #7c3aed !important;
    --pf-t--global--text--color--link--default: #c084fc !important;
    --pf-t--global--text--color--link--hover: #d8b4fe !important;
    --pf-t--global--border--color--brand--default: #7c3aed !important;
    --pf-t--global--border--color--brand--hover: #9333ea !important;
    --pf-t--global--border--color--brand--clicked: #c084fc !important;
    --pf-t--global--border--color--clicked: #9333ea !important;
}

#badge {
    inline-size: 5em;
    block-size: 5em;
    background-image: url("logo.png");
    background-size: contain;
    background-repeat: no-repeat;
}

#brand::before {
    content: "ImagineOS";
    color: #e9d5ff;
}

#index-brand {
    font-weight: bold;
    color: #e9d5ff;
}

#index-brand::before {
    content: "ImagineOS";
}

body.login-pf {
    background-color: #11111b !important;
    background-image:
        radial-gradient(circle at 75% 35%, rgba(124, 58, 237, 0.34), transparent 55%),
        radial-gradient(circle at 20% 80%, rgba(147, 51, 234, 0.24), transparent 50%) !important;
}

.login-pf .btn-primary,
.pf-v5-c-button.pf-m-primary,
.pf-v6-c-button.pf-m-primary {
    background-color: #7c3aed !important;
    border-color: #9333ea !important;
}

.login-pf .btn-primary:hover,
.pf-v5-c-button.pf-m-primary:hover,
.pf-v6-c-button.pf-m-primary:hover {
    background-color: #9333ea !important;
}

/* ImagineOS custom Cockpit login copy (removes "server" wording cleanly via pure CSS) */
#login-note {
    font-size: 0 !important;
    line-height: 1.4;
}
#login-note::after {
    content: "Log in with your ImagineOS Login.";
    font-size: 1rem;
    color: #d8b4fe;
}
#login-details label.control-label {
    font-size: 0 !important;
}
#login-details label.control-label #server-name {
    font-size: 0.9rem !important;
    color: #c4b5e0 !important;
}
COCKPIT_CSS_EOF

cat <<'COCKPIT_OVR_EOF' > "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/css-overrides.css"
/* ImagineOS Cockpit Full Application Theme Override — Replaces SUSE Green with ImagineOS Purple + Dark Mode */
:root,
html,
.pf-v5-theme-dark,
.pf-v6-theme-dark {
    color-scheme: dark;
    --ImagineDeep: #161128;
    --ImagineSurface: #1e1834;
    --ImaginePurple: #7c3aed;
    --ImaginePurpleDark: #6d28d9;
    --ImaginePurpleHover: #9333ea;
    --ImagineLavender: #c084fc;
    --ImagineText: #e9d5ff;

    /* Replace login.css & SUSE green tokens completely */
    --color-primary: var(--ImaginePurpleHover) !important;
    --color-primary-active: var(--ImaginePurple) !important;
    --color-link: var(--ImagineLavender) !important;
    --color-link-active: var(--ImagineText) !important;
    --ct-color-host-accent: var(--ImaginePurple) !important;

    /* PatternFly v5/v6 global & dark-theme brand tokens */
    --pf-global--BackgroundColor--dark-100: var(--ImagineDeep) !important;
    --pf-global--BackgroundColor--light-100: var(--ImaginePurple) !important;
    --pf-v5-global--primary-color--100: var(--ImaginePurple) !important;
    --pf-v5-global--primary-color--200: var(--ImaginePurpleHover) !important;
    --pf-v5-global--link--Color: var(--ImagineLavender) !important;
    --pf-v5-global--link--Color--hover: var(--ImagineText) !important;

    --pf-t--global--color--brand--100: var(--ImaginePurple) !important;
    --pf-t--global--color--brand--200: var(--ImaginePurpleDark) !important;
    --pf-t--global--color--brand--300: var(--ImaginePurpleDark) !important;
    --pf-t--global--color--brand--default: var(--ImaginePurple) !important;
    --pf-t--global--color--brand--hover: var(--ImaginePurpleHover) !important;
    --pf-t--global--color--brand--clicked: var(--ImaginePurpleDark) !important;
    --pf-t--global--color--brand--accent--default: var(--ImagineLavender) !important;
    --pf-t--global--color--brand--accent--hover: var(--ImagineText) !important;

    --pf-t--global--dark--color--brand--100: var(--ImagineLavender) !important;
    --pf-t--global--dark--color--brand--200: var(--ImaginePurpleHover) !important;
    --pf-t--global--dark--color--brand--300: var(--ImaginePurple) !important;

    --pf-t--global--text--color--brand--default: var(--ImagineLavender) !important;
    --pf-t--global--text--color--link--100: var(--ImagineLavender) !important;
    --pf-t--global--text--color--link--200: var(--ImaginePurpleHover) !important;
    --pf-t--global--text--color--link--300: var(--ImaginePurple) !important;
    --pf-t--global--text--color--link--default: var(--ImagineLavender) !important;
    --pf-t--global--text--color--link--hover: var(--ImagineText) !important;

    --pf-t--global--border--color--brand--default: var(--ImaginePurple) !important;
    --pf-t--global--border--color--brand--hover: var(--ImaginePurpleHover) !important;
    --pf-t--global--border--color--brand--clicked: var(--ImagineLavender) !important;
    --pf-t--global--border--color--clicked: var(--ImaginePurpleHover) !important;

    --pf-t--global--icon--color--brand--default: var(--ImagineLavender) !important;
    --pf-t--global--background--color--primary--default: #181426;
    --pf-t--global--background--color--secondary--default: #120f1e;
}

/* Sidebar, Host Selector, Top Bar & Navigation */
.sidebar,
#hosts-sel,
#topnav,
#sidebar-toggle,
.pf-v6-c-page__sidebar,
.pf-v6-c-masthead {
    background-color: var(--ImagineDeep) !important;
}

.page {
    background: linear-gradient(to bottom, var(--ImaginePurple), var(--ImaginePurple) 3px, transparent 3px) !important;
}

#nav-system .pf-v6-c-nav,
#hosts-sel .pf-v6-c-menu-toggle,
#topnav .pf-v6-c-menu-toggle,
#sidebar-toggle .ct-nav-toggle {
    --pf-t--global--text--color--regular: var(--ImagineText);
    --pf-t--global--text--color--subtle: #c4b5fd;
    --pf-v6-c-nav__link--m-current--Color: #ffffff;
    --pf-v6-c-nav__link--m-current--BackgroundColor: rgba(124, 58, 237, 0.28);
    --pf-v6-c-nav__link--hover--Color: var(--ImagineText);
    --pf-v6-c-nav__link--hover--BackgroundColor: rgba(124, 58, 237, 0.16);
    --pf-v6-c-menu-toggle--m-plain--Color: var(--ImagineText);
    --pf-t--global--icon--color--regular: #c4b5fd;
}

#nav-system .pf-v6-c-nav__link.pf-m-current::after,
#nav-system .pf-v6-c-nav__link.pf-m-current {
    border-inline-start-color: var(--ImagineLavender) !important;
}

#topnav .pf-v6-c-menu-toggle:is(:hover, :focus),
#topnav .pf-v6-c-menu-toggle:is(:hover, :focus) .pf-v6-c-icon__content {
    --pf-v6-c-menu-toggle--Color: #ffffff;
    --pf-v6-c-icon__content--Color: var(--ImagineLavender);
    background-color: rgba(124, 58, 237, 0.24) !important;
}

#super-user-indicator .pf-v6-c-button.ct-unlocked {
    --pf-v6-c-button--Color: var(--ImagineLavender) !important;
}

/* Primary Buttons, Switches, Toggles, Focus Rings & Usage Bars */
.pf-v6-c-button.pf-m-primary,
.pf-v5-c-button.pf-m-primary {
    --pf-v6-c-button--m-primary--BackgroundColor: var(--ImaginePurple) !important;
    --pf-v6-c-button--m-primary--hover--BackgroundColor: var(--ImaginePurpleHover) !important;
    background-color: var(--ImaginePurple) !important;
    border-color: var(--ImaginePurpleHover) !important;
}

.pf-v6-c-button.pf-m-primary:hover,
.pf-v5-c-button.pf-m-primary:hover {
    background-color: var(--ImaginePurpleHover) !important;
}

.pf-v6-c-switch__input:checked ~ .pf-v6-c-switch__toggle,
.pf-v5-c-switch__input:checked ~ .pf-v5-c-switch__toggle {
    background-color: var(--ImaginePurple) !important;
}

.usage-bar {
    --bg-color: var(--ImaginePurple) !important;
}

:focus-visible,
.form-control:focus {
    outline-color: var(--ImagineLavender) !important;
    border-color: var(--ImagineLavender) !important;
}

.pf-v6-c-form-control > select > option {
    background-color: var(--ImagineDeep);
}
COCKPIT_OVR_EOF

cat <<'COCKPIT_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-cockpit"
#!/usr/bin/env bash
set -euo pipefail

if ! systemctl is-active --quiet cockpit.socket 2>/dev/null; then
    pkexec systemctl enable --now cockpit.socket 2>/dev/null || true
    sleep 0.5
fi

URL="http://127.0.0.1:9090"
PROFILE_DIR="${HOME}/.local/share/imagineos-cockpit-pwa"
mkdir -p "${PROFILE_DIR}"

HELIUM_BIN="$(command -v helium || true)"
if [[ -z "${HELIUM_BIN}" && -x /opt/helium/helium ]]; then
    HELIUM_BIN="/opt/helium/helium"
fi

if [[ -n "${HELIUM_BIN}" ]]; then
    exec "${HELIUM_BIN}" \
        --app="${URL}" \
        --class="imagineos-cockpit" \
        --user-data-dir="${PROFILE_DIR}" \
        --force-dark-mode \
        --enable-features=WebUIDarkMode \
        --disable-extensions \
        --no-first-run \
        --no-default-browser-check \
        "$@"
elif command -v librewolf >/dev/null 2>&1; then
    exec librewolf --new-window "${URL}"
else
    exec xdg-open "${URL}"
fi
COCKPIT_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-cockpit"

cat <<'COCKPIT_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/imagineos-cockpit.desktop"
[Desktop Entry]
Type=Application
Name=System Settings (Cockpit)
GenericName=System Administration Console
Comment=Manage services, storage, Btrfs snapshots, networking, and repos in a standalone Helium web app
Exec=/usr/bin/imagineos-cockpit
Icon=utilities-system-monitor
Terminal=false
StartupWMClass=imagineos-cockpit
Categories=System;Settings;Monitor;
StartupNotify=true
COCKPIT_DESK_EOF

# Expose Cockpit Web Console directly inside KDE Plasma 6 System Settings -> System
mkdir -p "${OVERLAY_DIR}/usr/share/plasma/systemsettings/externalmodules"
cat <<'COCKPIT_KCM_EOF' > "${OVERLAY_DIR}/usr/share/plasma/systemsettings/externalmodules/imagineos-cockpit-systemsettings.desktop"
[Desktop Entry]
Type=Service
Name=System Settings (Cockpit)
GenericName=System Administration Console
Comment=Manage services, storage, Btrfs snapshots, networking, and repos
Icon=utilities-system-monitor
Exec=/usr/bin/imagineos-cockpit
X-KDE-System-Settings-Parent-Category=system-administration
X-KDE-ServiceTypes=SystemSettingsExternalApp
X-KDE-Weight=85
COCKPIT_KCM_EOF

# ImagineOS Purple-Accented Dark Themes for Konsole, rttx, and Interactive Bash Shells
mkdir -p "${OVERLAY_DIR}/usr/share/konsole" \
         "${OVERLAY_DIR}/usr/share/rttx/schemes" \
         "${OVERLAY_DIR}/etc/skel/.config/rttx/schemes" \
         "${OVERLAY_DIR}/etc/profile.d"

cat <<'KONSOLE_CS_EOF' > "${OVERLAY_DIR}/usr/share/konsole/ImagineOS.colorscheme"
[Background]
Color=22,17,40

[BackgroundFaint]
Color=17,13,31

[BackgroundIntense]
Color=33,24,59

[Color0]
Color=30,24,52

[Color0Faint]
Color=22,17,40

[Color0Intense]
Color=110,96,148

[Color1]
Color=243,139,168

[Color1Faint]
Color=210,115,145

[Color1Intense]
Color=255,160,188

[Color2]
Color=166,227,161

[Color2Faint]
Color=135,195,130

[Color2Intense]
Color=186,242,182

[Color3]
Color=249,226,175

[Color3Faint]
Color=215,192,145

[Color3Intense]
Color=255,238,195

[Color4]
Color=137,180,250

[Color4Faint]
Color=110,150,220

[Color4Intense]
Color=165,198,255

[Color5]
Color=192,132,252

[Color5Faint]
Color=147,51,234

[Color5Intense]
Color=216,180,254

[Color6]
Color=148,226,213

[Color6Faint]
Color=118,195,182

[Color6Intense]
Color=174,240,229

[Color7]
Color=230,225,245

[Color7Faint]
Color=180,172,208

[Color7Intense]
Color=250,245,255

[Foreground]
Color=230,225,245

[ForegroundFaint]
Color=180,172,208

[ForegroundIntense]
Color=216,180,254

[General]
Anchor=0.5,0.5
Blur=true
ColorRandomization=false
Description=ImagineOS Purple Dark
FillStyle=Tile
Opacity=0.96
Wallpaper=
WallpaperFlipType=NoFlip
WallpaperOpacity=1
KONSOLE_CS_EOF

cat <<'KONSOLE_PROF_EOF' > "${OVERLAY_DIR}/usr/share/konsole/ImagineOS.profile"
[Appearance]
ColorScheme=ImagineOS
Font=Hack,11,-1,5,50,0,0,0,0,0

[General]
Name=ImagineOS
Parent=FALLBACK/

[Scrolling]
HistorySize=20000
KONSOLE_PROF_EOF

cat <<'KONSOLERC_EOF' > "${OVERLAY_DIR}/etc/skel/.config/konsolerc"
[Desktop Entry]
DefaultProfile=ImagineOS.profile

[MainWindow]
MenuBar=Disabled
KONSOLERC_EOF

cat <<'RTTX_SCHEME_EOF' > "${OVERLAY_DIR}/usr/share/rttx/schemes/imagineos.json"
{
  "name": "ImagineOS",
  "comment": "ImagineOS deep midnight purple terminal theme with vivid lavender accents",
  "use-theme-colors": false,
  "foreground-color": "#E6E1F5",
  "background-color": "#161128",
  "use-cursor-color": true,
  "cursor-foreground-color": "#11111B",
  "cursor-background-color": "#C084FC",
  "use-highlight-color": true,
  "highlight-foreground-color": "#FFFFFF",
  "highlight-background-color": "#7C3AED",
  "use-bold-color": true,
  "bold-color": "#D8B4FE",
  "palette": [
    "#1E1834",
    "#F38BA8",
    "#A6E3A1",
    "#F9E2AF",
    "#89B4FA",
    "#C084FC",
    "#94E2D5",
    "#E6E1F5",
    "#6E6094",
    "#FFA0BC",
    "#BAF2B6",
    "#FFEEC3",
    "#A5C6FF",
    "#D8B4FE",
    "#AEF0E5",
    "#FAF5FF"
  ]
}
RTTX_SCHEME_EOF
cp -f "${OVERLAY_DIR}/usr/share/rttx/schemes/imagineos.json" "${OVERLAY_DIR}/etc/skel/.config/rttx/schemes/imagineos.json"

cat <<'RTTX_PREF_EOF' > "${OVERLAY_DIR}/etc/skel/.config/rttx/preferences.json"
{
  "schema": "rttx.client.preferences",
  "version": 1,
  "app_version": "1.1.6",
  "written_at": "2026-12-06T00:00:00Z",
  "data": {
    "font": "Hack 11",
    "terminal_theme_mode": "dark",
    "light_color_scheme": "Rttx Daybreak",
    "dark_color_scheme": "ImagineOS",
    "scrollback_lines": 20000,
    "show_headerbar": true,
    "scroll_on_keystroke": true,
    "scroll_on_output": false,
    "audible_bell": false,
    "visual_bell": false,
    "smart_clipboard": true,
    "trim_trailing_whitespace_on_copy": true,
    "default_session_folder": "current-session",
    "auto_start_daemon": true,
    "reconnect_delay_secs": 5,
    "paste_guard": true,
    "paste_guard_threshold": 300
  }
}
RTTX_PREF_EOF

cat <<'PROMPT_EOF' > "${OVERLAY_DIR}/etc/profile.d/imagineos-prompt.sh"
# Ensure ~/.local/bin, /usr/sbin, and /sbin are in PATH (for AppMan, restorecon, sysctl, etc.)
case ":${PATH}:" in
    *":${HOME}/.local/bin:"*) ;;
    *) export PATH="${HOME}/.local/bin:${PATH}" ;;
esac
for _sbin_dir in /usr/sbin /sbin; do
    case ":${PATH}:" in
        *":${_sbin_dir}:"*) ;;
        *) export PATH="${PATH}:${_sbin_dir}" ;;
    esac
done
unset _sbin_dir

# Purple-accented prompt for interactive bash shells (Konsole, rttx, TTY)
if [ -n "${BASH_VERSION:-}" ] && [[ $- == *i* ]]; then
    if [ "${EUID:-$(id -u)}" -eq 0 ]; then
        PS1='\[\e[1;31m\]\u@\h\[\e[0m\]:\[\e[38;5;141m\]\w\[\e[0m\]# '
    else
        PS1='\[\e[1;35m\]\u@\h\[\e[0m\]:\[\e[38;5;141m\]\w\[\e[0m\]\$ '
    fi
fi

# OPI (OBS Package Installer) wrapper: displays unsupported community-package disclaimer
# and routes through transactional-update automatically on ImagineOS Immutable.
if [ -x /usr/bin/opi ]; then
    opi() {
        if [ "${OPI_NO_DISCLAIMER:-0}" != "1" ]; then
            printf '\033[1;33m[!] ImagineOS Notice — OPI (OBS Package Installer) is UNSUPPORTED:\033[0m\n' >&2
            printf '    Think of OPI as the AUR for openSUSE. Third-party OBS/home repos are\n' >&2
            printf '    community-maintained and NOT supported by ImagineOS due to potential\n' >&2
            printf '    instability or dependency conflicts. Use at your own risk.\n' >&2
            printf '    (Tip: Prefer Flatpaks, AppImages, or official repos when available.)\n\n' >&2
        fi
        if command -v transactional-update >/dev/null 2>&1 && { [ -f /etc/imagineos-immutable ] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
            printf '\033[1;36m[*] Immutable edition detected — running OPI inside an atomic snapshot (reversible via imos rollback)...\033[0m\n' >&2
            sudo transactional-update --continue run /usr/bin/opi "$@"
        else
            command /usr/bin/opi "$@"
        fi
    }
fi
PROMPT_EOF
chmod 644 "${OVERLAY_DIR}/etc/profile.d/imagineos-prompt.sh"

# System MOTD disclaimer (displayed on TTY & SSH login via pam_motd)
mkdir -p "${OVERLAY_DIR}/etc/motd.d"
cat <<'MOTD_OPI_EOF' > "${OVERLAY_DIR}/etc/motd.d/10-imagineos-opi.motd"
========================================================================
 ImagineOS (openSUSE Slowroll + KDE Plasma 6)
 Unified CLI: run 'imos --help' | Offline Guide: 'imos guide'

 [!] DISCLAIMER — OPI (OBS Package Installer) IS UNSUPPORTED:
     OPI is included for power users (think of it as the AUR for
     openSUSE). Third-party OBS / home:* repositories are community-
     maintained and NOT officially supported by ImagineOS due to
     potential instability or dependency conflicts. Use at your own
     risk; on Immutable, OPI changes run in a snapshot you can revert
     with 'imos rollback'.
========================================================================
MOTD_OPI_EOF
chmod 644 "${OVERLAY_DIR}/etc/motd.d/10-imagineos-opi.motd"

# Universal Desktop & Gaming Performance Tuning (Safe on AMD, Intel, NVIDIA, Laptops & VMs)
cat <<'SYSCTL_EOF' > "${OVERLAY_DIR}/etc/sysctl.d/99-imagineos-tuning.conf"
# ImagineOS Universal Desktop & Gaming Responsiveness Tuning (Intel + AMD)
vm.swappiness = 100
vm.page-cluster = 0
vm.vfs_cache_pressure = 100
vm.watermark_boost_factor = 0
vm.watermark_scale_factor = 125
vm.compaction_proactiveness = 0
vm.dirty_background_bytes = 67108864
vm.dirty_bytes = 268435456
vm.max_map_count = 2147483642
fs.inotify.max_user_watches = 4194304
fs.inotify.max_user_instances = 4096
fs.inotify.max_queued_events = 65536
kernel.split_lock_mitigate = 0
kernel.nmi_watchdog = 0
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.ipv4.tcp_fastopen = 3
net.core.rmem_max = 16777216
net.core.wmem_max = 16777216
SYSCTL_EOF

# Auto-load native Linux ntsync kernel driver for Wine/Proton gaming (Intel + AMD)
mkdir -p "${OVERLAY_DIR}/etc/modules-load.d" "${OVERLAY_DIR}/etc/udev/rules.d" "${OVERLAY_DIR}/etc/tmpfiles.d"
cat <<'NTSYNC_MOD_EOF' > "${OVERLAY_DIR}/etc/modules-load.d/imagineos-ntsync.conf"
ntsync
NTSYNC_MOD_EOF

cat <<'NTSYNC_UDEV_EOF' > "${OVERLAY_DIR}/etc/udev/rules.d/60-imagineos-ntsync.rules"
KERNEL=="ntsync", MODE="0660", TAG+="uaccess"
NTSYNC_UDEV_EOF

# Enable Multi-Gen LRU (MGLRU) page reclaim & madvise Transparent Huge Pages (Intel + AMD)
cat <<'KMM_TMPFILES_EOF' > "${OVERLAY_DIR}/etc/tmpfiles.d/imagineos-kernel-tuning.conf"
w /sys/kernel/mm/lru_gen/enabled - - - - y
w /sys/kernel/mm/lru_gen/min_ttl_ms - - - - 1000
w /sys/kernel/mm/transparent_hugepage/enabled - - - - always
w /sys/kernel/mm/transparent_hugepage/defrag - - - - defer+madvise
w /sys/kernel/mm/transparent_hugepage/shmem_enabled - - - - advise
KMM_TMPFILES_EOF

# ImagineOS Security & Network Hardening (gaming-, Flatpak-, Proton VPN-, and Tailscale-safe!)
cat <<'SEC_SYSCTL_EOF' > "${OVERLAY_DIR}/etc/sysctl.d/99-imagineos-security.conf"
# Hide kernel pointers and dmesg from unprivileged processes
kernel.kptr_restrict = 1
kernel.dmesg_restrict = 1

# Restrict ptrace to direct parent processes (blocks password-manager memory snooping; Steam/Proton/debuggers work normally)
kernel.yama.ptrace_scope = 1

# Protect /tmp against symlink, hardlink, FIFO, and regular-file spoofing attacks
fs.protected_hardlinks = 1
fs.protected_symlinks = 1
fs.protected_fifos = 2
fs.protected_regular = 2

# Network hardening (loose rp_filter=2 preserves Proton VPN / WireGuard / Tailscale asymmetric routing!)
net.ipv4.conf.all.rp_filter = 2
net.ipv4.conf.default.rp_filter = 2
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.default.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv6.conf.default.accept_source_route = 0
net.ipv4.tcp_syncookies = 1
net.ipv4.tcp_rfc1337 = 1
SEC_SYSCTL_EOF

# ImagineOS Privacy & Default DNS (Cloudflare 1.1.1.1 DoT + preserves per-link DHCP DNS, Proton VPN & Tailscale MagicDNS!)
mkdir -p "${OVERLAY_DIR}/etc/systemd/resolved.conf.d" "${OVERLAY_DIR}/etc/NetworkManager/conf.d" \
         "${OVERLAY_DIR}/etc/systemd/system/systemd-resolved.service.d" \
         "${OVERLAY_DIR}/etc/systemd/system/vboxadd-service.service.d"
cat <<'DNS_RES_EOF' > "${OVERLAY_DIR}/etc/systemd/resolved.conf.d/10-imagineos-dns.conf"
[Resolve]
DNS=1.1.1.1#cloudflare-dns.com 1.0.0.1#cloudflare-dns.com 2606:4700:4700::1111#cloudflare-dns.com
FallbackDNS=9.9.9.9#dns.quad9.net
DNSOverTLS=opportunistic
DNSSEC=allow-downgrade
DNS_RES_EOF

# Wait for Btrfs /usr/local subvolume mount so systemd-resolved never fails reading config on boot
cat <<'RESOLVED_ORDER_EOF' > "${OVERLAY_DIR}/etc/systemd/system/systemd-resolved.service.d/10-imagineos-after-local-fs.conf"
[Unit]
After=local-fs.target
RESOLVED_ORDER_EOF

# Reload Broadcom proprietary wl Wi-Fi driver after suspend/resume (fixes MacBookAir/Pro BCM4360 Wi-Fi drop after lid close)
cat <<'BCMWL_SLEEP_EOF' > "${OVERLAY_DIR}/usr/lib/systemd/system-sleep/imagineos-broadcom-wl-resume.sh"
#!/usr/bin/env bash
case "${1:-}" in
    post)
        if grep -qw "^wl" /proc/modules 2>/dev/null; then
            modprobe -r wl 2>/dev/null || true
            sleep 0.5
            modprobe wl 2>/dev/null || true
        fi
        ;;
esac
exit 0
BCMWL_SLEEP_EOF
chmod +x "${OVERLAY_DIR}/usr/lib/systemd/system-sleep/imagineos-broadcom-wl-resume.sh"

# Only run VirtualBox Guest Additions service inside Oracle VirtualBox VMs (clean 0 failures on bare metal/KVM)
cat <<'VBOX_COND_EOF' > "${OVERLAY_DIR}/etc/systemd/system/vboxadd-service.service.d/10-virtualbox-only.conf"
[Unit]
ConditionVirtualization=oracle
VBOX_COND_EOF

# Only run VBoxClient autostart inside Oracle VirtualBox VMs, and treat Wayland exit 1 cleanly
mkdir -p "${OVERLAY_DIR}/etc/systemd/user/app-vboxclient@autostart.service.d"
cat <<'VBOX_USER_EOF' > "${OVERLAY_DIR}/etc/systemd/user/app-vboxclient@autostart.service.d/10-virtualbox-only.conf"
[Unit]
ConditionVirtualization=oracle

[Service]
SuccessExitStatus=0 1
VBOX_USER_EOF

# Lock-safe background zypper metadata refresh (runs after first-boot optimizer and skips cleanly if zypper is busy)
cat <<'BG_REFRESH_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-bg-repo-refresh.sh"
#!/usr/bin/env bash
set -uo pipefail

# Strip stale offline DVD/USB/Ventoy installation media .repo files if present
for _rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$_rf" ]] || continue
    if grep -qiE '^\s*baseurl\s*=\s*(cd|dvd|hd|iso):|dm-name-ventoy|imagineos-local' "$_rf" 2>/dev/null; then
        rm -f "$_rf" 2>/dev/null || true
    fi
done

# Yield immediately if System Updater GUI or its helpers are running (GUI always has priority)
if pgrep -f 'imagineos-updater|imagineos-refresh-repos|imagineos-apply-updates' >/dev/null 2>&1; then
    exit 0
fi

# Skip cleanly (exit 0) if another zypper/PackageKit/boot-optimizer instance currently holds the lock
if [[ -f /var/run/zypp.pid ]]; then
    _pid="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
    if [[ -n "$_pid" && -d "/proc/${_pid}" ]]; then
        exit 0
    fi
fi

/usr/bin/zypper --non-interactive --gpg-auto-import-keys refresh
rc=$?
# Exit 7 = ZYPPER_EXIT_ZYPP_LOCKED (transient lock race) -> treat as clean skip
[[ "$rc" -eq 7 ]] && exit 0
exit "$rc"
BG_REFRESH_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-bg-repo-refresh.sh"

cat <<'RR_SVC_EOF' > "${OVERLAY_DIR}/etc/systemd/system/imagineos-repo-refresh.service"
[Unit]
Description=ImagineOS Background Zypper Metadata Refresh
After=network-online.target imagineos-boot-optimizer.service
Wants=network-online.target
ConditionPathExists=!/run/overlay/rootfsbase
ConditionPathExists=!/run/rootfsbase

[Service]
Type=oneshot
ExecStart=/usr/sbin/imagineos-bg-repo-refresh.sh
Nice=10
IOSchedulingClass=idle
RR_SVC_EOF

cat <<'RR_TMR_EOF' > "${OVERLAY_DIR}/etc/systemd/system/imagineos-repo-refresh.timer"
[Unit]
Description=Refresh ImagineOS repository metadata periodically

[Timer]
OnBootSec=5min
OnUnitActiveSec=6h
Persistent=true

[Install]
WantedBy=timers.target
RR_TMR_EOF

cat <<'NM_PRIV_EOF' > "${OVERLAY_DIR}/etc/NetworkManager/conf.d/20-imagineos-privacy-dns.conf"
[main]
dns=systemd-resolved

[connectivity]
enabled=false

[device]
wifi.scan-rand-mac-address=yes

[connection]
wifi.cloned-mac-address=stable
ipv6.ip6-privacy=2
NM_PRIV_EOF

# Explicitly disable KDE Plasma User Feedback telemetry
cat <<'KDE_FB_EOF' > "${OVERLAY_DIR}/etc/xdg/PlasmaUserFeedback"
[Global]
FeedbackLevel=0
KDE_FB_EOF
cp -f "${OVERLAY_DIR}/etc/xdg/PlasmaUserFeedback" "${OVERLAY_DIR}/etc/skel/.config/PlasmaUserFeedback"

cat <<'ZRAM_EOF' > "${OVERLAY_DIR}/etc/systemd/zram-generator.conf"
[zram0]
zram-size = min(ram / 2, 16384)
compression-algorithm = zstd
swap-priority = 100
ZRAM_EOF

cat <<'IOSCHED_EOF' > "${OVERLAY_DIR}/etc/udev/rules.d/60-imagineos-iosched.rules"
# Optimal storage I/O schedulers & low-overhead NVMe queue tuning (CachyOS parity)
ACTION=="add|change", KERNEL=="nvme[0-9]n[0-9]", ATTR{queue/scheduler}="none", ATTR{queue/rq_affinity}="2", ATTR{queue/iostats}="0", ATTR{queue/add_random}="0"
ACTION=="add|change", KERNEL=="sd[a-z]|mmcblk[0-9]*", ATTR{queue/rotational}=="0", ATTR{queue/scheduler}="mq-deadline", ATTR{queue/rq_affinity}="2"
ACTION=="add|change", KERNEL=="sd[a-z]", ATTR{queue/rotational}=="1", ATTR{queue/scheduler}="bfq"
IOSCHED_EOF

# Hardware-Aware Kernel Parameter Optimizer (applies AMD/NVIDIA/Desktop-specific fixes ONLY on matching hardware!)
cat <<'HWTUNE_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-hardware-tuning.sh"
#!/usr/bin/env bash
set -uo pipefail

# Remove any stale pre-migration ImagineOS copies in /usr/local/{bin,sbin} that would shadow /usr/{bin,sbin} on Immutable
for _legacy_dir in /usr/local/bin /usr/local/sbin; do
    _new_dir="${_legacy_dir/\/local/}"
    for _f in "${_legacy_dir}"/imagineos-* "${_legacy_dir}"/imos "${_legacy_dir}"/imos-* "${_legacy_dir}"/appman; do
        [[ -e "$_f" || -L "$_f" ]] || continue
        _bn="$(basename "$_f")"
        if [[ -e "${_new_dir}/${_bn}" ]]; then
            rm -f "$_f" 2>/dev/null || true
        fi
    done
done

# Inside Oracle VirtualBox VMs, grant regular desktop users access to auto-mounted Shared Folders (/media/sf_*)
if (systemd-detect-virt --vm 2>/dev/null | grep -qi oracle) && getent group vboxsf >/dev/null 2>&1; then
    while IFS=: read -r _u _ _uid _ _ _ _sh; do
        if [ "${_uid:-0}" -ge 1000 ] && [ "${_uid:-0}" -lt 65534 ] && [[ "$_sh" != *nologin && "$_sh" != *false ]]; then
            id -nG "$_u" 2>/dev/null | grep -qw vboxsf || usermod -aG vboxsf "$_u" 2>/dev/null || true
        fi
    done < /etc/passwd
fi

GRUB_FILE="/etc/default/grub"
[ -f "$GRUB_FILE" ] || exit 0

# Universal Intel + AMD low-latency preemption & zero PMU watchdog overhead
EXTRA_PARAMS=("nowatchdog" "nmi_watchdog=0" "preempt=full")
REMOVE_KEYS=()

IS_VM=0
if systemd-detect-virt -q 2>/dev/null; then
    IS_VM=1
fi

if [ "$IS_VM" -eq 0 ]; then
    # Detect portable/laptop chassis (DMI chassis_type: 8,9,10,11,14,30,31,32) so laptops retain cool thermals & battery life
    CHASSIS="$(cat /sys/class/dmi/id/chassis_type 2>/dev/null || echo 3)"
    IS_LAPTOP=0
    case "$CHASSIS" in
        8|9|10|11|14|30|31|32) IS_LAPTOP=1 ;;
    esac

    # Universal bare-metal USB audio stability
    EXTRA_PARAMS+=(
        "snd_usb_audio.lowlatency=0"
        "snd_usb_audio.implicit_fb=1"
    )

    # Desktop-only zero-latency NVMe & USB power tuning (laptops keep APST & USB autosuspend for battery/thermals)
    if [ "$IS_LAPTOP" -eq 0 ]; then
        EXTRA_PARAMS+=(
            "nvme_core.default_ps_max_latency_us=0"
            "usbcore.autosuspend=-1"
        )
    fi

    # Intel CPU detection (zero impact on AMD)
    if grep -qi "GenuineIntel" /proc/cpuinfo 2>/dev/null; then
        EXTRA_PARAMS+=("intel_pstate=active")
    fi

    # AMD CPU detection (zero impact on Intel)
    if grep -qi "AuthenticAMD" /proc/cpuinfo 2>/dev/null; then
        EXTRA_PARAMS+=("amd_pstate=active")
        if [ "$IS_LAPTOP" -eq 0 ]; then
            EXTRA_PARAMS+=("acpi_enforce_resources=lax")
            # Hardware-selective Zen C-state & PCIe PM logic:
            # - Family <= 23 (0x17: Zen 1 / Zen+ / Zen 2 — Ryzen 1000/2000/3000 & older): apply C6 idle-freeze & PCIe PM workarounds.
            # - Family >= 25 (0x19/0x1A: Zen 3 / Zen 4 / Zen 5+ — Ryzen 5000/7000/8000/9000+): keep deep C-states enabled so Precision Boost 2 achieves full single-core turbo clocks (and strip any legacy processor.max_cstate=1).
            AMD_FAMILY="$(awk -F: '/^cpu family/{gsub(/[^0-9]/,"",$2); print $2; exit}' /proc/cpuinfo 2>/dev/null || echo 0)"
            if [ "${AMD_FAMILY:-0}" -ge 25 ]; then
                REMOVE_KEYS+=("processor.max_cstate")
            else
                EXTRA_PARAMS+=(
                    "pcie_port_pm=off"
                    "pcie_aspm=off"
                    "processor.max_cstate=1"
                )
            fi
        fi
    fi

    # GPU vendor detection via lspci
    if command -v lspci >/dev/null 2>&1; then
        GPU_LINES="$(lspci -nn 2>/dev/null | grep -iE 'VGA|3D|Display' || true)"
        if grep -qi '\[1002:' <<< "$GPU_LINES"; then
            # AMD GPU: safe overdrive/fan/power mask (preserves RDNA3/4 laptop PSR/GFXOFF stability)
            EXTRA_PARAMS+=("amdgpu.ppfeaturemask=0xfffd7fff")
        fi
        if grep -qi '\[10de:' <<< "$GPU_LINES"; then
            # NVIDIA GPU: Wayland KMS & Plymouth framebuffer support
            EXTRA_PARAMS+=("nvidia-drm.modeset=1" "nvidia-drm.fbdev=1")
        fi
    fi
fi

# Always strip Ventoy / live-media / installer-only args that Calamares or YaST can copy from /proc/cmdline
# (fixes fatal "check access for rdinit=/vtoy/vtoy failed: -2" kernel panic after Ventoy Live installs!)
REMOVE_KEYS+=(
    "rdinit"
    "iso-scan/filename"
    "rd.live.image"
    "rd.live.overlay"
    "rd.live.ram"
    "rd.live.squashimg"
    "rd.live.dir"
    "vtoy"
    "autoyast"
    "self_update"
    "insecure"
)

# Apple MacBook / Mac hardware support (applesmc + coretemp; only enable mbpfan on legacy pre-7.x applesmc sysfs)
SYS_VENDOR="$(cat /sys/class/dmi/id/sys_vendor 2>/dev/null || true)"
if grep -qi '^Apple' <<< "$SYS_VENDOR"; then
    mkdir -p /etc/modules-load.d
    printf 'applesmc\ncoretemp\n' > /etc/modules-load.d/imagineos-apple.conf
    if [ -d /run/systemd/system ]; then
        modprobe applesmc 2>/dev/null || true
        modprobe coretemp 2>/dev/null || true
    fi
    if [ -f /usr/lib/systemd/system/mbpfan.service ]; then
        # mbpfan 2.4.0 requires legacy /sys/devices/platform/applesmc.768/fan1_output; Linux 7.x moved applesmc
        # to standard hwmon (where Apple SMC firmware regulates the fan automatically with pwm1_enable=2).
        if [ -e /sys/devices/platform/applesmc.768/fan1_output ]; then
            if [ -d /run/systemd/system ]; then
                systemctl enable --now mbpfan.service >/dev/null 2>&1 || true
            else
                systemctl enable mbpfan.service >/dev/null 2>&1 || true
            fi
        else
            systemctl disable --now mbpfan.service >/dev/null 2>&1 || systemctl disable mbpfan.service >/dev/null 2>&1 || true
            systemctl reset-failed mbpfan.service >/dev/null 2>&1 || true
        fi
    fi
else
    rm -f /etc/modules-load.d/imagineos-apple.conf 2>/dev/null || true
    if [ -f /usr/lib/systemd/system/mbpfan.service ]; then
        systemctl disable mbpfan.service >/dev/null 2>&1 || true
        systemctl reset-failed mbpfan.service >/dev/null 2>&1 || true
    fi
fi

# Low-RAM (< 6 GiB, e.g. older 4 GB laptops/MacBook Airs) Transparent Huge Pages memory guard
MEM_KB="$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo 2>/dev/null || echo 0)"
if [ "${MEM_KB:-0}" -gt 0 ] && [ "${MEM_KB:-0}" -lt 6291456 ]; then
    mkdir -p /etc/tmpfiles.d
    printf 'w /sys/kernel/mm/transparent_hugepage/enabled - - - - madvise\n' > /etc/tmpfiles.d/99-imagineos-lowram-thp.conf
    [ -w /sys/kernel/mm/transparent_hugepage/enabled ] && echo madvise > /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null || true
else
    rm -f /etc/tmpfiles.d/99-imagineos-lowram-thp.conf 2>/dev/null || true
fi

# Safely sanitize & update GRUB_CMDLINE_LINUX_DEFAULT and GRUB_CMDLINE_LINUX (handles single/double quotes cleanly)
CHANGED="$(python3 - "$GRUB_FILE" "${REMOVE_KEYS[*]}" "${EXTRA_PARAMS[*]}" <<'PYGRUB_UPDATE'
import glob, re, sys
from pathlib import Path

grub_path = Path(sys.argv[1])
remove_keys = set(sys.argv[2].split()) if sys.argv[2].strip() else set()
extra_params = sys.argv[3].split() if sys.argv[3].strip() else []

def should_remove(tok: str) -> bool:
    t = tok.strip("\"'")
    k = t.split("=", 1)[0]
    if k in remove_keys:
        return True
    if k.startswith("rd.live.") or k.startswith("vtoy"):
        return True
    return False

def clean_line(line: str, varname: str, add_extras: bool):
    m = re.match(rf'^({re.escape(varname)}=)(.*)$', line)
    if not m:
        return line, False
    prefix, val = m.groups()
    val_s = val.strip()
    if len(val_s) >= 2 and val_s[0] in ("'", '"') and val_s[-1] == val_s[0]:
        body = val_s[1:-1]
    else:
        body = val_s.strip("'\"")
    orig_toks = body.split()
    new_toks = [t for t in orig_toks if not should_remove(t)]
    if add_extras:
        present_keys = {t.split("=", 1)[0] for t in new_toks}
        for p in extra_params:
            pk = p.split("=", 1)[0]
            if pk not in present_keys:
                new_toks.append(p)
                present_keys.add(pk)
    new_line = f'{prefix}"{" ".join(new_toks)}"'
    return new_line, (new_line != line)

def sanitize_file(path: Path, is_main: bool) -> bool:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    changed = False
    out_lines = []
    for line in lines:
        if line.startswith("GRUB_CMDLINE_LINUX_DEFAULT="):
            nl, ch = clean_line(line, "GRUB_CMDLINE_LINUX_DEFAULT", is_main)
            out_lines.append(nl)
            changed = changed or ch
        elif line.startswith("GRUB_CMDLINE_LINUX="):
            nl, ch = clean_line(line, "GRUB_CMDLINE_LINUX", False)
            out_lines.append(nl)
            changed = changed or ch
        else:
            out_lines.append(line)
    if changed:
        path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return changed

any_changed = sanitize_file(grub_path, True)
for extra_cfg in sorted(glob.glob("/etc/default/grub.d/*.cfg")):
    try:
        if sanitize_file(Path(extra_cfg), False):
            any_changed = True
    except Exception:
        pass

print("1" if any_changed else "0")
PYGRUB_UPDATE
)"

# Also force GRUB rebuild if /boot/grub2/grub.cfg still contains a leaked Ventoy rdinit= parameter
GRUB_CFG_DIRTY=0
if [ -f /boot/grub2/grub.cfg ] && grep -qE 'rdinit=/vtoy|rdinit=vtoy' /boot/grub2/grub.cfg 2>/dev/null; then
    GRUB_CFG_DIRTY=1
fi

if [ "${CHANGED:-0}" = "1" ] || [ "$GRUB_CFG_DIRTY" = "1" ]; then
    if command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || ! [[ -w /usr ]]; }; then
        transactional-update --non-interactive --continue grub.cfg >/dev/null 2>&1 || true
    else
        flock -w 120 /run/imagineos-grub.lock grub2-mkconfig -o /boot/grub2/grub.cfg || true
        if [ -f /boot/grub2/grub.cfg ] && grep -qE 'rdinit=/vtoy|rdinit=vtoy' /boot/grub2/grub.cfg 2>/dev/null; then
            sed -i -E 's|[[:space:]]+rdinit=/vtoy/[^[:space:]]*||g; s|[[:space:]]+rdinit=vtoy/[^[:space:]]*||g' /boot/grub2/grub.cfg 2>/dev/null || true
        fi
    fi
fi

# Enable CachyOS-class sched_ext (scx_lavd --autopilot) on bare-metal first setup (never overwrites user choice)
if [ "$IS_VM" -eq 0 ] && [ -d /run/systemd/system ] && [ -x /usr/bin/scx_lavd ] && [ -e /sys/kernel/sched_ext/state ] && [ ! -f /etc/imagineos-scx-configured ]; then
    cat <<'SCX_DEF_EOF' > /etc/default/scx
# Managed by ImagineOS (switch anytime via 'imos sched' or Welcome -> Quick Setup)
SCX_SCHEDULER=scx_lavd
SCX_FLAGS="--autopilot"
SCX_DEF_EOF
    touch /etc/imagineos-scx-configured
    systemctl enable --now scx.service >/dev/null 2>&1 || true
fi

# Ensure ananicy-cpp priority daemon is enabled (and active on booted systems) unless user explicitly masked it
if [ -x /usr/bin/ananicy-cpp ] && [ -f /usr/lib/systemd/system/ananicy-cpp.service ]; then
    if ! systemctl is-enabled ananicy-cpp.service 2>/dev/null | grep -qi masked; then
        if [ -d /run/systemd/system ]; then
            systemctl enable --now ananicy-cpp.service >/dev/null 2>&1 || true
        else
            systemctl enable ananicy-cpp.service >/dev/null 2>&1 || true
        fi
    fi
fi
HWTUNE_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-hardware-tuning.sh"

# Fast-boot journald size/compression cap (keeps systemd-journal-flush snappy long-term)
mkdir -p "${OVERLAY_DIR}/etc/systemd/journald.conf.d" "${OVERLAY_DIR}/etc/systemd/system"
cat <<'JOURNALD_FAST_EOF' > "${OVERLAY_DIR}/etc/systemd/journald.conf.d/10-imagineos-fastboot.conf"
[Journal]
SystemMaxUse=200M
RuntimeMaxUse=64M
Compress=yes
JOURNALD_FAST_EOF

# ImagineOS Adaptive First-Boot & Hardware-Change Boot Optimizer
# - Runs in background after login (never blocks SDDM/desktop) on installed systems only
# - Normal boots with unchanged hardware: exits in < 30 ms
# - First boot OR new hardware detected: notifies user with disclaimer, re-runs hardware tuning,
#   tunes optional hardware daemons (ModemManager/Bluetooth), and builds a lean zstd host-only
#   initramfs (~30 MB vs ~120 MB) with a portable fallback storage/FS driver guard!
cat <<'BOOT_OPT_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-boot-optimizer.sh"
#!/usr/bin/env bash
set -uo pipefail

# Never run inside a Live ISO environment
[[ -d /run/overlay/rootfsbase || -d /run/rootfsbase ]] && exit 0

STATE_DIR="/var/lib/imagineos"
FP_FILE="${STATE_DIR}/hw-fingerprint.sha256"
LOG_FILE="/var/log/imagineos-boot-optimizer.log"
STATUS_FLAG="/run/imagineos-boot-optimizing"
mkdir -p "$STATE_DIR"

compute_hw_fingerprint() {
    {
        lspci -n 2>/dev/null | sort || true
        lsblk -dno TRAN,TYPE 2>/dev/null | sort -u || true
        cat /sys/class/dmi/id/board_vendor /sys/class/dmi/id/board_name /sys/class/dmi/id/product_name 2>/dev/null || true
        ls -1 /sys/class/bluetooth 2>/dev/null | sort || true
        ls -1 /sys/class/wwan 2>/dev/null | sort || true
    } | sha256sum | awk '{print $1}'
}

notify_active_sessions() {
    local title="$1" body="$2"
    for uid_dir in /run/user/[0-9]*; do
        [[ -d "$uid_dir" ]] || continue
        local uid="${uid_dir##*/}"
        [[ "$uid" =~ ^[0-9]+$ && "$uid" -ge 1000 && "$uid" -lt 65534 ]] || continue
        local user
        user="$(id -nu "$uid" 2>/dev/null || true)"
        [[ -n "$user" && "$user" != "root" && -S "${uid_dir}/bus" ]] || continue
        runuser -u "$user" -- env \
            DBUS_SESSION_BUS_ADDRESS="unix:path=${uid_dir}/bus" \
            XDG_RUNTIME_DIR="${uid_dir}" \
            notify-send -i preferences-system-performance -a "ImagineOS Boot Optimizer" "$title" "$body" \
            >/dev/null 2>&1 || true
    done
}

CUR_FP="$(compute_hw_fingerprint)"
OLD_FP="$(cat "$FP_FILE" 2>/dev/null || true)"

# Fast path: hardware unchanged -> exit immediately (< 30 ms)
if [[ -n "$OLD_FP" && "$CUR_FP" == "$OLD_FP" ]]; then
    exit 0
fi

REASON="first-boot"
[[ -n "$OLD_FP" ]] && REASON="hardware-changed"
echo "$REASON" > "$STATUS_FLAG"

{
    echo "================================================================"
    echo "[$(date -Is)] ImagineOS Boot Optimizer triggered (reason: ${REASON})"
    echo "Before: $(systemd-analyze time 2>&1 || true)"
} >> "$LOG_FILE"

if [[ "$REASON" == "first-boot" ]]; then
    notify_active_sessions \
        "ImagineOS First-Boot Optimization Running" \
        "Tuning initramfs and services for your hardware. This first boot may feel slightly slower; subsequent boots will be noticeably faster."
else
    notify_active_sessions \
        "New Hardware Detected — Re-Optimizing Boot" \
        "ImagineOS detected hardware changes and is re-tuning your initramfs and services in the background for optimal boot speed."
fi

# 1. Re-apply CPU/GPU/storage hardware tuning for current machine
if [[ -x /usr/sbin/imagineos-hardware-tuning.sh ]]; then
    /usr/sbin/imagineos-hardware-tuning.sh >> "$LOG_FILE" 2>&1 || true
fi

# 2. Safe universal boot speedups
systemctl mask NetworkManager-wait-online.service >/dev/null 2>&1 || true
systemctl disable cups.service >/dev/null 2>&1 || true
systemctl enable cups.socket >/dev/null 2>&1 || true

# 3. Hardware-adaptive optional services (auto-reenabled if hardware is added later!)
if ls /sys/class/bluetooth/* >/dev/null 2>&1; then
    systemctl enable bluetooth.service >/dev/null 2>&1 || true
else
    systemctl disable bluetooth.service >/dev/null 2>&1 || true
fi

if ls /sys/class/wwan/* >/dev/null 2>&1; then
    systemctl enable ModemManager.service >/dev/null 2>&1 || true
else
    systemctl disable ModemManager.service >/dev/null 2>&1 || true
fi

# 4. Build lean zstd host-only initramfs with compact portable storage/FS/GPU driver guard
mkdir -p /etc/dracut.conf.d
cat <<'DRACUT_FAST_EOF' > /etc/dracut.conf.d/20-imagineos-boot-fast.conf
hostonly="yes"
hostonly_cmdline="yes"
compress="zstd"
# Keep compact portable storage, filesystem, and framebuffer drivers (~3 MB)
# so moving this drive to another machine still boots cleanly and auto-reoptimizes.
add_drivers+=" nvme ahci ata_piix virtio_blk virtio_pci virtio_scsi sd_mod usb_storage uas xhci_pci ehci_pci ohci_pci uhci_hcd hid_apple btrfs ext4 xfs simpledrm "
DRACUT_FAST_EOF

IS_IMMUTABLE=0
if command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
    IS_IMMUTABLE=1
fi

if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    echo "[$(date -Is)] Immutable root detected — queuing host-only initrd via transactional-update..." >> "$LOG_FILE"
    transactional-update --non-interactive --continue initrd >> "$LOG_FILE" 2>&1 || true
elif command -v dracut >/dev/null 2>&1; then
    echo "[$(date -Is)] Rebuilding lean zstd host-only initramfs..." >> "$LOG_FILE"
    dracut --hostonly --hostonly-cmdline --zstd --regenerate-all --force >> "$LOG_FILE" 2>&1 || true
fi

# 5. Detect x86-64-v3 CPU capability (AVX2/FMA/BMI2) and enable official Slowroll HWCAPS v3 libraries
if /usr/lib64/ld-linux-x86-64.so.2 --help 2>/dev/null | grep -q "x86-64-v3 (supported, searched)"; then
    if ! rpm -q patterns-glibc-hwcaps-x86_64_v3 >/dev/null 2>&1; then
        echo "[$(date -Is)] x86-64-v3 CPU detected — installing official Slowroll x86-64-v3 optimized libraries..." >> "$LOG_FILE"
        notify_active_sessions \
            "x86-64-v3 CPU Detected — Enabling Optimized Libraries" \
            "Your CPU supports AVX2/FMA (x86-64-v3). ImagineOS is enabling openSUSE's hardware-accelerated v3 libraries for faster compression, crypto, media, and creative workloads (with automatic safe fallback)."
        if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
            transactional-update --non-interactive --continue pkg in --no-confirm patterns-glibc-hwcaps-x86_64_v3 >> "$LOG_FILE" 2>&1 || true
        else
            zypper --non-interactive --gpg-auto-import-keys in --no-confirm patterns-glibc-hwcaps-x86_64_v3 >> "$LOG_FILE" 2>&1 || true
        fi
    fi
fi

echo "$CUR_FP" > "$FP_FILE"
rm -f "$STATUS_FLAG"
echo "[$(date -Is)] Optimization complete. Fingerprint saved: ${CUR_FP}" >> "$LOG_FILE"

notify_active_sessions \
    "ImagineOS Boot Optimization Complete" \
    "Your initramfs and services are now tailored to this hardware — subsequent boots will be faster!"
exit 0
BOOT_OPT_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-boot-optimizer.sh"

cat <<'BOOT_OPT_SVC_EOF' > "${OVERLAY_DIR}/etc/systemd/system/imagineos-boot-optimizer.service"
[Unit]
Description=ImagineOS Adaptive First-Boot & Hardware-Change Optimizer
After=multi-user.target local-fs.target
ConditionPathExists=!/run/overlay/rootfsbase
ConditionPathExists=!/run/rootfsbase

[Service]
Type=oneshot
ExecStart=/usr/sbin/imagineos-boot-optimizer.sh
Nice=10
IOSchedulingClass=idle

[Install]
WantedBy=multi-user.target
BOOT_OPT_SVC_EOF

# Desktop login notifier: if the optimizer is still running when KDE Plasma finishes starting, show disclaimer!
cat <<'BOOT_OPT_NOTIFY_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-boot-opt-notify"
#!/usr/bin/env bash
sleep 4
[[ -f /run/imagineos-boot-optimizing ]] || exit 0
command -v notify-send >/dev/null 2>&1 || exit 0
REASON="$(cat /run/imagineos-boot-optimizing 2>/dev/null || echo first-boot)"
if [[ "$REASON" == "first-boot" ]]; then
    notify-send -i preferences-system-performance -a "ImagineOS Boot Optimizer" \
        "ImagineOS First-Boot Optimization Running" \
        "Tuning your initramfs and services for this hardware. This first boot may take a little longer; subsequent boots will be noticeably faster!"
else
    notify-send -i preferences-system-performance -a "ImagineOS Boot Optimizer" \
        "New Hardware Detected — Optimizing Boot" \
        "ImagineOS detected hardware changes and is re-tuning your initramfs and services in the background for optimal boot speed."
fi
BOOT_OPT_NOTIFY_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-boot-opt-notify"

# ImagineOS First-Boot & On-Demand Extra Media Codecs Installer (keeps ISOs patent-clean!)
cat <<'CODECS_APPLY_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-install-codecs.sh"
#!/usr/bin/env bash
set -uo pipefail

# Strip stale offline install-media repos before touching zypper
for _rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$_rf" ]] || continue
    if grep -qiE '^\s*baseurl\s*=\s*(cd|dvd|hd|iso):|dm-name-ventoy|imagineos-local' "$_rf" 2>/dev/null; then
        rm -f "$_rf" 2>/dev/null || true
    fi
done

# Wait cleanly if another zypper / PackageKit / update-notifier holds /var/run/zypp.pid (prevents exit code 7!)
wait_for_zypper_lock() {
    local pct="${1:-8}"
    local max_wait=180
    local waited=0
    local announced=0
    while [[ "$waited" -lt "$max_wait" ]]; do
        local pid=""
        if [[ -f /var/run/zypp.pid ]]; then
            pid="$(cat /var/run/zypp.pid 2>/dev/null | tr -dc '0-9')"
        fi
        if [[ -z "$pid" || ! -d "/proc/${pid}" ]]; then
            if [[ "$announced" -eq 1 ]]; then
                echo "PROGRESS:${pct}:Background package manager finished — resuming codec setup..."
            fi
            return 0
        fi
        local proc_name
        proc_name="$(cat "/proc/${pid}/comm" 2>/dev/null || echo "zypper")"
        if [[ "$announced" -eq 0 ]]; then
            echo "PROGRESS:${pct}:Another package manager (${proc_name}) is running — waiting to resume..."
            echo "[*] Waiting for ${proc_name} (PID ${pid}) to release the package manager lock..."
            announced=1
        elif (( waited % 10 == 0 )); then
            echo "PROGRESS:${pct}:Still waiting for ${proc_name} to finish (${waited}s)..."
        fi
        sleep 2
        waited=$((waited + 2))
    done
    echo "[!] Timed out waiting for background package manager lock after ${max_wait}s."
    return 7
}

# Helper: run zypper interactively inside a PTY and automatically choose SAFE non-breaking
# solutions whenever Packman lags 1 patch behind Slowroll (e.g. FFmpeg 8.1.2 vs 8.1.3).
# Parses FULL multi-line Solution blocks and NEVER chooses "break ..." or "deinstallation of ...".
run_zypper_safe() {
    python3 - "$@" <<'PYCODEC'
import os
import pty
import re
import select
import subprocess
import sys

cmd = sys.argv[1:]
master_fd, slave_fd = pty.openpty()
env = os.environ.copy()
env["LC_ALL"] = "C"
env["TERM"] = "dumb"

proc = subprocess.Popen(
    cmd,
    stdin=slave_fd,
    stdout=slave_fd,
    stderr=slave_fd,
    env=env,
    close_fds=True,
)
os.close(slave_fd)

recent = ""
try:
    while True:
        r, _, _ = select.select([master_fd], [], [], 0.25)
        if master_fd in r:
            try:
                data = os.read(master_fd, 4096).decode("utf-8", errors="replace")
            except OSError:
                break
            if not data:
                break
            sys.stdout.write(data)
            sys.stdout.flush()
            recent = (recent + data).replace("\r\n", "\n")[-12000:]

            if re.search(r"Choose from above solutions by number", recent, re.IGNORECASE):
                last_prob = recent.rfind("Problem:")
                tail = recent[last_prob:] if last_prob >= 0 else recent
                cand = [
                    (m.group(1), " ".join(m.group(2).split()))
                    for m in re.finditer(
                        r"Solution\s+(\d+):(.*?)(?=\n\s*Solution\s+\d+:|\n\s*Choose from above|\Z)",
                        tail,
                        re.DOTALL,
                    )
                ]

                def is_safe(desc: str) -> bool:
                    low = desc.lower()
                    return ("break " not in low) and ("deinstallation of" not in low)

                def refuses_core_codec(desc: str) -> bool:
                    low = desc.lower()
                    return (
                        "do not install vlc-codecs" in low
                        or "do not install gstreamer-plugins-libav" in low
                        or "do not install gstreamer-plugins-ugly" in low
                    )

                chosen = None
                # 1) Best: downgrade / vendor change / Packman replacement (without refusing core codecs)
                for num, desc in cand:
                    low = desc.lower()
                    if is_safe(desc) and not refuses_core_codec(desc) and "do not install" not in low:
                        if any(k in low for k in ("vendor change", "downgrade", "packman", "replacing", "following actions")):
                            chosen = num
                            break
                # 2) Second: keep obsolete/existing version (e.g. 32-bit libavfilter11 waiting on Packman rebuild)
                if not chosen:
                    for num, desc in cand:
                        low = desc.lower()
                        if is_safe(desc) and not refuses_core_codec(desc) and ("keep obsolete" in low or "keep " in low):
                            chosen = num
                            break
                # 3) Third: any safe solution that does not refuse core codecs
                if not chosen:
                    for num, desc in cand:
                        if is_safe(desc) and not refuses_core_codec(desc):
                            chosen = num
                            break

                reply = (chosen or "c") + "\n"
                os.write(master_fd, reply.encode("ascii"))
                recent = ""
            elif re.search(r"trust temporarily, or trust always\?", recent, re.IGNORECASE):
                os.write(master_fd, b"a\n")
                recent = ""
            elif re.search(r"Continue\?\s*\[y/n", recent, re.IGNORECASE):
                os.write(master_fd, b"y\n")
                recent = ""
        elif proc.poll() is not None:
            break
finally:
    try:
        os.close(master_fd)
    except OSError:
        pass

sys.exit(proc.wait())
PYCODEC
}

run_zypper_retry() {
    local pct="$1"
    shift
    local attempt=1
    local rc=0
    while [[ "$attempt" -le 5 ]]; do
        wait_for_zypper_lock "$pct" || return 7
        run_zypper_safe "$@"
        rc=$?
        if [[ "$rc" -ne 7 ]]; then
            return "$rc"
        fi
        echo "PROGRESS:${pct}:Package manager busy (attempt ${attempt}/5) — waiting to retry..."
        sleep 3
        attempt=$((attempt + 1))
    done
    return "$rc"
}

LOG_FILE="/var/log/imagineos-install-codecs.log"
: > "$LOG_FILE" 2>/dev/null || true
chmod 644 "$LOG_FILE" 2>/dev/null || true
echo "[$(date -Is)] Starting ImagineOS Extra Media Codecs installer" >> "$LOG_FILE" 2>/dev/null || true

# Scope codec transactions strictly to the 4 Packman + Slowroll repos (prevents stalls/conflicts from 40 other 3rd-party repos!)
CODEC_REPOS=(--repo packman-slowroll --repo slowroll-update --repo slowroll-oss --repo slowroll-non-oss)
CORE_PKGS=(vlc-codecs gstreamer-plugins-libav gstreamer-plugins-ugly gstreamer-plugins-ugly-codecs)

IN_INSTALLER=0
[[ "${1:-}" == "--in-installer" ]] && IN_INSTALLER=1
IS_IMMUTABLE=0
if [[ "$IN_INSTALLER" -eq 0 ]] && command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
    IS_IMMUTABLE=1
fi

if [[ "$IN_INSTALLER" -eq 1 ]]; then
    _ORIG_RESOLV_LINK=""
    _ORIG_RESOLV_BAK=""
    _cleanup_chroot_dns() {
        if [[ -n "${_ORIG_RESOLV_LINK:-}" ]]; then
            ln -sfn "$_ORIG_RESOLV_LINK" /etc/resolv.conf 2>/dev/null || true
        elif [[ -n "${_ORIG_RESOLV_BAK:-}" && -f "$_ORIG_RESOLV_BAK" ]]; then
            mv -f "$_ORIG_RESOLV_BAK" /etc/resolv.conf 2>/dev/null || true
        fi
    }
    if ! curl -fsSI --max-time 6 https://download.opensuse.org/slowroll/repo/oss/repodata/repomd.xml >/dev/null 2>&1; then
        # Inside YaST/Calamares chroot, /etc/resolv.conf may point to systemd-resolved stub (127.0.0.53) which isn't running yet
        if [[ -L /etc/resolv.conf ]]; then
            _ORIG_RESOLV_LINK="$(readlink /etc/resolv.conf || true)"
            rm -f /etc/resolv.conf
        elif [[ -f /etc/resolv.conf ]]; then
            _ORIG_RESOLV_BAK="/tmp/imagineos-resolv.bak.$$"
            cp -a /etc/resolv.conf "$_ORIG_RESOLV_BAK"
        fi
        trap _cleanup_chroot_dns EXIT
        if [[ -s /var/tmp/imagineos-stage/instsys-resolv.conf ]]; then
            cp -f /var/tmp/imagineos-stage/instsys-resolv.conf /etc/resolv.conf
        elif [[ -s /run/NetworkManager/resolv.conf ]]; then
            cp -f /run/NetworkManager/resolv.conf /etc/resolv.conf
        else
            printf 'nameserver 1.1.1.1\nnameserver 9.9.9.9\n' > /etc/resolv.conf
        fi
    fi
    if ! curl -fsSI --max-time 8 https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/Essentials/repodata/repomd.xml >/dev/null 2>&1; then
        echo "[*] Internet unreachable (offline install) — skipping optional codecs during install." >> "$LOG_FILE"
        exit 0
    fi
fi

if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    echo "PROGRESS:10:Immutable root detected — installing codecs into next atomic snapshot..."
    zypper --non-interactive --gpg-auto-import-keys refresh packman-slowroll openh264 slowroll-update slowroll-oss slowroll-non-oss >> "$LOG_FILE" 2>&1 || true
    echo "PROGRESS:40:Installing Packman multimedia codecs via transactional-update..."
    transactional-update --non-interactive --continue pkg in --allow-vendor-change --allow-downgrade --auto-agree-with-licenses \
        "${CORE_PKGS[@]}" >> "$LOG_FILE" 2>&1
    RC_IMM=$?
    echo "PROGRESS:80:Installing optional Cisco OpenH264 browser codec..."
    transactional-update --non-interactive --continue pkg in --auto-agree-with-licenses mozilla-openh264 >> "$LOG_FILE" 2>&1 || true
    if [[ "$RC_IMM" -eq 0 || "$RC_IMM" -eq 102 || "$RC_IMM" -eq 103 ]]; then
        echo "PROGRESS:100:Extra media codecs installed in new atomic snapshot — reboot once to activate!"
        exit 0
    fi
    exit "$RC_IMM"
fi

wait_for_zypper_lock 8 || exit 7
echo "PROGRESS:10:Refreshing Packman Essentials & OpenH264 repositories..."
for _ref_try in 1 2 3; do
    zypper --non-interactive --gpg-auto-import-keys refresh packman-slowroll openh264 slowroll-update slowroll-oss slowroll-non-oss 2>&1 | tee -a "$LOG_FILE"
    _ref_rc=${PIPESTATUS[0]}
    [[ "$_ref_rc" -ne 7 ]] && break
    wait_for_zypper_lock 10 || break
done

echo "PROGRESS:35:Installing VLC & GStreamer multimedia codecs from Packman Essentials..."
RC1=1
for _try in 1 2 3 4 5; do
    wait_for_zypper_lock 35 || { RC1=7; break; }
    zypper --non-interactive --gpg-auto-import-keys --no-refresh in --oldpackage --allow-vendor-change --auto-agree-with-licenses \
        "${CODEC_REPOS[@]}" "${CORE_PKGS[@]}" 2>&1 | tee -a "$LOG_FILE"
    RC1=${PIPESTATUS[0]}
    [[ "$RC1" -ne 7 ]] && break
    echo "PROGRESS:35:Package manager busy (attempt ${_try}/5) — waiting to retry..."
    sleep 3
done

# Fallback to safe PTY conflict resolver only if non-interactive hit a Packman version-lag conflict
if [[ "$RC1" -ne 0 && "$RC1" -ne 102 && "$RC1" -ne 103 && "$RC1" -ne 7 ]]; then
    echo "PROGRESS:45:Resolving Packman/Slowroll codec version alignment safely..."
    run_zypper_retry 45 zypper --gpg-auto-import-keys --no-refresh in --oldpackage --allow-vendor-change --auto-agree-with-licenses \
        "${CODEC_REPOS[@]}" "${CORE_PKGS[@]}" 2>&1 | tee -a "$LOG_FILE"
    RC1=${PIPESTATUS[0]}
fi

if rpm -q --qf "%{VENDOR}\n" libavcodec62 2>/dev/null | grep -qi packman; then
    echo "PROGRESS:70:FFmpeg/libav multimedia libraries already switched to Packman Essentials."
else
    echo "PROGRESS:65:Switching remaining FFmpeg/libav multimedia libraries to Packman Essentials..."
    zypper --non-interactive --gpg-auto-import-keys --no-refresh dup --from packman-slowroll --allow-vendor-change --allow-downgrade --auto-agree-with-licenses \
        "${CODEC_REPOS[@]}" 2>&1 | tee -a "$LOG_FILE" || true
fi

echo "PROGRESS:85:Installing optional Cisco OpenH264 browser/media extras (best-effort)..."
wait_for_zypper_lock 85 || true
OPT_SKIPPED=0
for opt_pkg in mozilla-openh264 gstreamer-plugin-openh264; do
    if ! zypper --non-interactive --gpg-auto-import-keys --no-refresh in --auto-agree-with-licenses \
        --repo openh264 --repo slowroll-update --repo slowroll-oss "$opt_pkg" >> "$LOG_FILE" 2>&1; then
        echo "[*] Skipping optional ${opt_pkg} (upstream dependency lag; Packman FFmpeg/libav already covers H.264/HEVC/AAC)." | tee -a "$LOG_FILE"
        OPT_SKIPPED=1
    fi
done
[[ "$OPT_SKIPPED" -eq 1 ]] && echo "OPT_SKIPPED:1"

if rpm -q vlc-codecs >/dev/null 2>&1; then
    echo "PROGRESS:100:Extra media codecs installed successfully!"
    exit 0
fi
if [[ "$RC1" -eq 0 || "$RC1" -eq 102 || "$RC1" -eq 103 ]]; then
    echo "PROGRESS:100:Extra media codecs installed successfully!"
    exit 0
fi
echo "PROGRESS:100:Finished with warnings (exit code ${RC1})."
exit "$RC1"
CODECS_APPLY_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-install-codecs.sh"

cat <<'CODECS_POL_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/actions/org.imagineos.codecs.policy"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>ImagineOS Project</vendor>
  <vendor_url>https://imagineos.net</vendor_url>
  <action id="org.imagineos.codecs.install">
    <description>Install Extra Multimedia Codecs</description>
    <message>Authentication is required to install extra multimedia codecs (H.264, HEVC, AAC, VLC codecs).</message>
    <icon_name>applications-multimedia</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin_keep</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-install-codecs.sh</annotate>
  </action>
</policyconfig>
CODECS_POL_EOF

cat <<'SETUP_HELPER_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-setup-helper.sh"
#!/usr/bin/env bash
set -uo pipefail

# ImagineOS Privileged Quick Setup Helper (invoked via pkexec from ImagineOS Welcome)
# Strictly whitelisted actions only.

CMD="${1:-}"
shift || true

wait_for_zypper_lock() {
    local waited=0
    while [[ -f /var/run/zypp.pid ]]; do
        local pid
        pid="$(cat /var/run/zypp.pid 2>/dev/null || true)"
        if [[ -n "$pid" && -d "/proc/${pid}" ]]; then
            if [[ "$waited" -eq 0 ]]; then
                echo "[*] Waiting for another package manager task (PID ${pid}) to finish..."
            fi
            sleep 3
            waited=$((waited + 3))
            [[ "$waited" -ge 180 ]] && return 1
        else
            break
        fi
    done
    return 0
}

validate_user() {
    local u="$1"
    [[ "$u" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || return 1
    id "$u" >/dev/null 2>&1 || return 1
    local uid
    uid="$(id -u "$u" 2>/dev/null || echo 0)"
    [[ "$uid" -ge 1000 && "$uid" -lt 65534 ]] || return 1
    return 0
}

case "$CMD" in
    install-browser)
        PKG="${1:-}"
        case "$PKG" in
            brave-browser|MozillaFirefox|vivaldi-stable|google-chrome-stable|microsoft-edge-stable|opera-stable|librewolf) ;;
            *)
                echo "[!] Unsupported browser package: ${PKG}"
                exit 2
                ;;
        esac
        echo "[*] Preparing to install ${PKG}..."
        wait_for_zypper_lock || { echo "[!] Package manager is busy; please try again shortly."; exit 7; }
        if command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
            transactional-update --non-interactive --continue pkg in --auto-agree-with-licenses "$PKG"
            _rc=$?
            [[ "$_rc" -eq 0 ]] && echo "[+] ${PKG} installed in next atomic snapshot — reboot to use!"
            exit "$_rc"
        fi
        zypper --non-interactive --gpg-auto-import-keys in --auto-agree-with-licenses "$PKG"
        exit $?
        ;;

    tailscale-enable)
        echo "[*] Enabling and starting tailscaled service..."
        systemctl enable --now tailscaled.service
        exit $?
        ;;

    tailscale-disable)
        echo "[*] Disconnecting and disabling Tailscale service..."
        command -v tailscale >/dev/null 2>&1 && tailscale down >/dev/null 2>&1 || true
        systemctl disable --now tailscaled.service
        echo "[+] Tailscale service disabled."
        exit 0
        ;;

    tailscale-down)
        echo "[*] Disconnecting Tailscale..."
        tailscale down
        exit $?
        ;;

    tailscale-up)
        OP_USER="${1:-}"
        shift || true
        if ! validate_user "$OP_USER"; then
            echo "[!] Invalid operator username: ${OP_USER}"
            exit 2
        fi
        SAFE_FLAGS=("--operator=${OP_USER}")
        for f in "$@"; do
            case "$f" in
                --accept-routes|--ssh|--accept-dns=false)
                    SAFE_FLAGS+=("$f")
                    ;;
            esac
        done
        echo "[*] Ensuring tailscaled service is active..."
        systemctl enable --now tailscaled.service
        for _i in 1 2 3 4 5; do
            [[ -S /run/tailscale/tailscaled.sock ]] && break
            sleep 1
        done
        echo "[*] Running: tailscale up ${SAFE_FLAGS[*]}"
        # Run with timeout so interactive login completes or returns auth URL cleanly
        timeout 90 tailscale up "${SAFE_FLAGS[@]}" 2>&1
        RC=$?
        if [[ "$RC" -eq 124 ]]; then
            echo "[*] Waiting for browser authentication — finish logging in on your browser, then click Refresh Status."
            exit 0
        fi
        exit "$RC"
        ;;

    ssh-enable)
        TARGET_USER="${1:-}"
        PUBKEY_FILE="${2:-}"
        if ! validate_user "$TARGET_USER"; then
            echo "[!] Invalid target username: ${TARGET_USER}"
            exit 2
        fi
        TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
        if [[ -z "$TARGET_HOME" || ! -d "$TARGET_HOME" ]]; then
            echo "[!] Home directory not found for ${TARGET_USER}"
            exit 2
        fi

        if ! systemctl list-unit-files sshd.service 2>/dev/null | grep -q sshd.service; then
            echo "[*] Installing openssh-server..."
            wait_for_zypper_lock || { echo "[!] Package manager is busy; please try again shortly."; exit 7; }
            zypper --non-interactive --gpg-auto-import-keys in --auto-agree-with-licenses openssh-server openssh-clients || exit $?
        fi

        if [[ -n "$PUBKEY_FILE" && -f "$PUBKEY_FILE" ]]; then
            KEY_LINE="$(grep -m1 -E '^(ssh-(ed25519|rsa|dss)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) ' "$PUBKEY_FILE" | tr -d '\r' || true)"
            if [[ -n "$KEY_LINE" ]]; then
                mkdir -p "${TARGET_HOME}/.ssh"
                touch "${TARGET_HOME}/.ssh/authorized_keys"
                if ! grep -Fq "$KEY_LINE" "${TARGET_HOME}/.ssh/authorized_keys" 2>/dev/null; then
                    printf '%s\n' "$KEY_LINE" >> "${TARGET_HOME}/.ssh/authorized_keys"
                    echo "[+] Added SSH public key to ${TARGET_HOME}/.ssh/authorized_keys"
                else
                    echo "[*] SSH public key already present in authorized_keys."
                fi
                chown -R "${TARGET_USER}:$(id -gn "$TARGET_USER")" "${TARGET_HOME}/.ssh"
                chmod 700 "${TARGET_HOME}/.ssh"
                chmod 600 "${TARGET_HOME}/.ssh/authorized_keys"
                if command -v restorecon >/dev/null 2>&1; then
                    restorecon -Rv "${TARGET_HOME}/.ssh" >/dev/null 2>&1 || true
                fi
            else
                echo "[!] Provided SSH key did not match a valid OpenSSH public key format (skipped)."
            fi
        fi

        # Harden sshd configuration before exposing port 22 (blocks root SSH logins & limits brute-force retries)
        mkdir -p /etc/ssh/sshd_config.d
        cat <<'SSHD_HARDEN_EOF' > /etc/ssh/sshd_config.d/99-imagineos-hardening.conf
# ImagineOS SSH Hardening Drop-In (created when SSH is enabled via Welcome Quick Setup)
PermitRootLogin no
MaxAuthTries 4
KbdInteractiveAuthentication no
SSHD_HARDEN_EOF
        chmod 0644 /etc/ssh/sshd_config.d/99-imagineos-hardening.conf

        echo "[*] Enabling and starting sshd.service..."
        systemctl enable --now sshd.service || exit $?

        if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active --quiet firewalld.service 2>/dev/null; then
            echo "[*] Opening SSH (port 22) in firewalld..."
            firewall-cmd --add-service=ssh --permanent >/dev/null 2>&1 || true
            firewall-cmd --reload >/dev/null 2>&1 || true
        fi

        EXTRA_G="systemd-journal"
        getent group vboxsf >/dev/null 2>&1 && EXTRA_G="${EXTRA_G},vboxsf"
        usermod -aG "$EXTRA_G" "$TARGET_USER" 2>/dev/null || true

        echo "[+] Host SSH access is now ACTIVE for ${TARGET_USER}!"
        exit 0
        ;;

    ssh-disable)
        echo "[*] Stopping and disabling sshd.service..."
        systemctl disable --now sshd.service >/dev/null 2>&1 || true
        if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active --quiet firewalld.service 2>/dev/null; then
            echo "[*] Closing SSH (port 22) in firewalld..."
            firewall-cmd --remove-service=ssh --permanent >/dev/null 2>&1 || true
            firewall-cmd --reload >/dev/null 2>&1 || true
        fi
        echo "[+] SSH server disabled and firewall port closed."
        exit 0
        ;;

    vboxsf-grant)
        TARGET_USER="${1:-}"
        if ! validate_user "$TARGET_USER"; then
            echo "[!] Invalid username: ${TARGET_USER}"
            exit 2
        fi
        if getent group vboxsf >/dev/null 2>&1; then
            usermod -aG vboxsf "$TARGET_USER"
            echo "[+] Added ${TARGET_USER} to vboxsf group (log out and back in for group change to take effect in desktop apps)."
            exit 0
        else
            echo "[!] vboxsf group does not exist (VirtualBox Guest Additions not installed)."
            exit 1
        fi
        ;;

    mok-enroll)
        if [[ -x /usr/sbin/imagineos-setup-secureboot.sh ]]; then
            /usr/sbin/imagineos-setup-secureboot.sh --mok-only
            exit $?
        else
            echo "[!] imagineos-setup-secureboot.sh not found."
            exit 1
        fi
        ;;

    set-scheduler)
        SCHED="${1:-lavd}"
        case "$SCHED" in
            lavd|bpfland|cosmos|flash|default|eevdf|off) ;;
            *)
                echo "[!] Unsupported scheduler: ${SCHED} (use: lavd, bpfland, cosmos, flash, default)"
                exit 2
                ;;
        esac
        touch /etc/imagineos-scx-configured
        if [[ "$SCHED" == "default" || "$SCHED" == "eevdf" || "$SCHED" == "off" ]]; then
            systemctl disable --now scx.service >/dev/null 2>&1 || true
            echo "[+] Switched to stock Linux EEVDF CPU scheduler (scx.service disabled)."
            exit 0
        fi
        if ! command -v "scx_${SCHED}" >/dev/null 2>&1; then
            echo "[*] Installing official openSUSE scx package..."
            if command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || ! [[ -w /usr ]]; }; then
                transactional-update --non-interactive --continue pkg install -y scx
                echo "[+] Installed scx in next atomic snapshot. Reboot, then run 'imos sched ${SCHED}'."
                exit 0
            else
                zypper --non-interactive --gpg-auto-import-keys in -y scx
            fi
        fi
        SCX_BIN="scx_${SCHED}"
        SCX_EXTRA=""
        if [[ "$SCHED" == "lavd" ]]; then
            SCX_EXTRA="--autopilot"
        fi
        cat <<SCX_CONF_EOF > /etc/default/scx
# Managed by ImagineOS (switch anytime via 'imos sched' or Welcome -> Quick Setup)
SCX_SCHEDULER=${SCX_BIN}
SCX_FLAGS="${SCX_EXTRA}"
SCX_CONF_EOF
        systemctl enable scx.service >/dev/null 2>&1 || true
        systemctl restart scx.service
        sleep 1
        STATE="$(cat /sys/kernel/sched_ext/state 2>/dev/null || echo unknown)"
        OPS="$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo none)"
        echo "[+] Active CPU scheduler: ${SCX_BIN} (sched_ext state=${STATE}, ops=${OPS})"
        ;;

    *)
        echo "[!] Unknown setup action: ${CMD}"
        exit 2
        ;;
esac
SETUP_HELPER_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-setup-helper.sh"

cat <<'SETUP_POL_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/actions/org.imagineos.setup.policy"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>ImagineOS Project</vendor>
  <vendor_url>https://imagineos.net</vendor_url>
  <action id="org.imagineos.setup.run">
    <description>ImagineOS Quick Setup System Action</description>
    <message>Authentication is required to apply the selected ImagineOS Quick Setup change.</message>
    <icon_name>preferences-system</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin_keep</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-setup-helper.sh</annotate>
  </action>
</policyconfig>
SETUP_POL_EOF

mkdir -p "${OVERLAY_DIR}/usr/share/imagineos"
if [[ -f "${PROJECT_DIR}/website/changelog.json" ]]; then
    cp -f "${PROJECT_DIR}/website/changelog.json" "${OVERLAY_DIR}/usr/share/imagineos/changelog.json"
fi

cat <<'WELCOME_GUI_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-welcome"
#!/usr/bin/env python3
"""ImagineOS Welcome, What's New Highlights, First-Boot Media Codecs & Optional Quick Setup."""
import getpass
import glob
import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

STATE_FILE = Path(os.path.expanduser("~/.config/imagineos/welcome.json"))
LEGACY_MARKER = Path(os.path.expanduser("~/.config/imagineos/codecs-prompted"))
CHANGELOG_PATHS = [
    Path("/usr/share/imagineos/changelog.json"),
    Path("/opt/imagineos/changelog.json"),
]
WEB_CHANGELOG_URL = "https://imagineos.net/changelog.html"
SETUP_HELPER = "/usr/sbin/imagineos-setup-helper.sh"

BROWSERS = [
    ("LibreWolf", "librewolf.desktop", "librewolf", ["librewolf"]),
    ("Helium", "helium.desktop", "", ["helium", "/opt/helium/helium"]),
    ("Brave", "brave-browser.desktop", "brave-browser", ["brave-browser", "brave-browser-stable"]),
    ("Firefox", "firefox.desktop", "MozillaFirefox", ["firefox"]),
    ("Vivaldi", "vivaldi-stable.desktop", "vivaldi-stable", ["vivaldi-stable", "vivaldi"]),
    ("Google Chrome", "google-chrome.desktop", "google-chrome-stable", ["google-chrome-stable", "google-chrome"]),
    ("Microsoft Edge", "microsoft-edge.desktop", "microsoft-edge-stable", ["microsoft-edge-stable", "microsoft-edge"]),
    ("Opera", "opera.desktop", "opera-stable", ["opera"]),
]


def is_live_session() -> bool:
    return os.path.isdir("/run/overlay/rootfsbase") or os.path.isdir("/run/rootfsbase")


def codecs_already_installed() -> bool:
    try:
        r = subprocess.run(
            ["rpm", "-q", "vlc-codecs"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


def detect_vm() -> str:
    try:
        r = subprocess.run(
            ["systemd-detect-virt", "--vm"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        val = r.stdout.strip().lower()
        if r.returncode == 0 and val and val != "none":
            return val
    except Exception:
        pass
    return ""


def get_primary_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("1.1.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def browser_is_installed(desktop: str, bins: list[str]) -> bool:
    if os.path.exists(f"/usr/share/applications/{desktop}") or os.path.exists(
        os.path.expanduser(f"~/.local/share/applications/{desktop}")
    ):
        return True
    for b in bins:
        if os.path.isabs(b) and os.path.exists(b):
            return True
        if shutil.which(b):
            return True
    return False


def get_default_browser_desktop() -> str:
    try:
        r = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return ""


def set_default_browser_desktop(desktop: str) -> bool:
    ok = False
    try:
        r = subprocess.run(
            ["xdg-settings", "set", "default-web-browser", desktop],
            capture_output=True,
            text=True,
            timeout=8,
        )
        ok = r.returncode == 0
    except Exception:
        pass
    if shutil.which("kwriteconfig6"):
        try:
            subprocess.run(
                [
                    "kwriteconfig6",
                    "--file",
                    "kdeglobals",
                    "--group",
                    "General",
                    "--key",
                    "BrowserApplication",
                    desktop,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            ok = True
        except Exception:
            pass
    return ok


def get_tailscale_status() -> tuple[str, str]:
    """Return (state_key, display_text): connected | disconnected | disabled | missing."""
    if not shutil.which("tailscale"):
        return ("missing", "Not Installed")
    try:
        svc = subprocess.run(
            ["systemctl", "is-active", "tailscaled.service"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if svc.stdout.strip() != "active":
            return ("disabled", "Service Inactive / Disabled")
        st = subprocess.run(
            ["tailscale", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if st.returncode == 0 and st.stdout.strip():
            data = json.loads(st.stdout)
            bstate = str(data.get("BackendState", ""))
            ips = data.get("TailscaleIPs") or []
            if bstate == "Running":
                ip_str = ips[0] if ips else ""
                return ("connected", f"Connected ({ip_str})" if ip_str else "Connected")
            if bstate == "NeedsLogin":
                return ("disconnected", "Needs Sign-In")
            return ("disconnected", bstate or "Disconnected")
    except Exception:
        pass
    return ("disconnected", "Disconnected")


def get_ssh_status() -> tuple[bool, str]:
    try:
        r = subprocess.run(
            ["systemctl", "is-active", "sshd.service"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        active = r.stdout.strip() == "active"
        if active:
            user = getpass.getuser()
            ip = get_primary_ip()
            return (True, f"Active  (ssh {user}@{ip})")
        return (False, "Inactive — Firewall Closed (Default)")
    except Exception:
        return (False, "Inactive")


def get_secureboot_status() -> tuple[str, str]:
    if not os.path.isdir("/sys/firmware/efi"):
        return ("bios", "Legacy BIOS (Secure Boot N/A)")
    if not shutil.which("mokutil"):
        return ("unknown", "UEFI (mokutil not installed)")
    try:
        r = subprocess.run(["mokutil", "--sb-state"], capture_output=True, text=True, timeout=4)
        out = (r.stdout + "\n" + r.stderr).strip()
        if "SecureBoot enabled" in out:
            return ("enabled", "UEFI Secure Boot Enabled")
        if "SecureBoot disabled" in out:
            return ("disabled", "UEFI Secure Boot Disabled")
        return ("unknown", out.splitlines()[0] if out else "UEFI")
    except Exception:
        return ("unknown", "UEFI")


def load_changelog() -> dict:
    for p in CHANGELOG_PATHS:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("releases"):
                    return data
            except Exception:
                pass
    return {
        "project": "ImagineOS",
        "releases": [
            {
                "version": "0.9",
                "tag": "v0.9",
                "date": "",
                "channel": "Beta",
                "title": "Welcome to ImagineOS",
                "summary": "KDE Plasma 6 desktop built on openSUSE Slowroll with curated apps and automatic updates.",
                "highlights": [
                    "Vector-crisp HD ImagineOS branding across desktop, login, Plymouth, and Cockpit",
                    "Official GPG-signed ImagineOS RPM repository for seamless system updates",
                    "Adaptive first-boot & x86-64-v3 performance optimization",
                    "One-click optional Extra Media Codecs installer (Packman Essentials + OpenH264)",
                ],
                "sections": {},
            }
        ],
    }


def load_state() -> dict:
    if STATE_FILE.is_file():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "last_seen_version": "",
        "show_on_update": True,
        "codecs_prompted": LEGACY_MARKER.exists(),
    }


def save_state(state: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        if state.get("codecs_prompted"):
            LEGACY_MARKER.write_text("done\n", encoding="utf-8")
    except Exception:
        pass


class CodecInstallWorker(QThread):
    progress = pyqtSignal(int, str)
    log_line = pyqtSignal(str)
    finished_install = pyqtSignal(bool, str)

    def run(self):
        pkexec = shutil.which("pkexec") or "/usr/bin/pkexec"
        script = "/usr/sbin/imagineos-install-codecs.sh"
        if not os.path.exists(script):
            self.finished_install.emit(False, "Codec installer helper not found on this system.")
            return
        try:
            proc = subprocess.Popen(
                [pkexec, script],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            last_msg = "Installing extra media codecs..."
            opt_skipped = False
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if line.startswith("PROGRESS:"):
                    parts = line.split(":", 2)
                    if len(parts) == 3:
                        try:
                            pct = int(parts[1])
                        except ValueError:
                            pct = 50
                        last_msg = parts[2].strip()
                        self.progress.emit(pct, last_msg)
                        continue
                elif line.startswith("OPT_SKIPPED:"):
                    opt_skipped = True
                    continue
                if line:
                    self.log_line.emit(line)
            rc = proc.wait()
            if rc == 0:
                if opt_skipped:
                    self.finished_install.emit(
                        True,
                        "Core multimedia codecs installed! Optional gstreamer-plugin-openh264 was skipped (already covered by Packman FFmpeg).",
                    )
                else:
                    self.finished_install.emit(True, last_msg or "Extra media codecs installed successfully!")
            elif rc in (126, 127):
                self.finished_install.emit(False, "Codec installation cancelled (authentication was not completed).")
            elif rc == 7:
                self.finished_install.emit(
                    False,
                    "Another package update (zypper) is still running in the background. Wait a moment and click Install Extra Codecs again.",
                )
            else:
                self.finished_install.emit(False, f"Codec installation exited with code {rc}. Expand Output for details.")
        except Exception as exc:
            self.finished_install.emit(False, f"Error starting codec installer: {exc}")


class SetupActionWorker(QThread):
    log_line = pyqtSignal(str)
    auth_url = pyqtSignal(str)
    finished_action = pyqtSignal(bool, str)

    def __init__(self, args: list[str], title: str, cleanup_path: str = ""):
        super().__init__()
        self.args = args
        self.title = title
        self.cleanup_path = cleanup_path

    def run(self):
        pkexec = shutil.which("pkexec") or "/usr/bin/pkexec"
        if not os.path.exists(SETUP_HELPER):
            self.finished_action.emit(False, "Setup helper script not found on this system.")
            return
        url_re = re.compile(r"(https://login\.tailscale\.com/\S+)")
        opened_url = False
        try:
            proc = subprocess.Popen(
                [pkexec, SETUP_HELPER, *self.args],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if line:
                    self.log_line.emit(line)
                    m = url_re.search(line)
                    if m and not opened_url:
                        opened_url = True
                        self.auth_url.emit(m.group(1))
            rc = proc.wait()
            if rc == 0:
                self.finished_action.emit(True, f"{self.title} completed.")
            elif rc in (126, 127):
                self.finished_action.emit(False, f"{self.title} cancelled (authentication dismissed).")
            else:
                self.finished_action.emit(False, f"{self.title} exited with code {rc}.")
        except Exception as exc:
            self.finished_action.emit(False, f"{self.title} failed: {exc}")
        finally:
            if self.cleanup_path and os.path.exists(self.cleanup_path):
                try:
                    os.remove(self.cleanup_path)
                except Exception:
                    pass


def build_changelog_html(changelog: dict) -> str:
    releases = changelog.get("releases") or []
    section_colors = {
        "Added": "#4ade80",
        "Changed": "#38bdf8",
        "Fixed": "#c084fc",
        "Removed": "#f87171",
        "Security": "#fbbf24",
    }
    tag_colors = {
        "new": "#c084fc",
        "visual": "#f472b6",
        "improved": "#38bdf8",
        "fixed": "#4ade80",
        "licensing": "#fbbf24",
    }
    blocks = []
    for idx, rel in enumerate(releases):
        ver = html.escape(str(rel.get("version", "")))
        date = html.escape(str(rel.get("date", "")))
        channel = html.escape(str(rel.get("status") or rel.get("channel") or "Beta"))
        title = html.escape(str(rel.get("title", f"ImagineOS {ver}")))
        summary = html.escape(str(rel.get("summary", "")))
        badge_bg = "#7c3aed" if idx == 0 else "#2e244d"
        badge_txt = "LATEST" if idx == 0 else channel.upper()
        parts = [
            f'<div style="background-color:#1e1933;border:1px solid #3c2f68;border-radius:10px;padding:14px 16px;margin-bottom:14px;">',
            f'<div style="margin-bottom:6px;">'
            f'<span style="background-color:{badge_bg};color:#ffffff;padding:2px 8px;border-radius:4px;font-size:8.5pt;font-weight:bold;">{badge_txt}</span> '
            f'<span style="font-size:12pt;font-weight:bold;color:#f3e8ff;">ImagineOS {ver}</span> '
            f'<span style="color:#a79bc4;font-size:9pt;">· {date}</span>'
            f'</div>',
            f'<div style="color:#d8b4fe;font-weight:bold;font-size:10pt;margin-bottom:4px;">{title}</div>',
        ]
        if summary:
            parts.append(f'<div style="color:#c4b5e0;font-size:9.5pt;margin-bottom:8px;">{summary}</div>')

        highlights = rel.get("highlights") or []
        if highlights:
            parts.append('<div style="color:#e9d5ff;font-weight:bold;font-size:9.5pt;margin-top:6px;margin-bottom:4px;">Highlights</div>')
            parts.append('<ul style="margin:0 0 8px 18px;padding:0;color:#f3ecff;font-size:9.5pt;">')
            for item in highlights:
                if isinstance(item, dict):
                    t_key = str(item.get("tag", "")).strip().lower()
                    t_lbl = html.escape(t_key.upper()) if t_key else ""
                    t_col = tag_colors.get(t_key, "#c084fc")
                    txt = html.escape(str(item.get("text", "")))
                    prefix = f'<span style="color:{t_col};font-weight:bold;">[{t_lbl}]</span> ' if t_lbl else ""
                    parts.append(f'<li style="margin-bottom:3px;">{prefix}{txt}</li>')
                else:
                    parts.append(f'<li style="margin-bottom:3px;">{html.escape(str(item))}</li>')
            parts.append("</ul>")

        details = rel.get("details") or []
        if details:
            parts.append('<div style="color:#38bdf8;font-weight:bold;font-size:9.5pt;margin-top:8px;margin-bottom:4px;">Detailed Technical Changes</div>')
            parts.append('<ul style="margin:0 0 6px 18px;padding:0;color:#d8cef2;font-size:9.2pt;">')
            for item in details:
                parts.append(f'<li style="margin-bottom:3px;">{html.escape(str(item))}</li>')
            parts.append("</ul>")

        sections = rel.get("sections") or {}
        for sec_name, items in sections.items():
            if not items:
                continue
            color = section_colors.get(sec_name, "#c084fc")
            parts.append(
                f'<div style="color:{color};font-weight:bold;font-size:9.5pt;margin-top:8px;margin-bottom:4px;">{html.escape(str(sec_name))}</div>'
            )
            parts.append('<ul style="margin:0 0 6px 18px;padding:0;color:#e6e1f5;font-size:9.5pt;">')
            for item in items:
                parts.append(f'<li style="margin-bottom:3px;">{html.escape(str(item))}</li>')
            parts.append("</ul>")
        parts.append("</div>")
        blocks.append("".join(parts))

    return (
        '<html><body style="background-color:#120e21;color:#e6e1f5;font-family:\'Noto Sans\',sans-serif;margin:8px;">'
        + "".join(blocks)
        + "</body></html>"
    )


class WelcomeSetupWindow(QMainWindow):
    def __init__(
        self,
        changelog: dict,
        state: dict,
        first_boot: bool = False,
        focus_codecs: bool = False,
        open_tab: str = "",
    ):
        super().__init__()
        self.changelog = changelog
        self.state = state
        self.first_boot = first_boot
        self._worker = None
        self._setup_worker = None
        self._pending_default_desktop = ""
        self._browser_buttons: dict[str, QPushButton] = {}

        releases = changelog.get("releases") or []
        self.latest = releases[0] if releases else {}
        self.latest_ver = str(self.latest.get("version", "0.9"))
        self.codecs_installed = codecs_already_installed()
        self.vm_type = detect_vm()

        self.setWindowTitle(f"ImagineOS {self.latest_ver} — Welcome & Quick Setup")
        self.resize(780, 680)
        self.setMinimumSize(680, 560)

        for icon_path in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(icon_path):
                self.setWindowIcon(QIcon(icon_path))
                break

        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #1a162b;
                color: #ede9fe;
                font-family: "Noto Sans", sans-serif;
                font-size: 10pt;
            }
            QFrame#card {
                background-color: #211b38;
                border: 1px solid #3c2f68;
                border-radius: 10px;
            }
            QFrame#codecCard {
                background-color: #1e1936;
                border: 1px solid #5b3fa8;
                border-radius: 10px;
            }
            QTabWidget::pane {
                border: 1px solid #352a5c;
                border-radius: 8px;
                background-color: #161226;
                padding: 4px;
            }
            QTabBar::tab {
                background-color: #221c3a;
                color: #b9add6;
                border: 1px solid #352a5c;
                border-bottom: none;
                border-top-left-radius: 7px;
                border-top-right-radius: 7px;
                padding: 7px 16px;
                margin-right: 4px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background-color: #7c3aed;
                color: #ffffff;
                border-color: #a855f7;
            }
            QPushButton {
                background-color: #2a2146;
                color: #f3ecff;
                border: 1px solid #493b7a;
                border-radius: 6px;
                padding: 7px 14px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #3b2672;
                border-color: #a855f7;
            }
            QPushButton#primaryBtn {
                background-color: #7c3aed;
                border-color: #a855f7;
                color: #ffffff;
            }
            QPushButton#primaryBtn:hover {
                background-color: #8b5cf6;
            }
            QPushButton#activeBtn {
                background-color: #14532d;
                border-color: #22c55e;
                color: #dcfce7;
            }
            QPushButton#dangerBtn {
                background-color: #3b1728;
                border-color: #be123c;
                color: #fecdd3;
            }
            QPushButton#dangerBtn:hover {
                background-color: #5c1f3a;
                border-color: #fb7185;
            }
            QPushButton#linkBtn {
                background-color: transparent;
                color: #c084fc;
                border: 1px solid #493b7a;
                padding: 5px 11px;
                font-size: 9.2pt;
            }
            QPushButton#linkBtn:hover {
                background-color: #2c214f;
                color: #e9d5ff;
            }
            QPushButton:disabled {
                background-color: #242138;
                color: #6c6885;
                border-color: #322e4a;
            }
            QLineEdit {
                background-color: #120e21;
                color: #ede9fe;
                border: 1px solid #493b7a;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 9.3pt;
            }
            QLineEdit:focus {
                border-color: #a855f7;
            }
            QProgressBar {
                background-color: #130f24;
                border: 1px solid #3c2f68;
                border-radius: 6px;
                text-align: center;
                color: #ffffff;
                height: 20px;
            }
            QProgressBar::chunk {
                background-color: #7c3aed;
                border-radius: 5px;
            }
            QPlainTextEdit, QTextBrowser {
                background-color: #120e21;
                color: #d8cef2;
                border: 1px solid #342a57;
                border-radius: 6px;
            }
            QPlainTextEdit {
                font-family: "Hack", "DejaVu Sans Mono", monospace;
                font-size: 8.8pt;
            }
            QCheckBox {
                color: #c4b5e0;
                spacing: 8px;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        logo = QLabel()
        for icon_path in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(icon_path):
                logo.setPixmap(
                    QPixmap(icon_path).scaled(
                        52,
                        52,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                break
        hdr.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        heading = QLabel("Welcome to ImagineOS")
        heading.setStyleSheet("font-size: 16pt; font-weight: bold; color: #f5f3ff;")
        date_str = str(self.latest.get("date", "")).strip()
        channel_str = str(self.latest.get("status") or self.latest.get("channel") or "Beta").strip()
        sub_text = f"Build {self.latest_ver}  ·  {channel_str}" + (f"  ·  {date_str}" if date_str else "")
        sub = QLabel(sub_text)
        sub.setStyleSheet("color: #c4b5fd; font-size: 9.8pt; font-weight: 600;")
        title_col.addWidget(heading)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)
        root.addLayout(hdr)

        # Tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # --- Tab 1: Overview & Codecs ---
        tab1_scroll = QScrollArea()
        tab1_scroll.setWidgetResizable(True)
        tab1_content = QWidget()
        tab1_content.setStyleSheet("background-color: #161226;")
        t1 = QVBoxLayout(tab1_content)
        t1.setContentsMargins(10, 10, 10, 10)
        t1.setSpacing(12)

        hi_card = QFrame()
        hi_card.setObjectName("card")
        hi_lay = QVBoxLayout(hi_card)
        hi_lay.setContentsMargins(16, 14, 16, 14)
        hi_lay.setSpacing(8)

        hi_top = QHBoxLayout()
        hi_title = QLabel(f"What's New in ImagineOS {self.latest_ver}")
        hi_title.setStyleSheet("font-size: 12pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        hi_top.addWidget(hi_title)
        hi_top.addStretch(1)

        quick_btn = QPushButton("Quick Setup →")
        quick_btn.setObjectName("linkBtn")
        quick_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        hi_top.addWidget(quick_btn)

        full_btn = QPushButton("Detailed Changelog →")
        full_btn.setObjectName("linkBtn")
        full_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        hi_top.addWidget(full_btn)

        web_btn = QPushButton("Open on Web ↗")
        web_btn.setObjectName("linkBtn")
        web_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(WEB_CHANGELOG_URL)))
        hi_top.addWidget(web_btn)
        hi_lay.addLayout(hi_top)

        summary = str(self.latest.get("summary", "")).strip()
        if summary:
            sum_lbl = QLabel(summary)
            sum_lbl.setWordWrap(True)
            sum_lbl.setStyleSheet("color: #c4b5e0; font-size: 9.5pt; background: transparent;")
            hi_lay.addWidget(sum_lbl)

        tag_colors = {
            "new": "#c084fc",
            "visual": "#f472b6",
            "improved": "#38bdf8",
            "fixed": "#4ade80",
            "licensing": "#fbbf24",
        }
        highlights = self.latest.get("highlights") or []
        for item in highlights[:8]:
            if isinstance(item, dict):
                t_key = str(item.get("tag", "")).strip().lower()
                t_col = tag_colors.get(t_key, "#c084fc")
                t_lbl = html.escape(t_key.upper()) if t_key else "NEW"
                txt = html.escape(str(item.get("text", "")))
                markup = f"<span style='color:{t_col};font-weight:bold;'>[{t_lbl}]</span>&nbsp;&nbsp;{txt}"
            else:
                markup = f"<span style='color:#a855f7;font-weight:bold;'>✦</span>&nbsp;&nbsp;{html.escape(str(item))}"
            row_lbl = QLabel(markup)
            row_lbl.setWordWrap(True)
            row_lbl.setTextFormat(Qt.TextFormat.RichText)
            row_lbl.setStyleSheet("color: #f3ecff; font-size: 9.6pt; padding: 1px 0; background: transparent;")
            hi_lay.addWidget(row_lbl)

        t1.addWidget(hi_card)

        # Extra Media Codecs Setup card
        codec_card = QFrame()
        codec_card.setObjectName("codecCard")
        c_lay = QVBoxLayout(codec_card)
        c_lay.setContentsMargins(16, 14, 16, 14)
        c_lay.setSpacing(9)

        c_top = QHBoxLayout()
        c_title = QLabel("Extra Media Codecs Setup")
        c_title.setStyleSheet("font-size: 11.5pt; font-weight: bold; color: #f3e8ff; background: transparent;")
        c_top.addWidget(c_title)
        c_top.addStretch(1)

        self.codec_badge = QLabel()
        self._refresh_codec_badge()
        c_top.addWidget(self.codec_badge)
        c_lay.addLayout(c_top)

        self.codec_status_lbl = QLabel(
            "Install optional patent-encumbered multimedia codecs (H.264, H.265/HEVC, AAC, MP3, VLC codecs) "
            "directly from Packman Essentials & Cisco OpenH264. Kept out of the ISO for clean redistribution."
        )
        self.codec_status_lbl.setWordWrap(True)
        self.codec_status_lbl.setStyleSheet("color: #d4c8ec; font-size: 9.4pt; background: transparent;")
        c_lay.addWidget(self.codec_status_lbl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        c_lay.addWidget(self.progress)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(130)
        self.log_box.setVisible(False)
        c_lay.addWidget(self.log_box)

        c_btns = QHBoxLayout()
        self.details_btn = QPushButton("Show Output")
        self.details_btn.setCheckable(True)
        self.details_btn.setVisible(False)
        self.details_btn.toggled.connect(self.log_box.setVisible)
        c_btns.addWidget(self.details_btn)
        c_btns.addStretch(1)

        self.install_btn = QPushButton(
            "Reinstall / Refresh Codecs" if self.codecs_installed else "Install Extra Media Codecs"
        )
        if not self.codecs_installed:
            self.install_btn.setObjectName("primaryBtn")
        self.install_btn.clicked.connect(self.on_install_codecs)
        c_btns.addWidget(self.install_btn)
        c_lay.addLayout(c_btns)

        t1.addWidget(codec_card)
        t1.addStretch(1)
        tab1_scroll.setWidget(tab1_content)
        self.tabs.addTab(tab1_scroll, "Overview & Codecs")

        # --- Tab 2: Quick Setup (Optional) ---
        tab2_scroll = QScrollArea()
        tab2_scroll.setWidgetResizable(True)
        tab2_content = QWidget()
        tab2_content.setStyleSheet("background-color: #161226;")
        t2 = QVBoxLayout(tab2_content)
        t2.setContentsMargins(10, 10, 10, 10)
        t2.setSpacing(12)

        intro_lbl = QLabel(
            "Optional post-install setup tools — everything below is 100% optional and can be changed or skipped anytime."
        )
        intro_lbl.setWordWrap(True)
        intro_lbl.setStyleSheet("color: #c4b5e0; font-size: 9.4pt; background: transparent;")
        t2.addWidget(intro_lbl)

        # Card 2A: Default Web Browser
        br_card = QFrame()
        br_card.setObjectName("card")
        br_lay = QVBoxLayout(br_card)
        br_lay.setContentsMargins(16, 14, 16, 14)
        br_lay.setSpacing(8)

        br_top = QHBoxLayout()
        br_title = QLabel("Default Web Browser")
        br_title.setStyleSheet("font-size: 11.2pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        br_top.addWidget(br_title)
        br_top.addStretch(1)
        self.browser_badge = QLabel()
        br_top.addWidget(self.browser_badge)
        br_lay.addLayout(br_top)

        br_desc = QLabel(
            "Switch instantly between pre-installed browsers (LibreWolf, Helium) or install and set another browser from ImagineOS repos."
        )
        br_desc.setWordWrap(True)
        br_desc.setStyleSheet("color: #c4b5e0; font-size: 9.2pt; background: transparent;")
        br_lay.addWidget(br_desc)

        br_grid = QGridLayout()
        br_grid.setSpacing(8)
        for idx, (b_name, b_desk, b_pkg, b_bins) in enumerate(BROWSERS):
            btn = QPushButton(b_name)
            btn.clicked.connect(
                lambda _checked=False, n=b_name, d=b_desk, p=b_pkg, bi=b_bins: self.on_select_browser(n, d, p, bi)
            )
            self._browser_buttons[b_desk] = btn
            br_grid.addWidget(btn, idx // 4, idx % 4)
        br_lay.addLayout(br_grid)
        t2.addWidget(br_card)

        # Card 2B: Tailscale VPN Setup Wizard (Optional)
        ts_card = QFrame()
        ts_card.setObjectName("card")
        ts_lay = QVBoxLayout(ts_card)
        ts_lay.setContentsMargins(16, 14, 16, 14)
        ts_lay.setSpacing(8)

        ts_top = QHBoxLayout()
        ts_title = QLabel("Tailscale VPN Setup (Optional)")
        ts_title.setStyleSheet("font-size: 11.2pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        ts_top.addWidget(ts_title)
        ts_top.addStretch(1)
        self.ts_badge = QLabel()
        ts_top.addWidget(self.ts_badge)
        ts_lay.addLayout(ts_top)

        ts_desc = QLabel(
            "Connect this machine to your private Tailscale mesh network (opens browser sign-in automatically) or disable Tailscale if you don't use it."
        )
        ts_desc.setWordWrap(True)
        ts_desc.setStyleSheet("color: #c4b5e0; font-size: 9.2pt; background: transparent;")
        ts_lay.addWidget(ts_desc)

        ts_opts = QHBoxLayout()
        self.ts_routes_cb = QCheckBox("Accept Subnet Routes")
        self.ts_ssh_cb = QCheckBox("Enable Tailscale SSH")
        self.ts_tray_cb = QCheckBox("Open Trayscale Tray Icon")
        self.ts_tray_cb.setChecked(True)
        ts_opts.addWidget(self.ts_routes_cb)
        ts_opts.addWidget(self.ts_ssh_cb)
        ts_opts.addWidget(self.ts_tray_cb)
        ts_opts.addStretch(1)
        ts_lay.addLayout(ts_opts)

        ts_btns = QHBoxLayout()
        self.ts_connect_btn = QPushButton("Connect / Sign In to Tailscale")
        self.ts_connect_btn.setObjectName("primaryBtn")
        self.ts_connect_btn.clicked.connect(self.on_tailscale_connect)
        ts_btns.addWidget(self.ts_connect_btn)

        self.ts_disc_btn = QPushButton("Disconnect")
        self.ts_disc_btn.clicked.connect(self.on_tailscale_disconnect)
        ts_btns.addWidget(self.ts_disc_btn)

        self.ts_disable_btn = QPushButton("Disable Service")
        self.ts_disable_btn.setObjectName("dangerBtn")
        self.ts_disable_btn.clicked.connect(self.on_tailscale_disable)
        ts_btns.addWidget(self.ts_disable_btn)

        ts_refresh_btn = QPushButton("Refresh")
        ts_refresh_btn.setObjectName("linkBtn")
        ts_refresh_btn.clicked.connect(self.refresh_quick_setup_status)
        ts_btns.addWidget(ts_refresh_btn)
        ts_btns.addStretch(1)
        ts_lay.addLayout(ts_btns)
        t2.addWidget(ts_card)

        # Card 2C: VM Integration & Optional Host Access (SSH + Shared Folders)
        vm_card = QFrame()
        vm_card.setObjectName("codecCard" if self.vm_type else "card")
        vm_lay = QVBoxLayout(vm_card)
        vm_lay.setContentsMargins(16, 14, 16, 14)
        vm_lay.setSpacing(8)

        vm_top = QHBoxLayout()
        vm_heading = (
            f"VM Integration & Host Access ({self.vm_type.upper()} Detected)"
            if self.vm_type
            else "Remote SSH Host Access (Optional)"
        )
        vm_title = QLabel(vm_heading)
        vm_title.setStyleSheet("font-size: 11.2pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        vm_top.addWidget(vm_title)
        vm_top.addStretch(1)
        self.ssh_badge = QLabel()
        vm_top.addWidget(self.ssh_badge)
        vm_lay.addLayout(vm_top)

        vm_desc = QLabel(
            "OpenSSH Server is pre-installed but disabled & firewall-closed by default for security. "
            "Optionally enable SSH access for your host machine and import an SSH public key (SELinux labels applied automatically)."
        )
        vm_desc.setWordWrap(True)
        vm_desc.setStyleSheet("color: #c4b5e0; font-size: 9.2pt; background: transparent;")
        vm_lay.addWidget(vm_desc)

        self.sf_status_lbl = QLabel()
        self.sf_status_lbl.setWordWrap(True)
        self.sf_status_lbl.setStyleSheet("color: #a5f3fc; font-size: 9pt; background: transparent;")
        vm_lay.addWidget(self.sf_status_lbl)

        key_row = QHBoxLayout()
        self.ssh_key_input = QLineEdit()
        self.ssh_key_input.setPlaceholderText("Optional: paste host SSH public key (ssh-ed25519 AAAA...)")
        key_row.addWidget(self.ssh_key_input, 1)

        import_key_btn = QPushButton("Import .pub File...")
        import_key_btn.setObjectName("linkBtn")
        import_key_btn.clicked.connect(self.on_import_ssh_key)
        key_row.addWidget(import_key_btn)
        vm_lay.addLayout(key_row)

        vm_btns = QHBoxLayout()
        self.ssh_enable_btn = QPushButton("Enable Host SSH Access")
        self.ssh_enable_btn.setObjectName("primaryBtn")
        self.ssh_enable_btn.clicked.connect(self.on_ssh_enable)
        vm_btns.addWidget(self.ssh_enable_btn)

        self.ssh_disable_btn = QPushButton("Disable SSH & Close Port")
        self.ssh_disable_btn.setObjectName("dangerBtn")
        self.ssh_disable_btn.clicked.connect(self.on_ssh_disable)
        vm_btns.addWidget(self.ssh_disable_btn)

        if self.vm_type == "oracle":
            self.vboxsf_btn = QPushButton("Fix Shared Folder Group (vboxsf)")
            self.vboxsf_btn.clicked.connect(self.on_vboxsf_grant)
            vm_btns.addWidget(self.vboxsf_btn)

        vm_btns.addStretch(1)
        vm_lay.addLayout(vm_btns)
        t2.addWidget(vm_card)

        # Card 2D: Secure Boot & MOK Enrollment
        sb_card = QFrame()
        sb_card.setObjectName("card")
        sb_lay = QVBoxLayout(sb_card)
        sb_lay.setContentsMargins(16, 14, 16, 14)
        sb_lay.setSpacing(8)

        sb_top = QHBoxLayout()
        sb_title = QLabel("UEFI Secure Boot & MOK Key Enrollment")
        sb_title.setStyleSheet("font-size: 11.2pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        sb_top.addWidget(sb_title)
        sb_top.addStretch(1)
        self.sb_badge = QLabel()
        sb_top.addWidget(self.sb_badge)
        sb_lay.addLayout(sb_top)

        sb_desc = QLabel(
            "If you see the blue MokManager screen on reboot (with Secure Boot enabled or after installing NVIDIA/VirtualBox drivers), "
            "choose: <b>Enroll MOK → Continue → Yes</b> and enter the one-time password <b>imagineos</b>, then select <b>Reboot</b>."
        )
        sb_desc.setWordWrap(True)
        sb_desc.setTextFormat(Qt.TextFormat.RichText)
        sb_desc.setStyleSheet("color: #c4b5e0; font-size: 9.2pt; background: transparent;")
        sb_lay.addWidget(sb_desc)

        sb_btns = QHBoxLayout()
        self.mok_btn = QPushButton("Queue Secure Boot MOK Enrollment (Password: imagineos)")
        self.mok_btn.clicked.connect(self.on_mok_enroll)
        sb_btns.addWidget(self.mok_btn)
        sb_btns.addStretch(1)
        sb_lay.addLayout(sb_btns)
        t2.addWidget(sb_card)

        # Card 2E: CPU Scheduler (sched_ext) & Benchmarks
        sched_card = QFrame()
        sched_card.setObjectName("card")
        sc_lay = QVBoxLayout(sched_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(8)

        sc_top = QHBoxLayout()
        sc_title = QLabel("CPU Scheduler (sched_ext) & Performance Benchmarks")
        sc_title.setStyleSheet("font-size: 11.2pt; font-weight: bold; color: #e9d5ff; background: transparent;")
        sc_top.addWidget(sc_title)
        sc_top.addStretch(1)
        self.scx_badge = QLabel()
        sc_top.addWidget(self.scx_badge)
        sc_lay.addLayout(sc_top)

        sc_desc = QLabel(
            "Switch live between CachyOS/SteamOS-class <b>sched_ext</b> eBPF CPU schedulers and stock Linux <b>EEVDF</b> "
            "(100% Secure Boot compatible, zero reboot needed). Run <b>imos bench</b> to compare wakeup latency, CPU, memory, and NVMe I/O."
        )
        sc_desc.setWordWrap(True)
        sc_desc.setTextFormat(Qt.TextFormat.RichText)
        sc_desc.setStyleSheet("color: #c4b5e0; font-size: 9.2pt; background: transparent;")
        sc_lay.addWidget(sc_desc)

        sc_btns = QHBoxLayout()
        sc_btns.setSpacing(8)
        for label, key in [
            ("scx_lavd (Gaming / Auto)", "lavd"),
            ("scx_bpfland (Desktop)", "bpfland"),
            ("scx_cosmos", "cosmos"),
            ("Stock EEVDF", "default"),
        ]:
            b = QPushButton(label)
            b.clicked.connect(lambda _c=False, k=key, lbl=label: self.on_set_scheduler(k, lbl))
            sc_btns.addWidget(b)
        bench_btn = QPushButton("Run Benchmark")
        bench_btn.setObjectName("secondary")
        bench_btn.clicked.connect(self.on_run_benchmark)
        sc_btns.addWidget(bench_btn)
        sc_btns.addStretch(1)
        sc_lay.addLayout(sc_btns)
        t2.addWidget(sched_card)

        # Shared Quick Setup output box
        self.setup_status_lbl = QLabel("")
        self.setup_status_lbl.setWordWrap(True)
        self.setup_status_lbl.setStyleSheet("color: #c4b5fd; font-size: 9.4pt; font-weight: 600; background: transparent;")
        self.setup_status_lbl.setVisible(False)
        t2.addWidget(self.setup_status_lbl)

        self.setup_log_box = QPlainTextEdit()
        self.setup_log_box.setReadOnly(True)
        self.setup_log_box.setMaximumHeight(130)
        self.setup_log_box.setVisible(False)
        t2.addWidget(self.setup_log_box)

        t2.addStretch(1)
        tab2_scroll.setWidget(tab2_content)
        self.tabs.addTab(tab2_scroll, "Quick Setup")

        # --- Tab 3: Detailed Changelog ---
        tab3 = QWidget()
        tab3.setStyleSheet("background-color: #161226;")
        t3 = QVBoxLayout(tab3)
        t3.setContentsMargins(8, 8, 8, 8)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(build_changelog_html(self.changelog))
        t3.addWidget(browser)
        self.tabs.addTab(tab3, "Detailed Changelog")

        # Footer
        foot = QHBoxLayout()
        self.show_updates_cb = QCheckBox("Show What's New after future updates")
        self.show_updates_cb.setChecked(bool(self.state.get("show_on_update", True)))
        self.show_updates_cb.toggled.connect(self._persist_preferences)
        foot.addWidget(self.show_updates_cb)
        foot.addStretch(1)

        if shutil.which("imagineos-updater") or os.path.exists("/usr/bin/imagineos-updater"):
            upd_btn = QPushButton("System Updater")
            upd_btn.clicked.connect(self._open_updater)
            foot.addWidget(upd_btn)

        self.close_btn = QPushButton("Done")
        self.close_btn.clicked.connect(self.close)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

        self.refresh_quick_setup_status()

        if open_tab == "setup":
            self.tabs.setCurrentIndex(1)
        elif focus_codecs:
            self.tabs.setCurrentIndex(0)
            self.install_btn.setFocus()

    def _set_badge(self, lbl: QLabel, text: str, tone: str):
        styles = {
            "green": "background:#14532d;color:#bbf7d0;border:1px solid #22c55e;",
            "purple": "background:#3b1d7a;color:#e9d5ff;border:1px solid #a855f7;",
            "amber": "background:#451a03;color:#fde68a;border:1px solid #f59e0b;",
            "muted": "background:#242138;color:#b9add6;border:1px solid #493b7a;",
        }
        lbl.setText(text)
        lbl.setStyleSheet(
            styles.get(tone, styles["muted"])
            + "border-radius:10px;padding:2px 10px;font-size:8.6pt;font-weight:bold;"
        )

    def _refresh_codec_badge(self):
        if self.codecs_installed:
            self._set_badge(self.codec_badge, "✓ Installed", "green")
        else:
            self._set_badge(self.codec_badge, "Recommended on First Boot", "purple")

    def refresh_quick_setup_status(self):
        # 1. Default browser
        cur_desk = get_default_browser_desktop()
        cur_name = cur_desk.replace(".desktop", "") if cur_desk else "Not Set"
        for b_name, b_desk, b_pkg, b_bins in BROWSERS:
            btn = self._browser_buttons[b_desk]
            installed = browser_is_installed(b_desk, b_bins)
            if cur_desk == b_desk:
                cur_name = b_name
                btn.setText(f"✓ {b_name}")
                btn.setObjectName("activeBtn")
                btn.setToolTip(f"{b_name} is your current default web browser.")
            elif installed:
                btn.setText(b_name)
                btn.setObjectName("")
                btn.setToolTip(f"Switch default browser to {b_name} (already installed).")
            else:
                btn.setText(f"+ {b_name}")
                btn.setObjectName("")
                btn.setToolTip(f"Install {b_name} ({b_pkg}) and set as default browser.")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._set_badge(self.browser_badge, f"Default: {cur_name}", "purple")

        # 2. Tailscale
        ts_key, ts_txt = get_tailscale_status()
        ts_tone = "green" if ts_key == "connected" else ("amber" if ts_key == "disconnected" else "muted")
        self._set_badge(self.ts_badge, ts_txt, ts_tone)

        # 3. SSH & Shared Folders
        ssh_on, ssh_txt = get_ssh_status()
        self._set_badge(self.ssh_badge, ssh_txt, "green" if ssh_on else "muted")
        sf_dirs = sorted(d for d in glob.glob("/media/*") if os.path.isdir(d))
        if self.vm_type == "oracle":
            in_vboxsf = False
            try:
                g = subprocess.run(["id", "-nG"], capture_output=True, text=True, timeout=3)
                in_vboxsf = "vboxsf" in g.stdout.split()
            except Exception:
                pass
            sf_list = ", ".join(sf_dirs) if sf_dirs else "None mounted yet"
            self.sf_status_lbl.setText(
                f"VirtualBox Shared Folders: {sf_list}  ·  vboxsf group: {'✓ active' if in_vboxsf else 'not active yet'}"
            )
            self.sf_status_lbl.setVisible(True)
        elif sf_dirs:
            self.sf_status_lbl.setText(f"Mounted shared/media folders: {', '.join(sf_dirs)}")
            self.sf_status_lbl.setVisible(True)
        else:
            self.sf_status_lbl.setVisible(False)

        # 4. Secure Boot
        sb_key, sb_txt = get_secureboot_status()
        sb_tone = "green" if sb_key == "enabled" else ("amber" if sb_key == "disabled" else "muted")
        self._set_badge(self.sb_badge, sb_txt, sb_tone)
        self.mok_btn.setEnabled(sb_key != "bios")

        # 5. CPU Scheduler (sched_ext)
        scx_state_p = Path("/sys/kernel/sched_ext/state")
        scx_ops_p = Path("/sys/kernel/sched_ext/root/ops")
        if scx_state_p.exists():
            st = scx_state_p.read_text(encoding="utf-8", errors="ignore").strip()
            ops = scx_ops_p.read_text(encoding="utf-8", errors="ignore").strip() if scx_ops_p.exists() else ""
            if st == "enabled" and ops:
                self._set_badge(self.scx_badge, f"Active: {ops}", "green")
            else:
                self._set_badge(self.scx_badge, "Active: EEVDF (Stock)", "amber")
        else:
            self._set_badge(self.scx_badge, "sched_ext unavailable", "muted")

    def _run_setup_action(self, args: list[str], title: str, cleanup_path: str = ""):
        if self._setup_worker is not None and self._setup_worker.isRunning():
            return
        self.setup_status_lbl.setText(f"Running: {title}...")
        self.setup_status_lbl.setVisible(True)
        self.setup_log_box.clear()
        self.setup_log_box.setVisible(True)
        w = SetupActionWorker(args, title, cleanup_path=cleanup_path)
        w.log_line.connect(self.setup_log_box.appendPlainText)
        w.auth_url.connect(self._open_tailscale_url)
        w.finished_action.connect(self._on_setup_done)
        self._setup_worker = w
        w.start()

    def _open_tailscale_url(self, url: str):
        self.setup_status_lbl.setText("Opening Tailscale login page in your browser...")
        QDesktopServices.openUrl(QUrl(url))

    def _on_setup_done(self, ok: bool, msg: str):
        if ok and self._pending_default_desktop:
            desk = self._pending_default_desktop
            self._pending_default_desktop = ""
            set_default_browser_desktop(desk)
            msg = f"Browser installed and set as default ({desk.replace('.desktop', '')})!"
        else:
            self._pending_default_desktop = ""
        self.setup_status_lbl.setText(msg)
        self.refresh_quick_setup_status()

    def on_select_browser(self, name: str, desktop: str, pkg: str, bins: list[str]):
        if browser_is_installed(desktop, bins):
            ok = set_default_browser_desktop(desktop)
            self.setup_status_lbl.setText(
                f"✓ Default web browser set to {name}." if ok else f"Could not update default browser to {name}."
            )
            self.setup_status_lbl.setVisible(True)
            self.refresh_quick_setup_status()
        elif pkg:
            self._pending_default_desktop = desktop
            self._run_setup_action(["install-browser", pkg], f"Install {name}")

    def on_tailscale_connect(self):
        user = getpass.getuser()
        args = ["tailscale-up", user]
        if self.ts_routes_cb.isChecked():
            args.append("--accept-routes")
        if self.ts_ssh_cb.isChecked():
            args.append("--ssh")
        if self.ts_tray_cb.isChecked() and shutil.which("flatpak"):
            try:
                subprocess.Popen(
                    ["flatpak", "run", "dev.deedles.Trayscale"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                pass
        self._run_setup_action(args, "Tailscale Sign-In")

    def on_tailscale_disconnect(self):
        self._run_setup_action(["tailscale-down"], "Disconnect Tailscale")

    def on_tailscale_disable(self):
        self._run_setup_action(["tailscale-disable"], "Disable Tailscale Service")

    def on_import_ssh_key(self):
        start_dir = "/media" if os.path.isdir("/media") and os.listdir("/media") else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Host SSH Public Key (.pub or authorized_keys)",
            start_dir,
            "SSH Public Keys (*.pub authorized_keys);;All Files (*)",
        )
        if path:
            try:
                for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if line.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-", "sk-ssh-")):
                        self.ssh_key_input.setText(line)
                        self.setup_status_lbl.setText(f"Loaded SSH public key from {path}.")
                        self.setup_status_lbl.setVisible(True)
                        return
                self.setup_status_lbl.setText("No valid OpenSSH public key line found in selected file.")
                self.setup_status_lbl.setVisible(True)
            except Exception as exc:
                self.setup_status_lbl.setText(f"Could not read key file: {exc}")
                self.setup_status_lbl.setVisible(True)

    def on_ssh_enable(self):
        user = getpass.getuser()
        key_txt = self.ssh_key_input.text().strip()
        tmp_path = ""
        args = ["ssh-enable", user]
        if key_txt:
            fd, tmp_path = tempfile.mkstemp(prefix="imagineos-sshkey-", suffix=".pub")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(key_txt + "\n")
            os.chmod(tmp_path, 0o644)
            args.append(tmp_path)
        self._run_setup_action(args, "Enable Host SSH Access", cleanup_path=tmp_path)

    def on_ssh_disable(self):
        self._run_setup_action(["ssh-disable"], "Disable SSH Access")

    def on_vboxsf_grant(self):
        self._run_setup_action(["vboxsf-grant", getpass.getuser()], "Grant vboxsf Shared Folder Access")

    def on_mok_enroll(self):
        self._run_setup_action(["mok-enroll"], "Queue Secure Boot MOK Enrollment")

    def on_set_scheduler(self, key: str, label: str):
        self._run_setup_action(["set-scheduler", key], f"Switch CPU Scheduler -> {label}")

    def on_run_benchmark(self):
        konsole = shutil.which("konsole")
        if konsole:
            try:
                subprocess.Popen([konsole, "--hold", "-e", "imos", "bench"], start_new_session=True)
                return
            except Exception:
                pass
        self.setup_status_lbl.setText("Run 'imos bench' in Konsole to start the performance benchmark.")
        self.setup_status_lbl.setVisible(True)

    def _persist_preferences(self):
        self.state["last_seen_version"] = self.latest_ver
        self.state["show_on_update"] = self.show_updates_cb.isChecked()
        self.state["codecs_prompted"] = True
        save_state(self.state)

    def _open_updater(self):
        cmd = shutil.which("imagineos-updater") or "/usr/bin/imagineos-updater"
        try:
            subprocess.Popen([cmd], start_new_session=True)
        except Exception:
            pass

    def on_install_codecs(self):
        self._persist_preferences()
        self.install_btn.setEnabled(False)
        self.close_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.details_btn.setVisible(True)
        self.progress.setValue(5)
        self.codec_status_lbl.setText("Authenticating and installing extra multimedia codecs...")
        w = CodecInstallWorker()
        w.progress.connect(self._on_progress)
        w.log_line.connect(self.log_box.appendPlainText)
        w.finished_install.connect(self._on_done)
        self._worker = w
        w.start()

    def _on_progress(self, pct: int, msg: str):
        self.progress.setValue(pct)
        self.codec_status_lbl.setText(msg)

    def _on_done(self, ok: bool, msg: str):
        self.progress.setValue(100 if ok else 0)
        self.codec_status_lbl.setText(msg)
        self.close_btn.setEnabled(True)
        if ok:
            self.codecs_installed = True
            self._refresh_codec_badge()
            self.install_btn.setText("Reinstall / Refresh Codecs")
            self.install_btn.setObjectName("")
            self.install_btn.setEnabled(True)
        else:
            self.install_btn.setEnabled(True)
            self.details_btn.setChecked(True)

    def closeEvent(self, event):
        if (self._worker is not None and self._worker.isRunning()) or (
            self._setup_worker is not None and self._setup_worker.isRunning()
        ):
            event.ignore()
            return
        self._persist_preferences()
        event.accept()


def should_show_on_autostart(changelog: dict, state: dict) -> bool:
    if is_live_session():
        return False
    releases = changelog.get("releases") or []
    latest_ver = str(releases[0].get("version", "")) if releases else ""
    last_seen = str(state.get("last_seen_version", ""))
    codecs_prompted = bool(state.get("codecs_prompted", False))
    show_on_update = bool(state.get("show_on_update", True))

    # Always show once on genuine first boot (never seen welcome and never prompted for codecs)
    if not last_seen and not codecs_prompted:
        return True
    # Show on login after updating to a newer ImagineOS release if user kept updates popup enabled
    if show_on_update and latest_ver and last_seen != latest_ver:
        return True
    return False


if __name__ == "__main__":
    first_boot = "--first-boot" in sys.argv
    focus_codecs = "--focus-codecs" in sys.argv
    open_tab = "setup" if "--tab=setup" in sys.argv else ""
    changelog = load_changelog()
    state = load_state()

    if first_boot:
        if not should_show_on_autostart(changelog, state):
            sys.exit(0)
        time.sleep(10)

    app = QApplication(sys.argv)
    win = WelcomeSetupWindow(
        changelog=changelog,
        state=state,
        first_boot=first_boot,
        focus_codecs=focus_codecs,
        open_tab=open_tab,
    )
    win.show()
    sys.exit(app.exec())

WELCOME_GUI_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-welcome"

cat <<'CODECS_WRAPPER_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-install-codecs"
#!/usr/bin/env bash
exec /usr/bin/imagineos-welcome --focus-codecs "$@"
CODECS_WRAPPER_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-install-codecs"

cat <<'WELCOME_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/imagineos-welcome.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Welcome & What's New
GenericName=Welcome & Release Highlights
Comment=View what's new in ImagineOS and install optional extra media codecs
Exec=/usr/bin/imagineos-welcome
Icon=imagineos-start
Terminal=false
Categories=System;Utility;
StartupNotify=true
WELCOME_DESK_EOF

cat <<'CODECS_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/imagineos-install-codecs.desktop"
[Desktop Entry]
Type=Application
Name=Install Media Codecs
GenericName=Multimedia Codecs Installer
Comment=Install optional patented H.264, HEVC, AAC, and VLC multimedia codecs on demand
Exec=/usr/bin/imagineos-install-codecs
Icon=applications-multimedia
Terminal=false
Categories=AudioVideo;System;Settings;
StartupNotify=true
CODECS_DESK_EOF

cat <<'CODECS_AUTO_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/imagineos-codecs-firstboot.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Welcome & First-Boot Setup
Comment=Shows What's New highlights and optional extra media codecs setup on first boot or after updates
Exec=/usr/bin/imagineos-welcome --first-boot
Icon=imagineos-start
Terminal=false
X-KDE-autostart-phase=2
CODECS_AUTO_EOF

cat <<'BOOT_OPT_AUTOSTART_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/imagineos-boot-opt-notify.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Boot Optimizer Notifier
Comment=Displays a notice while first-boot or new-hardware boot optimization runs
Exec=/usr/bin/imagineos-boot-opt-notify
Icon=preferences-system-performance
Terminal=false
X-KDE-autostart-phase=2
BOOT_OPT_AUTOSTART_EOF

# Pre-installed Browser Extensions Policies (ZERO user interaction!)
# 1. LibreWolf: full privacy defaults + uBlock Origin, Bitwarden & SponsorBlock (also offline .xpi in distribution/extensions/)
cat <<'LW_POL_EOF' > "${OVERLAY_DIR}/etc/librewolf/policies/policies.json"
{
    "policies": {
        "AIControls": {
            "Translations": { "Value": "available" },
            "PDFAltText": { "Value": "blocked" },
            "SmartTabGroups": { "Value": "blocked" },
            "LinkPreviewKeyPoints": { "Value": "blocked" },
            "SidebarChatbot": { "Value": "blocked" },
            "SmartWindow": { "Value": "blocked" },
            "SpeechRecognition": { "Value": "blocked" }
        },
        "AppUpdateURL": "https://localhost",
        "DisableAppUpdate": true,
        "DisableDefaultBrowserAgent": true,
        "DisableFeedbackCommands": true,
        "DisableFirefoxStudies": true,
        "DisableRemoteImprovements": true,
        "DisableSetDesktopBackground": false,
        "DisableTelemetry": true,
        "DontCheckDefaultBrowser": true,
        "EncryptedMediaExtensions": { "Enabled": false },
        "Extensions": {
            "Install": [
                "https://addons.mozilla.org/firefox/downloads/latest/sponsorblock/latest.xpi"
            ]
        },
        "ExtensionSettings": {
            "*": {
                "blocked_install_message": "LibreWolf does not allow installing Language Packs.",
                "installation_mode": "allowed",
                "allowed_types": ["dictionary", "extension", "sitepermission", "theme"]
            },
            "uBlock0@raymondhill.net": {
                "install_url": "https://addons.mozilla.org/firefox/downloads/latest/uBlock0@raymondhill.net/latest.xpi",
                "installation_mode": "normal_installed",
                "private_browsing": true
            },
            "{446900e4-71c2-419f-a6a7-df9c091e268b}": {
                "install_url": "https://addons.mozilla.org/firefox/downloads/latest/bitwarden-password-manager/latest.xpi",
                "installation_mode": "normal_installed",
                "private_browsing": true
            },
            "{76aabc99-c1a8-4c1e-832b-d4f2941d5a7a}": {
                "install_url": "https://addons.mozilla.org/firefox/downloads/latest/catppuccin-mocha-mauve-git/latest.xpi",
                "installation_mode": "normal_installed"
            }
        },
        "Preferences": {
            "extensions.activeThemeID": {
                "Value": "{76aabc99-c1a8-4c1e-832b-d4f2941d5a7a}",
                "Status": "default"
            },
            "layout.css.prefers-color-scheme.content-override": {
                "Value": 0,
                "Status": "default"
            },
            "ui.systemUsesDarkTheme": {
                "Value": 1,
                "Status": "default"
            }
        },
        "FirefoxHome": {
            "Weather": false,
            "TopSites": false,
            "SponsoredTopSites": false,
            "Highlights": false,
            "Stories": false,
            "SponsoredStories": false
        },
        "FirefoxSuggest": {
            "WebSuggestions": false,
            "SponsoredSuggestions": false,
            "ImproveSuggest": false
        },
        "HttpsOnlyMode": "enabled",
        "NoDefaultBookmarks": true,
        "OverridePostUpdatePage": "",
        "SkipTermsOfUse": true,
        "UserMessaging": {
            "UrlbarInterventions": false,
            "SkipOnboarding": true,
            "MoreFromMozilla": false,
            "FirefoxLabs": false
        }
    }
}
LW_POL_EOF

# LibreWolf system override defaults: ImagineOS dark purple theme & dark web preference
cat <<'LW_OVR_EOF' > "${OVERLAY_DIR}/etc/librewolf/librewolf.overrides.cfg"
// ImagineOS Purple Dark defaults (Catppuccin Mocha Mauve signed theme + dark scheme)
defaultPref("extensions.activeThemeID", "{76aabc99-c1a8-4c1e-832b-d4f2941d5a7a}");
defaultPref("layout.css.prefers-color-scheme.content-override", 0);
defaultPref("ui.systemUsesDarkTheme", 1);
LW_OVR_EOF

# 2. Helium Browser (Chromium-based; already bundles MV2 uBlock Origin natively) + Bitwarden, SponsorBlock & ImagineOS Purple theme
cat <<'CR_POL_EOF' > "${OVERLAY_DIR}/etc/chromium/policies/managed/imagineos-extensions.json"
{
    "BrowserThemeColor": "#7c3aed",
    "MetricsReportingEnabled": false,
    "UrlKeyedAnonymizedDataCollectionEnabled": false,
    "SearchSuggestEnabled": false,
    "NetworkPredictionOptions": 2,
    "ExtensionSettings": {
        "nngceckbapebfimnlniiiahkandclblb": {
            "installation_mode": "normal_installed",
            "update_url": "https://clients2.google.com/service/update2/crx"
        },
        "mnjggcdmjocbbbhaepdhchncahnbgone": {
            "installation_mode": "normal_installed",
            "update_url": "https://clients2.google.com/service/update2/crx"
        }
    }
}
CR_POL_EOF

# 3. Euro-Office ImagineOS Purple Dark Theme (Start Screen index.html + all 6 editor app.css + dark config defaults)
mkdir -p "${OVERLAY_DIR}/etc/skel/.config/euro-office" \
         "${OVERLAY_DIR}/etc/skel/.config/Euro-Office" \
         "${OVERLAY_DIR}/etc/skel/.config/onlyoffice" \
         "${OVERLAY_DIR}/etc/skel/.local/share/euro-office/desktopeditors"
cat <<'EO_CONF_EOF' > "${OVERLAY_DIR}/etc/skel/.config/euro-office/DesktopEditors.conf"
[General]
UITheme=theme-dark
uitheme=theme-dark
EO_CONF_EOF
cp "${OVERLAY_DIR}/etc/skel/.config/euro-office/DesktopEditors.conf" "${OVERLAY_DIR}/etc/skel/.config/Euro-Office/DesktopEditors.conf"
cp "${OVERLAY_DIR}/etc/skel/.config/euro-office/DesktopEditors.conf" "${OVERLAY_DIR}/etc/skel/.config/onlyoffice/DesktopEditors.conf"
cp "${OVERLAY_DIR}/etc/skel/.config/euro-office/DesktopEditors.conf" "${OVERLAY_DIR}/etc/skel/.local/share/euro-office/desktopeditors/app.conf"

cat <<'EO_THEME_SCRIPT_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-theme-euro-office.sh"
#!/usr/bin/env bash
set -euo pipefail

EO_ROOT="/opt/euro-office/euro-office"
EO_APPS_DIR="${EO_ROOT}/editors/web-apps/apps"
[[ -d "$EO_ROOT" ]] || exit 0

# A. Patch Euro-Office Start Screen / Portal (/opt/euro-office/euro-office/index.html)
EO_INDEX="${EO_ROOT}/index.html"
if [[ -f "$EO_INDEX" ]] && ! grep -q "IMAGINEOS_PURPLE_PORTAL" "$EO_INDEX"; then
    python3 - "$EO_INDEX" <<'PYINDEX'
import sys
from pathlib import Path

p = Path(sys.argv[1])
html = p.read_text(encoding="utf-8", errors="ignore")
style = """<style id="IMAGINEOS_PURPLE_PORTAL">
:root, .theme-dark, .theme-contrast-dark, .theme-night, .theme-type-dark, .theme-system {
  --background-normal: #1e1e2e !important;
  --background-tabbar: #161128 !important;
  --background-button: #2a2146 !important;
  --background-primary-button: #7c3aed !important;
  --background-accent-button: #7c3aed !important;
  --background-scroll-thumb: #4c2d8a !important;
  --background-action-panel: #161128 !important;
  --background-icon-normal: #261f42 !important;
  --background-normal-element-light: #261f42 !important;
  --background-normal-element: #1e1e2e !important;
  --highlight-button-hover: #35295c !important;
  --highlight-button-pressed: #4c2d8a !important;
  --highlight-button-pressed-hover: #5b35a6 !important;
  --highlight-accent-button-hover: #8b5cf6 !important;
  --highlight-accent-button-pressed: #6d28d9 !important;
  --highlight-primary-button-hover: #8b5cf6 !important;
  --highlight-primary-button-pressed: #6d28d9 !important;
  --highlight-header-button-hover: rgba(192, 132, 252, 0.16) !important;
  --highlight-text-select: rgba(168, 85, 247, 0.45) !important;
  --highlight-scroll-thumb-hover: #6d28d9 !important;
  --highlight-sidebar-item-pressed: #3b2672 !important;
  --highlight-toolbar-tab-underline-document: #a855f7 !important;
  --border-tabbar: #342a57 !important;
  --border-divider: #2d244d !important;
  --border-regular-control: #43376e !important;
  --border-control-focus: #a855f7 !important;
  --border-sidebar: #2d244d !important;
  --border-sidebar-icon: #4c3d7a !important;
  --text-normal: #e6e1f5 !important;
  --text-normal-pressed: #ffffff !important;
  --text-secondary: #b9add6 !important;
  --text-tertiary: #8c7db0 !important;
  --text-link: #c084fc !important;
  --text-inverse: #ffffff !important;
  --text-contrast-background: #ffffff !important;
  --icon-normal: #d8b4fe !important;
  --chb-background-normal: #161128 !important;
  --chb-background-checked: #7c3aed !important;
  --chb-border-normal: #43376e !important;
  --chb-border-checked: #a855f7 !important;
}
html, body {
  background-color: #1e1e2e !important;
  color: #e6e1f5 !important;
}
</style>"""
if "</head>" in html:
    html = html.replace("</head>", style + "</head>", 1)
else:
    html = html + style
p.write_text(html, encoding="utf-8")
PYINDEX
fi

# B. Patch all 6 Euro-Office editor stylesheets (.theme-dark, .theme-contrast-dark, .theme-night, .theme-type-dark, :root)
IMAGINEOS_EO_CSS='
/* IMAGINEOS_PURPLE_THEME */
:root, .theme-dark, .theme-contrast-dark, .theme-night, .theme-type-dark, .theme-system {
  --toolbar-header-document: #161128 !important;
  --toolbar-header-spreadsheet: #161128 !important;
  --toolbar-header-presentation: #161128 !important;
  --toolbar-header-pdf: #161128 !important;
  --toolbar-header-visio: #161128 !important;
  --text-toolbar-header-on-background-document: #161128 !important;
  --text-toolbar-header-on-background-spreadsheet: #161128 !important;
  --text-toolbar-header-on-background-presentation: #161128 !important;
  --text-toolbar-header-on-background-pdf: #161128 !important;
  --text-toolbar-header-on-background-visio: #161128 !important;
  --background-normal: #1e1e2e !important;
  --background-toolbar: #1b1630 !important;
  --background-toolbar-tab: #1b1630 !important;
  --background-toolbar-additional: #261f42 !important;
  --background-pane: #1b1630 !important;
  --background-pane-additional: #261f42 !important;
  --background-contrast-popover: #161128 !important;
  --background-accent-button: #7c3aed !important;
  --background-primary-dialog-button: #7c3aed !important;
  --background-notification-popover: #2a2146 !important;
  --highlight-button-hover: #35295c !important;
  --highlight-button-pressed: #4c2d8a !important;
  --highlight-button-pressed-hover: #5b35a6 !important;
  --highlight-primary-dialog-button-hover: #8b5cf6 !important;
  --highlight-text-select: rgba(168, 85, 247, 0.45) !important;
  --border-toolbar: #342a57 !important;
  --border-divider: #2d244d !important;
  --border-regular-control: #43376e !important;
  --border-preview-hover: #7c3aed !important;
  --border-preview-select: #a855f7 !important;
  --border-control-focus: #a855f7 !important;
  --border-button-pressed-focus: #c084fc !important;
  --text-normal: #e6e1f5 !important;
  --text-secondary: #b9add6 !important;
  --text-link: #c084fc !important;
  --text-link-hover: #d8b4fe !important;
  --text-link-active: #a855f7 !important;
  --text-link-visited: #c084fc !important;
}
'

for css in \
    "${EO_APPS_DIR}/documenteditor/main/app.css" \
    "${EO_APPS_DIR}/documenteditor/forms/app.css" \
    "${EO_APPS_DIR}/spreadsheeteditor/main/app.css" \
    "${EO_APPS_DIR}/presentationeditor/main/app.css" \
    "${EO_APPS_DIR}/pdfeditor/main/app.css" \
    "${EO_APPS_DIR}/visioeditor/main/app.css"; do
    if [[ -f "$css" ]] && ! grep -q "IMAGINEOS_PURPLE_THEME" "$css"; then
        printf '%s\n' "$IMAGINEOS_EO_CSS" >> "$css"
    fi
done
EO_THEME_SCRIPT_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-theme-euro-office.sh"

cat <<'UPDATER_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/imagineos-updater.desktop"
[Desktop Entry]
Type=Application
Name=System Updater (Chameleon)
GenericName=Software Updates
Comment=Check for and install ImagineOS system, Flatpak, AppImage, Nix & Snap updates via Chameleon
Exec=/usr/bin/chameleon-installer --updates
Icon=chameleon-installer
Terminal=false
Categories=System;Settings;PackageManager;
StartupNotify=true
UPDATER_DESK_EOF

cat <<'UPD_NOTIFY_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-update-notifier"
#!/usr/bin/env bash
sleep 90
if ! command -v notify-send >/dev/null 2>&1; then
    exit 0
fi
REFRESH_OUT="$(pkexec /usr/sbin/imagineos-refresh-repos.sh 2>/dev/null || true)"
RPM_COUNT="$(printf '%s\n' "$REFRESH_OUT" | grep -c '^RPM_UPDATE|' || true)"
FP_SYS="$(printf '%s\n' "$REFRESH_OUT" | grep -c '^FP_SYS_UPDATE|' || true)"
FP_USR=0
if command -v flatpak >/dev/null 2>&1; then
    flatpak update --appstream --user -y --noninteractive >/dev/null 2>&1 || true
    FP_USR="$(flatpak remote-ls --user --updates --columns=application 2>/dev/null | grep -c . || true)"
fi
FP_COUNT=$((FP_SYS + FP_USR))
TOTAL=$((RPM_COUNT + FP_COUNT))
if [ "$TOTAL" -gt 0 ]; then
    notify-send -i system-software-update -a "ImagineOS Updater" \
        "System Updates Available (${TOTAL})" \
        "RPM packages: ${RPM_COUNT} | Flatpak apps: ${FP_COUNT}. Click System Updater in the panel to update."
fi
UPD_NOTIFY_BIN_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-update-notifier"

cat <<'UPD_NOTIFY_DESK_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/imagineos-update-notifier.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Update Notifier
Comment=Checks for available system and Flatpak updates after login
Exec=/usr/bin/imagineos-update-notifier
Icon=system-software-update
Terminal=false
X-KDE-autostart-phase=2
UPD_NOTIFY_DESK_EOF

# System-wide Flatpak remotes (boredsquirrel/Flatpak-remotes — strictly above outdated-signatures warning)
# plus Bazaar, ProtonUp-Qt, Aerion Mail, and DaVinci Resolve Flatpak meta-installer bundle
cat <<'FP_SETUP_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-setup-flatpaks.sh"
#!/usr/bin/env bash
exec >> /var/log/imagineos-flatpaks.log 2>&1
set -ux
echo "=== ImagineOS Flatpak Setup started at $(date) ==="

ensure_aerion_default_mail() {
    # Ensure Aerion is set as default mailto handler for existing users who haven't explicitly set another client
    for uhome in /home/*; do
        [ -d "$uhome" ] || continue
        u_owner="$(stat -c '%u:%g' "$uhome" 2>/dev/null || true)"
        ma="${uhome}/.config/mimeapps.list"
        if [ -f "$ma" ]; then
            if ! grep -q '^x-scheme-handler/mailto=' "$ma" 2>/dev/null; then
                python3 - "$ma" <<'PYMA' || true
import sys
from pathlib import Path
p = Path(sys.argv[1])
lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
out = []
inserted = False
for i, ln in enumerate(lines):
    out.append(ln)
    if ln.strip() == "[Default Applications]" and not inserted:
        out.append("x-scheme-handler/mailto=io.github.hkdb.Aerion.desktop;")
        inserted = True
if not inserted:
    out.extend(["", "[Default Applications]", "x-scheme-handler/mailto=io.github.hkdb.Aerion.desktop;"])
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PYMA
                [ -n "$u_owner" ] && chown "$u_owner" "$ma" 2>/dev/null || true
            fi
        fi
    done
}

# Fast-path: if core apps are already installed and Aerion was already provisioned (respecting manual uninstall), finish immediately
if flatpak remotes --system --columns=name 2>/dev/null | grep -qx "flathub" && \
   flatpak info --system io.github.kolunmi.Bazaar >/dev/null 2>&1 && \
   flatpak info --system net.davidotek.pupgui2 >/dev/null 2>&1 && \
   { [ -f /var/lib/imagineos/aerion-provisioned ] || flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1; }; then
    if flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1; then
        mkdir -p /var/lib/imagineos
        touch /var/lib/imagineos/aerion-provisioned
    fi
    ensure_aerion_default_mail
    echo "[+] Core Flatpaks already provisioned; disabling service."
    systemctl disable imagineos-flathub.service 2>/dev/null || true
    exit 0
fi

# Wait up to 90s for real HTTPS connectivity before attempting remote additions
ONLINE=0
for i in $(seq 1 30); do
    if curl -fsS --max-time 5 https://dl.flathub.org/repo/flathub.flatpakrepo >/dev/null 2>&1; then
        ONLINE=1
        break
    fi
    sleep 3
done

if [ "$ONLINE" != "1" ]; then
    echo "[!] Network not reachable yet; exiting to retry later."
    exit 1
fi

# Add verified Flatpak remotes (boredsquirrel/Flatpak-remotes, strictly above outdated-signatures section)
flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
flatpak remote-add --system --if-not-exists fedora oci+https://registry.fedoraproject.org || true
flatpak remote-add --system --if-not-exists elementaryos https://flatpak.elementary.io/repo.flatpakrepo || true
if [ -s /etc/pki/imagineos-gpg/eos-flatpak-keyring.gpg ]; then
    flatpak remote-add --system --if-not-exists --gpg-import=/etc/pki/imagineos-gpg/eos-flatpak-keyring.gpg eos-apps https://ostree.endlessm.com/ostree/eos-apps || true
    flatpak remote-add --system --if-not-exists --gpg-import=/etc/pki/imagineos-gpg/eos-flatpak-keyring.gpg eos-sdk https://ostree.endlessm.com/ostree/eos-sdk || true
fi
flatpak remote-add --system --if-not-exists pureos https://store.puri.sm/repo/stable/pureos.flatpakrepo || true
flatpak remote-add --system --if-not-exists igalia https://software.igalia.com/flatpak-refs/igalia.flatpakrepo || true
flatpak remote-add --system --if-not-exists flathub-beta https://flathub.org/beta-repo/flathub-beta.flatpakrepo || true
flatpak remote-add --system --if-not-exists gnome-nightly https://nightly.gnome.org/gnome-nightly.flatpakrepo || true
flatpak remote-add --system --if-not-exists webkit-sdk https://software.igalia.com/flatpak-refs/webkit-sdk.flatpakrepo || true

# Install core Flatpak apps independently so one hiccup never blocks another
flatpak info --system io.github.kolunmi.Bazaar >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub io.github.kolunmi.Bazaar || true
flatpak info --system net.davidotek.pupgui2 >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub net.davidotek.pupgui2 || true
flatpak info --system it.mijorus.gearlever >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub it.mijorus.gearlever || true
flatpak info --system io.github.prateekmedia.appimagepool >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub io.github.prateekmedia.appimagepool || true
flatpak info --system dev.deedles.Trayscale >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub dev.deedles.Trayscale || true
if [ ! -f /var/lib/imagineos/aerion-provisioned ]; then
    flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1 || flatpak install --system -y --noninteractive flathub io.github.hkdb.Aerion || true
fi

# Install bundled DaVinci Resolve Flatpak meta-installer (night199uk/resolve-flatpak)
if [ -s /opt/imagineos-extras/davinci-resolve.flatpak ]; then
    flatpak install --system -y --noninteractive /opt/imagineos-extras/davinci-resolve.flatpak || true
fi

if flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1; then
    mkdir -p /var/lib/imagineos
    touch /var/lib/imagineos/aerion-provisioned
fi

ensure_aerion_default_mail

update-desktop-database /usr/share/applications 2>/dev/null || true
gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true

# Disable service ONLY once Bazaar, ProtonUp-Qt, and Aerion are confirmed installed
if flatpak info --system io.github.kolunmi.Bazaar >/dev/null 2>&1 && \
   flatpak info --system net.davidotek.pupgui2 >/dev/null 2>&1 && \
   { [ -f /var/lib/imagineos/aerion-provisioned ] || flatpak info --system io.github.hkdb.Aerion >/dev/null 2>&1; }; then
    echo "[+] ImagineOS Flatpak setup complete at $(date)!"
    systemctl disable imagineos-flathub.service 2>/dev/null || true
    exit 0
fi

echo "[!] One or more Flatpak apps did not finish installing; leaving service enabled for retry."
exit 1
FP_SETUP_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-setup-flatpaks.sh"

mkdir -p "${OVERLAY_DIR}/etc/systemd/system"
cat <<'FH_UNIT_EOF' > "${OVERLAY_DIR}/etc/systemd/system/imagineos-flathub.service"
[Unit]
Description=ImagineOS Flatpak Remotes & Core Apps Setup
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=1200
StartLimitBurst=5

[Service]
Type=simple
ExecStart=/usr/sbin/imagineos-setup-flatpaks.sh
Restart=on-failure
RestartSec=120s

[Install]
WantedBy=multi-user.target
FH_UNIT_EOF

# Unified repository & GPG pre-trust configurator (Core Slowroll + Tier 1, 2 & 3 — Tier 4 excluded)
cat <<'REPO_CFG_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-configure-repos.sh"
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${1:-/}"
ROOT_DIR="${ROOT_DIR%/}"
REPOS_DIR="${ROOT_DIR}/etc/zypp/repos.d"
GPG_DIR="${ROOT_DIR}/etc/pki/imagineos-gpg"
mkdir -p "$REPOS_DIR"

# Disable any optical/USB installation media repos
for f in "${REPOS_DIR}"/*.repo; do
    [ -f "$f" ] || continue
    if grep -qiE '^(baseurl|url)=(cd|dvd|hd|iso|relurl):' "$f"; then
        sed -i 's/^enabled=1/enabled=0/' "$f"
    fi
done

write_repo() {
    local alias="$1"
    local name="$2"
    local url="$3"
    local prio="$4"
    local keyfile="$5"
    local repo_gpg="${6:-1}"

    cat <<EOF > "${REPOS_DIR}/${alias}.repo"
[${alias}]
name=${name}
enabled=1
autorefresh=1
baseurl=${url}
priority=${prio}
gpgcheck=1
pkg_gpgcheck=1
repo_gpgcheck=${repo_gpg}
gpgkey=file:///etc/pki/imagineos-gpg/${keyfile}
EOF
}

# --- Official ImagineOS Repo (Priority 75 — delivers OTA updates for ImagineOS packages & themes) ---
write_repo "imagineos"          "ImagineOS Official Repository"              "https://rinkydinkyproject.github.io/imagineos-repo/"                75 "imagineos.key"
# --- Core Slowroll & Codec Repos (Priorities 80-99; slowroll-update always wins on Mesa/DRI/core libs) ---
write_repo "slowroll-update"    "openSUSE Slowroll Update"                   "https://download.opensuse.org/update/slowroll/repo/oss/"            80 "slowroll-update.key"
write_repo "packman-slowroll"   "Packman Essentials (Slowroll)"              "https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/Essentials/" 90 "packman.key"
write_repo "openh264"           "OpenH264 Video Codec (openSUSE)"            "https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/"          90 "openh264.key"
write_repo "slowroll-oss"       "openSUSE Slowroll OSS"                      "https://download.opensuse.org/slowroll/repo/oss/"                   99 "slowroll-oss.key"
write_repo "slowroll-non-oss"   "openSUSE Slowroll Non-OSS"                  "https://download.opensuse.org/slowroll/repo/non-oss/"               99 "slowroll-oss.key"
# --- Slowroll Gaming, Multimedia & Browser Repos (Priority 105 — supply extra apps without overriding Slowroll Mesa/core libs) ---
write_repo "librewolf"          "LibreWolf Official Repository"              "https://rpm.librewolf.net/"                                         105 "librewolf.key"
write_repo "games-tools"        "openSUSE Games Tools (Slowroll)"            "https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/" 105 "games-tools.key"
write_repo "games"              "openSUSE Games (Slowroll)"                  "https://download.opensuse.org/repositories/games/openSUSE_Slowroll/" 105 "games.key"
write_repo "emulators"          "openSUSE Emulators (Slowroll)"              "https://download.opensuse.org/repositories/Emulators/openSUSE_Slowroll/" 105 "emulators.key"
write_repo "multimedia-apps"    "openSUSE Multimedia Apps (Slowroll)"        "https://download.opensuse.org/repositories/multimedia:/apps/openSUSE_Slowroll/" 105 "multimedia-apps.key"

# --- Tier 1: Hardware Drivers, Native Slowroll OBS & Standalone Vendor Repos (Priorities 100-105) ---
write_repo "nvidia"               "NVIDIA Proprietary Drivers"                   "https://download.nvidia.com/opensuse/tumbleweed/"                                              100 "nvidia.key"
write_repo "hardware"             "openSUSE Hardware Utilities (Slowroll)"       "https://download.opensuse.org/repositories/hardware/openSUSE_Slowroll/"                        105 "hardware.key"
write_repo "hardware-razer"       "openSUSE OpenRazer Hardware (Slowroll)"       "https://download.opensuse.org/repositories/hardware:/razer/openSUSE_Slowroll/"                 105 "hardware-razer.key"
write_repo "graphics"             "openSUSE Graphics & Creative (Slowroll)"      "https://download.opensuse.org/repositories/graphics/openSUSE_Slowroll/"                        105 "graphics.key"
write_repo "multimedia-proaudio"  "openSUSE ProAudio (Slowroll)"                 "https://download.opensuse.org/repositories/multimedia:/proaudio/openSUSE_Slowroll/"            105 "multimedia-proaudio.key"
write_repo "virtualization"       "openSUSE Virtualization (Slowroll)"           "https://download.opensuse.org/repositories/Virtualization/openSUSE_Slowroll/"                  105 "virtualization.key"
write_repo "filesystems"          "openSUSE Filesystems (Slowroll)"              "https://download.opensuse.org/repositories/filesystems/openSUSE_Slowroll/"                     105 "filesystems.key"
write_repo "signal"               "Signal Desktop (Slowroll)"                    "https://download.opensuse.org/repositories/network:/im:/signal/openSUSE_Slowroll/"             105 "signal.key"
write_repo "vscodium"             "VSCodium Official Repository"                 "https://paulcarroty.gitlab.io/vscodium-deb-rpm-repo/rpms/"                                     105 "vscodium.key"
write_repo "vscode"               "Visual Studio Code (Microsoft)"               "https://packages.microsoft.com/yumrepos/vscode/"                                               105 "microsoft.key"
write_repo "tailscale"            "Tailscale VPN"                                "https://pkgs.tailscale.com/stable/opensuse/tumbleweed/x86_64/"                                 105 "tailscale.key"
write_repo "mullvad"              "Mullvad VPN"                                  "https://repository.mullvad.net/rpm/stable/x86_64/"                                             105 "mullvad.key"
write_repo "1password"            "1Password Stable"                             "https://downloads.1password.com/linux/rpm/stable/x86_64/"                                      105 "1password.key"
write_repo "gh-cli"               "GitHub CLI (gh)"                              "https://cli.github.com/packages/rpm/"                                                          105 "gh-cli.key"
write_repo "sublime-text"         "Sublime Text Stable"                          "https://download.sublimetext.com/rpm/stable/x86_64/"                                           105 "sublime-text.key"
write_repo "brave"                "Brave Browser"                                "https://brave-browser-rpm-release.s3.brave.com/x86_64/"                                        105 "brave.key"
write_repo "vivaldi"              "Vivaldi Browser"                              "https://repo.vivaldi.com/archive/rpm/x86_64/"                                                  105 "vivaldi.key"

# --- Tier 2: Native Slowroll Community & Niche OBS Repos (Priority 110 — never overrides core/Tier 1) ---
write_repo "devel-tools"          "openSUSE Developer Tools (Slowroll)"          "https://download.opensuse.org/repositories/devel:/tools/openSUSE_Slowroll/"                    110 "devel-tools.key"
write_repo "science"              "openSUSE Science & CAD (Slowroll)"            "https://download.opensuse.org/repositories/science/openSUSE_Slowroll/"                         110 "science.key"
write_repo "education"            "openSUSE Education (Slowroll)"                "https://download.opensuse.org/repositories/Education/openSUSE_Slowroll/"                       110 "education.key"
write_repo "sauerland-hardware"   "Sauerland Hardware Drivers (Slowroll)"        "https://download.opensuse.org/repositories/home:/Sauerland:/hardware/openSUSE_Slowroll/"       110 "sauerland-hardware.key"
write_repo "home-ecsos"           "Community Apps - ecsos (Slowroll)"            "https://download.opensuse.org/repositories/home:/ecsos/openSUSE_Slowroll/"                     110 "home-ecsos.key"
write_repo "home-dead-mozay"      "Community Apps - Dead_Mozay (Slowroll)"       "https://download.opensuse.org/repositories/home:/Dead_Mozay/openSUSE_Slowroll/"                110 "home-dead-mozay.key"
write_repo "home-kamikazow"       "Community Apps - KAMiKAZOW (Slowroll)"        "https://download.opensuse.org/repositories/home:/KAMiKAZOW/openSUSE_Slowroll/"                 110 "home-kamikazow.key"

# --- Tier 3: Proprietary & GPU Compute Vendor Repos (Priority 115 — opt-in apps/compute only) ---
write_repo "google-chrome"        "Google Chrome"                                "https://dl.google.com/linux/chrome/rpm/stable/x86_64/"                                         115 "google-chrome.key"
write_repo "microsoft-edge"       "Microsoft Edge"                               "https://packages.microsoft.com/yumrepos/edge/"                                                 115 "microsoft.key"
write_repo "opera"                "Opera Browser"                                "https://rpm.opera.com/rpm/"                                                                    115 "opera.key"
write_repo "nordvpn"              "NordVPN"                                      "https://repo.nordvpn.com/yum/nordvpn/centos/x86_64/"                                           115 "nordvpn.key"
write_repo "teamviewer"           "TeamViewer"                                   "https://linux.teamviewer.com/yum/stable/main/binary-x86_64/"                                   115 "teamviewer.key"
write_repo "anydesk"              "AnyDesk"                                      "https://rpm.anydesk.com/opensuse/x86_64/"                                                      115 "anydesk.key"
write_repo "zerotier"             "ZeroTier"                                     "https://download.zerotier.com/redhat/fc/40/"                                                   115 "zerotier.key" 0
write_repo "amd-rocm"             "AMD ROCm Compute"                             "https://repo.radeon.com/rocm/zyp/latest/main/"                                                 115 "amd-rocm.key"
write_repo "nvidia-cuda"          "NVIDIA CUDA Toolkit"                          "https://developer.download.nvidia.com/compute/cuda/repos/opensuse15/x86_64/"                   115 "nvidia-cuda.key"

# Skip rpm --import when generating staging overlay files as non-root (--files-only)
if [ "${2:-}" = "--files-only" ]; then
    exit 0
fi

# Pre-import ALL cached repository GPG public keys into RPM DB so Myrlyn & zypper NEVER prompt to trust keys!
if [ -d "$GPG_DIR" ]; then
    for k in "${GPG_DIR}"/*.key; do
        [ -s "$k" ] || continue
        if [ -n "$ROOT_DIR" ]; then
            rpm --root "$ROOT_DIR" --import "$k" 2>/dev/null || true
        else
            rpm --import "$k" 2>/dev/null || true
        fi
    done
fi
REPO_CFG_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-configure-repos.sh"
"${OVERLAY_DIR}/usr/sbin/imagineos-configure-repos.sh" "${OVERLAY_DIR}" --files-only

# Official libzypp refresh & download speed tuning (drop-in; generous 180s transfer timeout prevents mid-download aborts!)
mkdir -p "${OVERLAY_DIR}/etc/zypp/zypp.conf.d"
cat <<'ZYPP_SPEED_EOF' > "${OVERLAY_DIR}/etc/zypp/zypp.conf.d/10-imagineos-speed.conf"
# ImagineOS Zypper / libzypp speed & reliability defaults
[main]
# Higher concurrent connections for faster parallel metadata & RPM downloads (default: 5)
download.max_concurrent_connections = 10

# Reuse fresh repo metadata for 60 minutes (default: 10 min; 'zypper ref -f' still forces a refresh anytime)
repo.refresh.delay = 60

# Fail fast if a 3rd-party mirror is unreachable (default: 60s), without aborting slow/large downloads (180s transfer timeout)
download.connect_timeout = 15
download.transfer_timeout = 180

# Always pick the geographically closest openSUSE mirror via GeoIP
download.use_geoip_mirror = true
ZYPP_SPEED_EOF

# SDDM Login Screen (uses upstream KDE breeze + untouched ImagineOS wallpaper path!)
for sddm_theme in breeze breeze-openSUSE; do
mkdir -p "${OVERLAY_DIR}/usr/share/sddm/themes/${sddm_theme}"
cat <<INNER_EOF > "${OVERLAY_DIR}/usr/share/sddm/themes/${sddm_theme}/theme.conf.user"
[General]
background=/usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png
type=image
color=${BG_COLOR}
showlogo=hidden
INNER_EOF
done

mkdir -p "${OVERLAY_DIR}/etc/sddm.conf.d"
rm -f "${OVERLAY_DIR}/etc/sddm.conf.d/10-imagineos.conf" "${OVERLAY_DIR}/etc/sddm.conf.d/99-imagineos.conf"
cat <<INNER_EOF > "${OVERLAY_DIR}/etc/sddm.conf.d/zz-99-imagineos.conf"
[General]
DefaultSession=/usr/share/wayland-sessions/plasmawayland.desktop
GreeterEnvironment=QT_WAYLAND_SHELL_INTEGRATION=layer-shell

[Theme]
Current=breeze
CursorTheme=breeze_cursors

[Wayland]
CompositorCommand=kwin_wayland --no-global-shortcuts --no-lockscreen --locale1
INNER_EOF

# ImagineOS Dark Purple KDE Color Scheme (Breeze Dark with darker purple #7c3aed accent!)
cat <<'COLORS_EOF' > "${OVERLAY_DIR}/usr/share/color-schemes/ImagineOSDark.colors"
[ColorEffects:Disabled]
Color=49,50,68
ColorAmount=0
ColorEffect=0
ContrastAmount=0.65
ContrastEffect=1
IntensityAmount=0.1
IntensityEffect=2

[ColorEffects:Inactive]
ChangeSelectionColor=true
Color=88,91,112
ColorAmount=0.025
ColorEffect=2
ContrastAmount=0.1
ContrastEffect=2
Enable=false
IntensityAmount=0
IntensityEffect=0

[Colors:Button]
BackgroundAlternate=59,31,110
BackgroundNormal=41,42,60
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:Complementary]
BackgroundAlternate=59,31,110
BackgroundNormal=24,24,37
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:Header]
BackgroundAlternate=24,24,37
BackgroundNormal=30,30,46
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:Header][Inactive]
BackgroundAlternate=30,30,46
BackgroundNormal=24,24,37
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=147,153,178
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:Selection]
BackgroundAlternate=76,29,149
BackgroundNormal=109,40,217
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=255,255,255
ForegroundInactive=205,214,244
ForegroundLink=233,213,255
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=255,255,255
ForegroundPositive=166,227,161
ForegroundVisited=233,213,255

[Colors:Tooltip]
BackgroundAlternate=24,24,37
BackgroundNormal=30,30,46
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:View]
BackgroundAlternate=24,24,37
BackgroundNormal=17,17,27
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[Colors:Window]
BackgroundAlternate=36,37,54
BackgroundNormal=30,30,46
DecorationFocus=124,58,237
DecorationHover=139,92,246
ForegroundActive=168,85,247
ForegroundInactive=166,173,200
ForegroundLink=168,85,247
ForegroundNegative=243,139,168
ForegroundNeutral=250,179,135
ForegroundNormal=205,214,244
ForegroundPositive=166,227,161
ForegroundVisited=192,132,252

[General]
AccentColor=124,58,237
ColorScheme=ImagineOSDark
Name=ImagineOS Dark
shadeSortColumn=true

[KDE]
contrast=4

[WM]
activeBackground=24,24,37
activeBlend=205,214,244
activeForeground=205,214,244
inactiveBackground=17,17,27
inactiveBlend=147,153,178
inactiveForeground=147,153,178
COLORS_EOF

# Custom KDE Plasma 6 Panel Layout (Fit Content, centered, custom Start icon, pinned apps, NO Discover!)
PANEL_TPL="${OVERLAY_DIR}/usr/share/plasma/layout-templates/org.${DISTRO_ID}.desktop.defaultPanel"
cat <<INNER_EOF > "${PANEL_TPL}/metadata.json"
{
    "KPackageStructure": "Plasma/LayoutTemplate",
    "KPlugin": {
        "Authors": [{ "Name": "${DISTRO_VENDOR}" }],
        "Description": "${DISTRO_NAME} Fit-Content Panel",
        "Id": "org.${DISTRO_ID}.desktop.defaultPanel",
        "License": "GPL-2.0-or-later",
        "Name": "${DISTRO_NAME} Panel"
    },
    "X-Plasma-ContainmentCategories": ["panel"],
    "X-Plasma-Shell": "org.kde.plasma.desktop"
}
INNER_EOF

cat <<'PANEL_JS_EOF' > "${PANEL_TPL}/contents/layout.js"
var panel = new Panel;
var panelScreen = panel.screen;

panel.location = "bottom";
panel.floating = true;
panel.alignment = "center";
panel.lengthMode = "fit";
panel.height = 2 * Math.ceil(gridUnit * 2.6 / 2);

var kickoff = panel.addWidget("org.kde.plasma.kickoff");
kickoff.currentConfigGroup = ["General"];
kickoff.writeConfig("icon", "imagineos-start");
kickoff.writeConfig("favorites", [
    "org.kde.dolphin.desktop",
    "librewolf.desktop",
    "helium.desktop",
    "io.github.hkdb.Aerion.desktop",
    "euro-office-euro-office.desktop",
    "bentopdf.desktop",
    "artcraft-launcher.desktop",
    "chameleon-installer.desktop",
    "chameleon-updater.desktop",
    "imagineos-cockpit.desktop",
    "io.github.prateekmedia.appimagepool.desktop",
    "imagineos-guide.desktop",
    "net.davidotek.pupgui2.desktop",
    "io.github.IllyaYalovyy.rttx.desktop",
    "org.kde.konsole.desktop",
    "systemsettings.desktop"
]);

var icontasks = panel.addWidget("org.kde.plasma.icontasks");
icontasks.currentConfigGroup = ["General"];
icontasks.writeConfig("launchers", [
    "applications:org.kde.dolphin.desktop",
    "applications:librewolf.desktop",
    "applications:helium.desktop",
    "applications:euro-office-euro-office.desktop",
    "applications:artcraft-launcher.desktop",
    "applications:chameleon-installer.desktop",
    "applications:chameleon-updater.desktop",
    "applications:io.github.prateekmedia.appimagepool.desktop",
    "applications:systemsettings.desktop"
]);

panel.addWidget("org.kde.plasma.systemtray");
panel.addWidget("org.kde.plasma.digitalclock");
panel.addWidget("org.kde.plasma.showdesktop");
PANEL_JS_EOF

# Custom KDE Plasma 6 Global Theme (Look-and-Feel + Animated 3-Frame ImagineOS KDE Splash Screen!)
LNF_DIR="${OVERLAY_DIR}/usr/share/plasma/look-and-feel/org.${DISTRO_ID}.desktop"
cat <<INNER_EOF > "${LNF_DIR}/metadata.json"
{
    "KPackageStructure": "Plasma/LookAndFeel",
    "KPlugin": {
        "Authors": [{ "Name": "${DISTRO_VENDOR}" }],
        "Description": "${DISTRO_NAME} Dark Purple Global Theme & Animated Splash",
        "Id": "org.${DISTRO_ID}.desktop",
        "License": "GPL-2.0-or-later",
        "Name": "${DISTRO_NAME} Dark"
    }
}
INNER_EOF

cat <<INNER_EOF > "${LNF_DIR}/contents/defaults"
[kdeglobals][KDE]
widgetStyle=Breeze

[kdeglobals][General]
ColorScheme=ImagineOSDark
AccentColor=124,58,237
accentColorFromWallpaper=false

[kdeglobals][Icons]
Theme=breeze-dark

[plasmarc][Theme]
name=breeze-dark

[Wallpaper]
Image=${DISTRO_ID}

[kcminputrc][Mouse]
cursorTheme=breeze_cursors

[kwinrc][org.kde.kdecoration2]
library=org.kde.breeze
theme=Breeze

[ksplashrc][KSplash]
Engine=KSplashQML
Theme=org.${DISTRO_ID}.desktop

[kscreenlockerrc][Greeter]
Theme=org.kde.breeze.desktop
WallpaperPlugin=org.kde.image

[kscreenlockerrc][Greeter][Wallpaper][org.kde.image][General]
Image=file:///usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png
PreviewImage=file:///usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png
INNER_EOF

cat <<INNER_EOF > "${LNF_DIR}/contents/layouts/org.kde.plasma.desktop-layout.js"
loadTemplate("org.${DISTRO_ID}.desktop.defaultPanel");

var desktopsArray = desktopsForActivity(currentActivity());
for (var j = 0; j < desktopsArray.length; j++) {
    desktopsArray[j].wallpaperPlugin = "org.kde.image";
    desktopsArray[j].currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    desktopsArray[j].writeConfig("Image", "file:///usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png");
}
INNER_EOF

# Copy our 3 aligned transparent logo frames into KDE Splash screen images/
for i in 0 1 2; do
    if [[ -f "${PROJECT_DIR}/assets/logo_frame${i}.png" ]]; then
        if [[ -n "$IM_CMD" ]]; then
            "$IM_CMD" "${PROJECT_DIR}/assets/logo_frame${i}.png" -resize 260x276 "PNG32:${LNF_DIR}/contents/splash/images/logo_${i}.png"
        else
            cp "${PROJECT_DIR}/assets/logo_frame${i}.png" "${LNF_DIR}/contents/splash/images/logo_${i}.png"
        fi
    else
        cp "${GRUB_BOOT_DIR}/logo.png" "${LNF_DIR}/contents/splash/images/logo_${i}.png"
    fi
done
if [[ -f /usr/share/plasma/look-and-feel/org.kde.breeze.desktop/contents/splash/images/kde.svgz ]]; then
    cp /usr/share/plasma/look-and-feel/org.kde.breeze.desktop/contents/splash/images/kde.svgz "${LNF_DIR}/contents/splash/images/kde.svgz"
fi

cat <<SPLASH_QML_EOF > "${LNF_DIR}/contents/splash/Splash.qml"
import QtQuick
import org.kde.kirigami as Kirigami

Rectangle {
    id: root
    color: "${BG_COLOR}"

    property int stage

    onStageChanged: {
        if (stage == 1) {
            introAnimation.running = true;
        }
    }

    Item {
        id: content
        anchors.fill: parent
        opacity: 0

        Column {
            anchors.centerIn: parent
            spacing: 18

            // 3-frame animated pulsing ImagineOS lightbulb-galaxy logo (matches Plymouth boot splash!)
            Item {
                width: 260
                height: 276
                anchors.horizontalCenter: parent.horizontalCenter

                Image {
                    id: logo0
                    anchors.fill: parent
                    source: "images/logo_0.png"
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    opacity: 1.0
                }
                Image {
                    id: logo1
                    anchors.fill: parent
                    source: "images/logo_1.png"
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    opacity: 0.0
                }
                Image {
                    id: logo2
                    anchors.fill: parent
                    source: "images/logo_2.png"
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    opacity: 0.0
                }

                SequentialAnimation {
                    running: true
                    loops: Animation.Infinite
                    NumberAnimation { target: logo1; property: "opacity"; from: 0.0; to: 1.0; duration: 750; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: logo2; property: "opacity"; from: 0.0; to: 1.0; duration: 750; easing.type: Easing.InOutQuad }
                    PauseAnimation { duration: 220 }
                    NumberAnimation { target: logo2; property: "opacity"; from: 1.0; to: 0.0; duration: 750; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: logo1; property: "opacity"; from: 1.0; to: 0.0; duration: 750; easing.type: Easing.InOutQuad }
                    PauseAnimation { duration: 180 }
                }
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "${DISTRO_NAME}"
                color: "#c084fc"
                font.pixelSize: 30
                font.bold: true
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "KDE Plasma 6 Desktop"
                color: "${TEXT_COLOR}"
                font.pixelSize: 16
                opacity: 0.85
            }

            // Sleek darker-purple loading progress bar
            Rectangle {
                width: 340
                height: 6
                radius: 3
                color: "${BTN_COLOR}"
                anchors.horizontalCenter: parent.horizontalCenter
                clip: true

                Rectangle {
                    id: barFill
                    height: parent.height
                    radius: 3
                    color: "${ACCENT_COLOR}"
                    width: Math.max(40, parent.width * Math.min(1.0, (root.stage + 1) / 6.0))
                    Behavior on width {
                        NumberAnimation { duration: 350; easing.type: Easing.OutCubic }
                    }
                }
            }
        }

        Row {
            spacing: 10
            anchors {
                bottom: parent.bottom
                right: parent.right
                margins: 22
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "KDE Plasma Desktop"
                color: "${TEXT_COLOR}"
                opacity: 0.7
                font.pixelSize: 13
            }
            Image {
                source: "images/kde.svgz"
                sourceSize.width: 24
                sourceSize.height: 24
                visible: status === Image.Ready
            }
        }
    }

    OpacityAnimator {
        id: introAnimation
        target: content
        from: 0
        to: 1
        duration: 450
        running: true
        easing.type: Easing.InOutQuad
    }
}
SPLASH_QML_EOF

# System-wide (/etc/xdg) and per-user skeleton (/etc/skel) KDE Plasma 6 & XDG user-dir defaults
# Pre-creating Desktop/Documents/Downloads/Music/Pictures/Videos eliminates Plasma's "Desktop does not exist" error!
mkdir -p "${OVERLAY_DIR}/etc/skel/.config/appman" \
         "${OVERLAY_DIR}/etc/skel/Applications" \
         "${OVERLAY_DIR}/etc/skel/Desktop" \
         "${OVERLAY_DIR}/etc/skel/Documents" \
         "${OVERLAY_DIR}/etc/skel/Downloads" \
         "${OVERLAY_DIR}/etc/skel/Music" \
         "${OVERLAY_DIR}/etc/skel/Pictures" \
         "${OVERLAY_DIR}/etc/skel/Videos"
printf '%s\n' '$HOME/Applications' > "${OVERLAY_DIR}/etc/skel/.config/appman/appman-config"

cat <<'USERDIRS_EOF' > "${OVERLAY_DIR}/etc/skel/.config/user-dirs.dirs"
XDG_DESKTOP_DIR="$HOME/Desktop"
XDG_DOWNLOAD_DIR="$HOME/Downloads"
XDG_TEMPLATES_DIR="$HOME/Templates"
XDG_PUBLICSHARE_DIR="$HOME/Public"
XDG_DOCUMENTS_DIR="$HOME/Documents"
XDG_MUSIC_DIR="$HOME/Music"
XDG_PICTURES_DIR="$HOME/Pictures"
XDG_VIDEOS_DIR="$HOME/Videos"
USERDIRS_EOF
cat <<INNER_EOF > "${OVERLAY_DIR}/etc/skel/.config/mimeapps.list"
[Default Applications]
text/html=${DEFAULT_BROWSER_DESKTOP};helium.desktop;
x-scheme-handler/http=${DEFAULT_BROWSER_DESKTOP};helium.desktop;
x-scheme-handler/https=${DEFAULT_BROWSER_DESKTOP};helium.desktop;
x-scheme-handler/about=${DEFAULT_BROWSER_DESKTOP};helium.desktop;
x-scheme-handler/unknown=${DEFAULT_BROWSER_DESKTOP};helium.desktop;
x-scheme-handler/mailto=io.github.hkdb.Aerion.desktop;
INNER_EOF
mkdir -p "${OVERLAY_DIR}/etc/xdg"
cat <<INNER_EOF > "${OVERLAY_DIR}/etc/xdg/mimeapps.list"
[Default Applications]
x-scheme-handler/mailto=io.github.hkdb.Aerion.desktop;
INNER_EOF

# Build clean merged kdeglobals (dark mode + darker purple accent #7c3aed + ImagineOS Global Theme!)
python3 - "${OVERLAY_DIR}/usr/share/color-schemes/ImagineOSDark.colors" "${OVERLAY_DIR}/etc/skel/.config/kdeglobals" "${DEFAULT_BROWSER_DESKTOP}" "org.${DISTRO_ID}.desktop" <<'PYKDE'
import sys
src, dst, browser, lnf = sys.argv[1:5]
t = open(src).read()
t = t.replace("[General]\n", f"[General]\nBrowserApplication={browser}\naccentColorFromWallpaper=false\n", 1)
t = t.replace("[KDE]\n", f"[KDE]\nLookAndFeelPackage={lnf}\nwidgetStyle=Breeze\n", 1)
t += "\n[Icons]\nTheme=breeze-dark\n"
open(dst, "w").write(t)
PYKDE
cp "${OVERLAY_DIR}/etc/skel/.config/kdeglobals" "${OVERLAY_DIR}/etc/xdg/kdeglobals"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/skel/.config/ksplashrc"
[KSplash]
Engine=KSplashQML
Theme=org.${DISTRO_ID}.desktop
INNER_EOF
cp "${OVERLAY_DIR}/etc/skel/.config/ksplashrc" "${OVERLAY_DIR}/etc/xdg/ksplashrc"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/skel/.config/plasmarc"
[Theme]
name=breeze-dark
INNER_EOF
cp "${OVERLAY_DIR}/etc/skel/.config/plasmarc" "${OVERLAY_DIR}/etc/xdg/plasmarc"

cat <<INNER_EOF > "${OVERLAY_DIR}/etc/skel/.config/kscreenlockerrc"
[Greeter]
Theme=org.kde.breeze.desktop
WallpaperPlugin=org.kde.image

[Greeter][Wallpaper][org.kde.image][General]
Image=file:///usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png
PreviewImage=file:///usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png
INNER_EOF
cp "${OVERLAY_DIR}/etc/skel/.config/kscreenlockerrc" "${OVERLAY_DIR}/etc/xdg/kscreenlockerrc"

# ==============================================================================
# E. Calamares Live Installer Branding & Configuration (for KIWI Live ISO)
# ==============================================================================
echo "[*] Generating Calamares Live Installer config & ${DISTRO_NAME} branding..."
CAL_DIR="${OVERLAY_DIR}/etc/calamares"
CAL_BRAND="${CAL_DIR}/branding/${DISTRO_ID}"
CAL_MOD="${CAL_DIR}/modules"
mkdir -p "$CAL_BRAND" "$CAL_MOD" "${OVERLAY_DIR}/usr/bin"

cp "${GRUB_BOOT_DIR}/logo.png" "${CAL_BRAND}/logo.png"
if [[ -n "$IM_CMD" && -f "${SRC_LOGO_ICON:-}" ]]; then
    "$IM_CMD" "$SRC_LOGO_ICON" -resize 280x280 -background none "PNG32:${CAL_BRAND}/welcome.png"
else
    cp "${GRUB_BOOT_DIR}/logo.png" "${CAL_BRAND}/welcome.png"
fi

cat <<INNER_EOF > "${CAL_BRAND}/branding.desc"
---
componentName: ${DISTRO_ID}
welcomeStyleCalamares: false
welcomeExpandingLogo: false
windowExpanding: normal
windowSize: 960px,640px
windowPlacement: center
sidebar: widget
navigation: widget

strings:
    productName:         "${DISTRO_NAME}"
    shortProductName:    "${DISTRO_NAME}"
    version:             "${DISTRO_VERSION}"
    shortVersion:        "${DISTRO_VERSION}"
    versionedName:       "${DISTRO_NAME} ${DISTRO_VERSION}"
    shortVersionedName:  "${DISTRO_NAME} ${DISTRO_VERSION}"
    bootloaderEntryName: "${DISTRO_NAME}"
    productUrl:          "${DISTRO_URL}"
    supportUrl:          "${DISTRO_URL}"
    knownIssuesUrl:      "${DISTRO_URL}"
    releaseNotesUrl:     "${DISTRO_URL}"

images:
    productLogo:         "logo.png"
    productIcon:         "logo.png"
    productWelcome:      "welcome.png"

stylesheet:              "stylesheet.qss"
slideshow:               "show.qml"
slideshowAPI:            2

style:
    SidebarBackground:        "${PANEL_COLOR}"
    SidebarText:              "${TEXT_COLOR}"
    SidebarTextCurrent:       "#ffffff"
    SidebarBackgroundCurrent: "${ACCENT_COLOR}"
INNER_EOF

cat <<INNER_EOF > "${CAL_BRAND}/show.qml"
import QtQuick 2.0
import calamares.slideshow 1.0

Presentation {
    id: presentation

    // Full-viewport dark background directly inside Presentation (overrides Slide.qml 90%x70% inset so zero white border appears!)
    Rectangle {
        anchors.fill: parent
        color: "${BG_COLOR}"
        z: -1
    }

    Slide {
        anchors.fill: parent
        Rectangle {
            anchors.fill: parent
            color: "${BG_COLOR}"
            Column {
                anchors.centerIn: parent
                spacing: 16
                Image {
                    source: "logo.png"
                    width: 160
                    height: 160
                    anchors.horizontalCenter: parent.horizontalCenter
                    fillMode: Image.PreserveAspectFit
                }
                Text {
                    text: "Welcome to ${DISTRO_NAME} ${DISTRO_VERSION}"
                    color: "#c084fc"
                    font.pixelSize: 26
                    font.bold: true
                    anchors.horizontalCenter: parent.horizontalCenter
                }
                Text {
                    text: "${DISTRO_TAGLINE} — KDE Plasma 6, LibreWolf, Helium, Euro-Office & Gaming Stack"
                    color: "${TEXT_COLOR}"
                    font.pixelSize: 15
                    anchors.horizontalCenter: parent.horizontalCenter
                }
            }
        }
    }
}
INNER_EOF

cat <<'CAL_QSS_EOF' > "${CAL_BRAND}/stylesheet.qss"
QMainWindow, QDialog, QWidget, QStackedWidget, QFrame, QScrollArea, QAbstractScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #1e1e2e;
    color: #e6e1f5;
    selection-background-color: #7c3aed;
    selection-color: #ffffff;
}
QLabel, QRadioButton, QCheckBox, QGroupBox {
    background-color: transparent;
    color: #e6e1f5;
}
QHeaderView::section {
    background-color: #161128;
    color: #d8b4fe;
    border: 1px solid #342a57;
    padding: 4px 8px;
}
QTableView, QTreeView, QListView {
    background-color: #161128;
    alternate-background-color: #1c1633;
    color: #f3ecff;
    border: 1px solid #342a57;
}
QPushButton {
    background-color: #2a2146;
    color: #f3ecff;
    border: 1px solid #43376e;
    border-radius: 6px;
    padding: 6px 14px;
}
QPushButton:hover {
    background-color: #3b2672;
    border-color: #a855f7;
}
QPushButton:default, QPushButton:focus {
    background-color: #7c3aed;
    color: #ffffff;
    border-color: #c084fc;
}
QProgressBar {
    background-color: #161128;
    border: 1px solid #342a57;
    border-radius: 6px;
    text-align: center;
    color: #ffffff;
}
QProgressBar::chunk {
    background-color: #7c3aed;
    border-radius: 5px;
}
QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit, QListView, QTreeView {
    background-color: #161128;
    color: #f3ecff;
    border: 1px solid #342a57;
    border-radius: 5px;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #a855f7;
}
CAL_QSS_EOF

cat <<INNER_EOF > "${CAL_DIR}/settings.conf"
---
modules-search: [ local ]

instances:
  - id: cleanup_live
    module: shellprocess
    config: shellprocess_cleanup_live.conf
  - id: post_install
    module: shellprocess
    config: shellprocess_post_install.conf

sequence:
  - show:
      - welcome
      - locale
      - keyboard
      - partition
      - users
      - summary
  - exec:
      - partition
      - mount
      - unpackfs
      - machineid
      - fstab
      - locale
      - keyboard
      - localecfg
      - users
      - displaymanager
      - networkcfg
      - hwclock
      - shellprocess@cleanup_live
      - dracut
      - grubcfg
      - bootloader
      - shellprocess@post_install
      - umount
  - show:
      - finished

branding: ${DISTRO_ID}
prompt-install: true
dont-chroot: false
oem-setup: false
disable-cancel: false
disable-cancel-during-exec: false
hide-back-and-next-during-exec: true
hide-back-and-next-during-finish: true
quit-at-end: false
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/welcome.conf"
---
showSupportUrl: false
showKnownIssuesUrl: false
showReleaseNotesUrl: false
requirements:
    requiredStorage: 20
    requiredRam: 2.0
    internetCheckUrl: ${DISTRO_URL}
    check:
      - storage
      - ram
      - power
      - root
    required:
      - storage
      - ram
      - root
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/partition.conf"
---
efiSystemPartition: "/boot/efi"
efiSystemPartitionSize: 512M
userSwapChoices:
    - none
    - small
    - suspend
    - file
defaultFileSystemType: "btrfs"
availableFileSystemTypes: [ "btrfs", "ext4", "xfs" ]
initialPartitioningChoice: erase
initialSwapChoice: small
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/mount.conf"
---
extraMounts:
    - device: proc
      fs: proc
      mountPoint: /proc
    - device: sys
      fs: sysfs
      mountPoint: /sys
    - device: /dev
      mountPoint: /dev
      options: [ bind ]
    - device: tmpfs
      fs: tmpfs
      mountPoint: /run
    - device: /run/udev
      mountPoint: /run/udev
      options: [ bind ]
    - device: efivarfs
      fs: efivarfs
      mountPoint: /sys/firmware/efi/efivars
      efi: true
btrfsSubvolumes:
    - mountPoint: /
      subvolume: /@
    - mountPoint: /home
      subvolume: /@home
    - mountPoint: /var
      subvolume: /@var
    - mountPoint: /opt
      subvolume: /@opt
    - mountPoint: /usr/local
      subvolume: /@usr_local
    - mountPoint: /root
      subvolume: /@root
    - mountPoint: /srv
      subvolume: /@srv
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/unpackfs.conf"
---
unpack:
    - source: "/run/overlay/rootfsbase"
      sourcefs: "ext4"
      destination: ""
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/users.conf"
---
defaultGroups:
    - users
    - wheel
    - video
    - audio
    - gamemode
autologinGroup: autologin
doAutologin: false
sudoersGroup: wheel
setRootPassword: true
doReusePassword: true
hostname:
    location: EtcFile
    writeHostsFile: true
    template: "imagineos"
    forbidden_names:
        - localhost
passwordRequirements:
    nonempty: true
    minLength: 8
allowWeakPasswords: true
allowWeakPasswordsDefault: false
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/displaymanager.conf"
---
displaymanagers:
  - sddm
basicSetup: false
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/bootloader.conf"
---
efiBootLoader: "grub"
kernel: "/boot/vmlinuz"
img: "/boot/initrd"
grubInstall: "grub2-install"
grubMkconfig: "grub2-mkconfig"
grubCfg: "/boot/grub2/grub.cfg"
grubProbe: "grub2-probe"
efiBootMgr: "efibootmgr"
installEFIFallback: true
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/grubcfg.conf"
---
overwrite: false
keepDistributor: true
defaults:
    GRUB_TIMEOUT: 3
    GRUB_DEFAULT: "saved"
    GRUB_DISABLE_SUBMENU: false
    GRUB_TERMINAL: "gfxterm"
    GRUB_CMDLINE_LINUX_DEFAULT: "splash=silent quiet nowatchdog nmi_watchdog=0 preempt=full security=${KERNEL_SECURITY} mitigations=auto ${KERNEL_VT_ARGS}"
    GRUB_DISTRIBUTOR: "${DISTRO_NAME} ${DISTRO_VERSION}"
    GRUB_THEME: "/boot/grub2/themes/${DISTRO_ID}/theme.txt"
    SUSE_BTRFS_SNAPSHOT_BOOTING: "false"
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/dracut.conf"
---
options:
    - "--regenerate-all"
    - "--force"
INNER_EOF

cat <<INNER_EOF > "${CAL_MOD}/shellprocess_cleanup_live.conf"
---
dontChroot: false
timeout: 120
script:
    - "rm -f /etc/dracut.conf.d/*live* /etc/dracut.conf.d/*kiwi*"
    - "sed -i 's/^SUSE_BTRFS_SNAPSHOT_BOOTING=.*/SUSE_BTRFS_SNAPSHOT_BOOTING=false/' /etc/default/grub 2>/dev/null || true"
    - "rm -f /etc/sddm.conf.d/autologin.conf /etc/sudoers.d/live-user /etc/sudoers.d/99-imagineos-live"
    - "userdel -r ${LIVE_USER} 2>/dev/null || true"
    - "rm -f /usr/bin/imagineos-installer /usr/sbin/imagineos-calamares-launch /usr/share/applications/imagineos-installer.desktop /usr/share/polkit-1/actions/org.imagineos.calamares.policy /usr/share/polkit-1/rules.d/48-imagineos-calamares-live.rules"
    - "rm -rf /etc/calamares"
    - "rpm -e --nodeps dracut-kiwi-live calamares calamares-branding-upstream calamares-lang 2>/dev/null || true"
INNER_EOF

cat <<'SB_HELPER_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-setup-secureboot.sh"
#!/usr/bin/env bash
set -uo pipefail

# Only run on UEFI systems with openSUSE shim-install available
[[ -d /sys/firmware/efi ]] || exit 0
SHIM_BIN="/usr/sbin/shim-install"
[[ -x "$SHIM_BIN" ]] || SHIM_BIN="$(command -v shim-install 2>/dev/null || true)"
[[ -n "$SHIM_BIN" && -x "$SHIM_BIN" ]] || exit 0

# Persist Secure Boot bootloader settings so future grub2/shim updates preserve signed shim
mkdir -p /etc/sysconfig
if [[ -f /etc/sysconfig/bootloader ]]; then
    grep -q '^LOADER_TYPE=' /etc/sysconfig/bootloader && sed -i 's|^LOADER_TYPE=.*|LOADER_TYPE="grub2-efi"|' /etc/sysconfig/bootloader || echo 'LOADER_TYPE="grub2-efi"' >> /etc/sysconfig/bootloader
    grep -q '^SECURE_BOOT=' /etc/sysconfig/bootloader && sed -i 's|^SECURE_BOOT=.*|SECURE_BOOT="yes"|' /etc/sysconfig/bootloader || echo 'SECURE_BOOT="yes"' >> /etc/sysconfig/bootloader
    grep -q '^UPDATE_NVRAM=' /etc/sysconfig/bootloader && sed -i 's|^UPDATE_NVRAM=.*|UPDATE_NVRAM="yes"|' /etc/sysconfig/bootloader || echo 'UPDATE_NVRAM="yes"' >> /etc/sysconfig/bootloader
else
    cat <<'BL_EOF' > /etc/sysconfig/bootloader
LOADER_TYPE="grub2-efi"
SECURE_BOOT="yes"
UPDATE_NVRAM="yes"
BL_EOF
fi

EFI_DIR="/boot/efi"
[[ -d /efi/EFI ]] && EFI_DIR="/efi"

# Install Microsoft-signed shim.efi + openSUSE-signed grub.efi + MokManager.efi
MOK_ONLY=0
FORCE_MOK=0
for _arg in "$@"; do
    case "$_arg" in
        --mok-only) MOK_ONLY=1; FORCE_MOK=1 ;;
        --force-mok) FORCE_MOK=1 ;;
    esac
done

if [[ "$MOK_ONLY" -eq 0 ]]; then
    # 1) Primary NVRAM boot entry (/EFI/imagineos/shim.efi)
    "$SHIM_BIN" --config-file=/boot/grub2/grub.cfg --bootloader-id=imagineos --efi-directory="$EFI_DIR" || true
    # 2) Fallback removable path (/EFI/BOOT/bootx64.efi) for strict/buggy UEFI firmware
    "$SHIM_BIN" --config-file=/boot/grub2/grub.cfg --removable --no-nvram --efi-directory="$EFI_DIR" || true
fi

# 3) Queue any un-enrolled UEFI Secure Boot MOK certificates (kernel/KMP/shim certs)
#    Uses documented one-time MokManager confirmation password: imagineos
if command -v mokutil >/dev/null 2>&1; then
    SB_ENABLED=0
    if mokutil --sb-state 2>/dev/null | grep -qi "SecureBoot enabled"; then
        SB_ENABLED=1
    fi
    if [[ "$SB_ENABLED" -eq 1 || "$FORCE_MOK" -eq 1 ]]; then
        QUEUED=0
        for _cert in /etc/uefi/certs/*.crt /usr/share/efi/x86_64/shim-opensuse.der /usr/share/efi/x86_64/grub.der; do
            [[ -s "$_cert" ]] || continue
            if mokutil --test-key "$_cert" 2>&1 | grep -qi "is not enrolled"; then
                if printf "imagineos\nimagineos\n" | mokutil --import "$_cert" >/dev/null 2>&1; then
                    echo "[+] Queued Secure Boot MOK certificate: ${_cert}"
                    QUEUED=$((QUEUED + 1))
                fi
            fi
        done
        if [[ "$QUEUED" -gt 0 ]]; then
            echo "[*] ${QUEUED} MOK key(s) queued. On next reboot select: Enroll MOK -> Continue -> Yes -> password: imagineos -> Reboot."
        else
            echo "[*] All available UEFI Secure Boot MOK certificates are already enrolled."
        fi
    fi
fi
SB_HELPER_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-setup-secureboot.sh"

cat <<'NV_HELPER_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-install-nvidia.sh"
#!/usr/bin/env bash
set -uo pipefail

# ImagineOS NVIDIA GPU Auto-Detection & Kernel-Matched Driver Installer
# Works in: (1) Calamares/AutoYaST installer chroot, (2) Mutable OS, (3) Immutable OS (transactional-update)

IN_INSTALLER=0
FORCE=0
for _arg in "$@"; do
    case "$_arg" in
        --in-installer) IN_INSTALLER=1 ;;
        --force) FORCE=1 ;;
    esac
done

LOG_FILE="/var/log/imagineos-install-nvidia.log"
mkdir -p /var/log
touch "$LOG_FILE" 2>/dev/null && chmod 644 "$LOG_FILE" 2>/dev/null || true

log() {
    echo "$*" | tee -a "$LOG_FILE"
}

# 1. Detect NVIDIA GPU via PCI vendor ID 10de
if [[ "$FORCE" -eq 0 ]]; then
    if ! command -v lspci >/dev/null 2>&1; then
        log "[*] lspci not available — skipping NVIDIA auto-detection."
        exit 0
    fi
    GPU_LINES="$(lspci -nn 2>/dev/null | grep -iE 'VGA|3D|Display' || true)"
    if ! grep -qi '\[10de:' <<< "$GPU_LINES"; then
        log "[*] No NVIDIA GPU detected — open-source Mesa drivers will be used."
        exit 0
    fi
    log "[*] NVIDIA GPU detected: $(grep -i '\[10de:' <<< "$GPU_LINES" | head -n 1)"
fi

# 2. Verify online connectivity so offline installs never hang or fail
if ! curl -fsSI --max-time 6 https://download.nvidia.com/opensuse/tumbleweed/repodata/repomd.xml >/dev/null 2>&1; then
    log "[!] Internet unreachable (offline install) — skipping NVIDIA driver download. You can install later via System Updater / Myrlyn."
    exit 0
fi

# 3. Refresh only the 3 needed repos cleanly (fast & conflict-free)
NVIDIA_REPOS=(--repo nvidia --repo slowroll-update --repo slowroll-oss)
zypper --non-interactive --gpg-auto-import-keys refresh nvidia slowroll-update slowroll-oss >> "$LOG_FILE" 2>&1 || true

# 4. Match the exact installed kernel-default version to avoid KMP/kernel version mismatches
KVER="$(rpm -q --qf '%{VERSION}\n' kernel-default 2>/dev/null | sort -V | tail -n 1 || true)"
log "[*] Installed kernel-default version: ${KVER:-unknown}"

# Prefer openSUSE-signed open kernel module (supports Turing/RTX 20xx/30xx/40xx/50xx + Secure Boot!)
# Fall back to proprietary nvidia-driver-G06-kmp-default if signed open KMP isn't available for this kernel
KMP_PKG="nvidia-open-driver-G06-signed-kmp-default"
if [[ -n "$KVER" ]]; then
    if ! zypper --non-interactive --no-refresh se -s "$KMP_PKG" 2>/dev/null | grep -q "_k${KVER}"; then
        if zypper --non-interactive --no-refresh se -s nvidia-driver-G06-kmp-default 2>/dev/null | grep -q "_k${KVER}"; then
            KMP_PKG="nvidia-driver-G06-kmp-default"
        fi
    fi
fi

NV_PKGS=(
    "$KMP_PKG"
    nvidia-common-G06
    nvidia-compute-G06
    nvidia-compute-G06-32bit
    nvidia-compute-utils-G06
    nvidia-gl-G06
    nvidia-gl-G06-32bit
    nvidia-video-G06
    nvidia-video-G06-32bit
)

IS_IMMUTABLE=0
if [[ "$IN_INSTALLER" -eq 0 ]] && command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
    IS_IMMUTABLE=1
fi

log "[*] Installing NVIDIA driver stack (${NV_PKGS[*]})..."
if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    transactional-update --non-interactive --continue pkg in --auto-agree-with-licenses "${NV_PKGS[@]}" >> "$LOG_FILE" 2>&1
    RC=$?
else
    zypper --non-interactive --gpg-auto-import-keys --no-refresh in --auto-agree-with-licenses "${NVIDIA_REPOS[@]}" "${NV_PKGS[@]}" >> "$LOG_FILE" 2>&1
    RC=$?
fi

if [[ "$RC" -eq 0 || "$RC" -eq 102 || "$RC" -eq 103 ]]; then
    log "[+] NVIDIA driver installation completed (rc=${RC})."
    # Queue Secure Boot MOK certs if UEFI Secure Boot is active
    if [[ -x /usr/sbin/imagineos-setup-secureboot.sh ]]; then
        /usr/sbin/imagineos-setup-secureboot.sh --mok-only >> "$LOG_FILE" 2>&1 || true
    fi
    exit 0
fi

log "[!] NVIDIA driver installation returned exit code ${RC} — see ${LOG_FILE}."
exit 0
NV_HELPER_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-install-nvidia.sh"

cat <<'BCM_HELPER_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-install-broadcom-wifi.sh"
#!/usr/bin/env bash
set -uo pipefail

# ImagineOS Broadcom Wi-Fi (wl) Auto-Detection & Kernel-Matched Driver Installer
# Supports MacBook Air/Pro (BCM4360 14e4:43a0) & older Broadcom wireless laptops.
# Works in: (1) Calamares/AutoYaST installer chroot, (2) Mutable OS, (3) Immutable OS (transactional-update)

IN_INSTALLER=0
FORCE=0
for _arg in "$@"; do
    case "$_arg" in
        --in-installer) IN_INSTALLER=1 ;;
        --force) FORCE=1 ;;
    esac
done

LOG_FILE="/var/log/imagineos-install-broadcom-wifi.log"
mkdir -p /var/log
touch "$LOG_FILE" 2>/dev/null && chmod 644 "$LOG_FILE" 2>/dev/null || true

log() {
    echo "$*" | tee -a "$LOG_FILE"
}

# 1. Detect Broadcom wl-required PCI IDs via lspci (e.g. MacBookAir6,1 BCM4360 14e4:43a0)
BCM_WL_REGEX='\[14e4:(4311|4312|4313|4315|4328|4329|432b|432c|432d|4353|4357|4358|4359|4365|43a0|43a3|43b1|43b2|4727)\]'
if [[ "$FORCE" -eq 0 ]]; then
    if ! command -v lspci >/dev/null 2>&1; then
        log "[*] lspci not available — skipping Broadcom Wi-Fi auto-detection."
        exit 0
    fi
    BCM_LINE="$(lspci -nn 2>/dev/null | grep -iE "$BCM_WL_REGEX" | head -n 1 || true)"
    if [[ -z "$BCM_LINE" ]]; then
        log "[*] No proprietary Broadcom (wl) Wi-Fi adapter detected — skipping."
        exit 0
    fi
    log "[*] Broadcom Wi-Fi adapter detected: ${BCM_LINE}"
fi

# 2. Chroot DNS auto-heal during --in-installer (prevents false offline skip when /etc/resolv.conf points to 127.0.0.53)
ORIG_RESOLV_LINK=""
ORIG_RESOLV_BACKUP=""
restore_chroot_dns() {
    if [[ -n "$ORIG_RESOLV_LINK" ]]; then
        ln -sfn "$ORIG_RESOLV_LINK" /etc/resolv.conf 2>/dev/null || true
    elif [[ -n "$ORIG_RESOLV_BACKUP" && -f "$ORIG_RESOLV_BACKUP" ]]; then
        mv -f "$ORIG_RESOLV_BACKUP" /etc/resolv.conf 2>/dev/null || true
    fi
    rm -f "$ORIG_RESOLV_BACKUP" 2>/dev/null || true
}

if [[ "$IN_INSTALLER" -eq 1 ]]; then
    if [[ ! -s /etc/resolv.conf ]] || grep -q "127\.0\.0\.53" /etc/resolv.conf 2>/dev/null; then
        if [[ -L /etc/resolv.conf ]]; then
            ORIG_RESOLV_LINK="$(readlink /etc/resolv.conf 2>/dev/null || true)"
        elif [[ -f /etc/resolv.conf ]]; then
            ORIG_RESOLV_BACKUP="/tmp/imagineos-bcm-resolv.bak"
            cp -f /etc/resolv.conf "$ORIG_RESOLV_BACKUP" 2>/dev/null || true
        fi
        trap restore_chroot_dns EXIT
        rm -f /etc/resolv.conf
        if [[ -s /var/tmp/imagineos-stage/instsys-resolv.conf ]]; then
            cp -f /var/tmp/imagineos-stage/instsys-resolv.conf /etc/resolv.conf 2>/dev/null || true
        else
            printf 'nameserver 1.1.1.1\nnameserver 9.9.9.9\n' > /etc/resolv.conf
        fi
        log "[*] Temporarily configured chroot DNS for Broadcom Wi-Fi driver download."
    fi
fi

# 3. Verify online connectivity so offline installs never hang or fail
ONLINE_OK=0
for test_url in \
    "https://download.opensuse.org/repositories/hardware/openSUSE_Slowroll/repodata/repomd.xml" \
    "https://download.opensuse.org/repositories/home:/Sauerland:/hardware/openSUSE_Slowroll/repodata/repomd.xml" \
    "http://download.opensuse.org/slowroll/repo/non-oss/repodata/repomd.xml"; do
    if curl -fsSI --max-time 6 "$test_url" >/dev/null 2>&1; then
        ONLINE_OK=1
        break
    fi
done

if [[ "$ONLINE_OK" -eq 0 ]]; then
    log "[!] Internet unreachable (offline install) — skipping Broadcom Wi-Fi download. Connect USB Ethernet/tethering later and run: sudo /usr/sbin/imagineos-install-broadcom-wifi.sh"
    exit 0
fi

# 4. Refresh only the needed repos cleanly (fast & conflict-free)
BCM_REFRESH=(hardware sauerland-hardware slowroll-non-oss slowroll-update slowroll-oss)
zypper --non-interactive --gpg-auto-import-keys refresh "${BCM_REFRESH[@]}" >> "$LOG_FILE" 2>&1 || true

# 5. Match the exact installed kernel-default version to pick the right broadcom-wl-kmp-default repo
KVER="$(rpm -q --qf '%{VERSION}\n' kernel-default 2>/dev/null | sort -V | tail -n 1 || true)"
log "[*] Installed kernel-default version: ${KVER:-unknown}"

CHOSEN_REPO=""
for r in hardware sauerland-hardware slowroll-non-oss; do
    if [[ -n "$KVER" ]]; then
        if zypper --non-interactive --no-refresh se -s --repo "$r" broadcom-wl-kmp-default 2>/dev/null | grep -q "_k${KVER}"; then
            CHOSEN_REPO="$r"
            break
        fi
    else
        if zypper --non-interactive --no-refresh se -s --repo "$r" broadcom-wl-kmp-default 2>/dev/null | grep -q "broadcom-wl-kmp-default"; then
            CHOSEN_REPO="$r"
            break
        fi
    fi
done

if [[ -z "$CHOSEN_REPO" ]]; then
    log "[!] No kernel-matched broadcom-wl-kmp-default found for kernel ${KVER:-unknown} — trying general repo resolution."
    BCM_FROM_ARGS=()
else
    log "[*] Using repo '${CHOSEN_REPO}' for kernel-matched broadcom-wl-kmp-default (_k${KVER})."
    BCM_FROM_ARGS=(--from "$CHOSEN_REPO" --allow-vendor-change)
fi

BCM_PKGS=(broadcom-wl broadcom-wl-kmp-default)

IS_IMMUTABLE=0
if [[ "$IN_INSTALLER" -eq 0 ]] && command -v transactional-update >/dev/null 2>&1 && { [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro; }; then
    IS_IMMUTABLE=1
fi

log "[*] Installing Broadcom Wi-Fi driver (${BCM_PKGS[*]})..."
if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    transactional-update --non-interactive --continue run zypper --non-interactive --gpg-auto-import-keys --no-refresh in --auto-agree-with-licenses "${BCM_FROM_ARGS[@]}" "${BCM_PKGS[@]}" >> "$LOG_FILE" 2>&1
    RC=$?
else
    zypper --non-interactive --gpg-auto-import-keys --no-refresh in --auto-agree-with-licenses "${BCM_FROM_ARGS[@]}" "${BCM_PKGS[@]}" >> "$LOG_FILE" 2>&1
    RC=$?
fi

if [[ "$RC" -eq 0 || "$RC" -eq 102 || "$RC" -eq 103 ]]; then
    # Blacklist conflicting open-source Broadcom drivers so proprietary wl binds cleanly
    mkdir -p /etc/modprobe.d
    cat <<'BCM_BL_EOF' > /etc/modprobe.d/50-imagineos-broadcom-wl.conf
# Blacklist conflicting open-source Broadcom modules when proprietary wl driver is installed
blacklist b43
blacklist b43legacy
blacklist bcma
blacklist ssb
blacklist brcmsmac
BCM_BL_EOF
    log "[+] Broadcom Wi-Fi driver (wl) installation completed (rc=${RC})."
    if [[ "$IN_INSTALLER" -eq 0 && "$IS_IMMUTABLE" -eq 0 ]]; then
        log "[*] Activating Broadcom wl kernel module immediately..."
        modprobe -r b43 b43legacy bcma ssb brcmsmac 2>/dev/null || true
        if modprobe wl >> "$LOG_FILE" 2>&1; then
            log "[+] Broadcom Wi-Fi (wl) module loaded — Wi-Fi is now active!"
        else
            log "[*] Reboot to finish loading the new Broadcom wl driver."
        fi
    fi
    if [[ -x /usr/sbin/imagineos-setup-secureboot.sh ]]; then
        /usr/sbin/imagineos-setup-secureboot.sh --mok-only >> "$LOG_FILE" 2>&1 || true
    fi
    exit 0
fi

log "[!] Broadcom Wi-Fi driver installation returned exit code ${RC} — see ${LOG_FILE}."
exit 0
BCM_HELPER_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-install-broadcom-wifi.sh"

cat <<'BCM_POL_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/actions/org.imagineos.broadcom.policy"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>ImagineOS Project</vendor>
  <vendor_url>https://imagineos.net</vendor_url>
  <action id="org.imagineos.broadcom.install">
    <description>Install Broadcom Wi-Fi (wl) Driver</description>
    <message>Authentication is required to install the proprietary Broadcom Wi-Fi (wl) driver</message>
    <icon_name>network-wireless</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-install-broadcom-wifi.sh</annotate>
    <annotate key="org.freedesktop.policykit.exec.allow_gui">true</annotate>
  </action>
</policyconfig>
BCM_POL_EOF

cat <<'BCM_GUI_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-broadcom-firstboot"
#!/usr/bin/env python3
"""First-boot Broadcom Wi-Fi (wl) installer prompt — silent no-op unless a Broadcom wl adapter lacks the driver."""
import os
import subprocess
import sys
from pathlib import Path

WL_IDS = (
    "[14e4:4311]", "[14e4:4312]", "[14e4:4313]", "[14e4:4315]",
    "[14e4:4328]", "[14e4:4329]", "[14e4:432b]", "[14e4:432c]", "[14e4:432d]",
    "[14e4:4353]", "[14e4:4357]", "[14e4:4358]", "[14e4:4359]", "[14e4:4365]",
    "[14e4:43a0]", "[14e4:43a3]", "[14e4:43b1]", "[14e4:43b2]", "[14e4:4727]",
)
DISMISS_FLAG = Path.home() / ".config" / "imagineos-broadcom-dismissed"


def detect_broadcom_wifi() -> str:
    try:
        r = subprocess.run(["lspci", "-nn"], capture_output=True, text=True, timeout=5)
        for line in r.stdout.splitlines():
            low = line.lower()
            if any(pid in low for pid in WL_IDS):
                parts = line.split(": ", 1)
                return parts[1].strip() if len(parts) > 1 else line.strip()
    except Exception:
        pass
    return ""


def already_installed() -> bool:
    try:
        return subprocess.run(["rpm", "-q", "broadcom-wl"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except Exception:
        return False


def main() -> int:
    force_ui = "--show" in sys.argv
    if not force_ui:
        # Never pop up on Live CD or if already installed or dismissed
        if os.path.isdir("/run/overlay/rootfsbase") or os.path.isdir("/run/rootfsbase"):
            return 0
        if DISMISS_FLAG.exists() or already_installed():
            return 0

    card = detect_broadcom_wifi()
    if not card and not force_ui:
        return 0

    from PyQt6.QtCore import QThread, pyqtSignal
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QVBoxLayout,
    )

    class InstallWorker(QThread):
        line = pyqtSignal(str)
        done = pyqtSignal(int)

        def run(self):
            proc = subprocess.Popen(
                ["pkexec", "/usr/sbin/imagineos-install-broadcom-wifi.sh"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for ln in proc.stdout:
                self.line.emit(ln.rstrip())
            self.done.emit(proc.wait())

    class BroadcomDialog(QDialog):
        def __init__(self, adapter_name: str):
            super().__init__()
            self.setWindowTitle("ImagineOS — Broadcom Wi-Fi Driver Detected")
            self.setFixedWidth(540)
            for ic in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
                if os.path.exists(ic):
                    self.setWindowIcon(QIcon(ic))
                    break
            self.setStyleSheet("""
                QDialog, QWidget { background-color: #1a162b; color: #ede9fe; font-family: "Noto Sans", sans-serif; font-size: 10pt; }
                QPlainTextEdit { background-color: #120e20; color: #d8ccff; border: 1px solid #3c2f66; border-radius: 6px; font-family: monospace; font-size: 9pt; }
                QPushButton { background-color: #2a2146; color: #f3ecff; border: 1px solid #493b7a; border-radius: 6px; padding: 8px 16px; font-weight: 600; }
                QPushButton:hover { background-color: #3b2672; border-color: #a855f7; }
                QPushButton#primaryBtn { background-color: #7c3aed; border-color: #a855f7; color: #ffffff; }
                QPushButton#primaryBtn:hover { background-color: #8b5cf6; }
            """)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(20, 18, 20, 18)
            lay.setSpacing(12)

            title = QLabel("Broadcom Wi-Fi Adapter Detected")
            title.setStyleSheet("font-size: 13.5pt; font-weight: bold; color: #f5f3ff;")
            lay.addWidget(title)

            desc = QLabel(
                f"Detected: <b>{adapter_name or 'Broadcom Wireless Adapter'}</b><br><br>"
                "This wireless card (common on older MacBook Air/Pro & laptops) requires the proprietary "
                "<b>broadcom-wl</b> kernel driver, which cannot be bundled inside patent-clean ISO images.<br><br>"
                "Connect temporarily via <b>USB Ethernet</b> or <b>phone USB tethering</b>, then click "
                "<b>Install Broadcom Wi-Fi Driver</b> below."
            )
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #d0c4f0;")
            lay.addWidget(desc)

            self.log = QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setMaximumHeight(160)
            self.log.hide()
            lay.addWidget(self.log)

            btns = QHBoxLayout()
            self.later_btn = QPushButton("Remind Me Later")
            self.later_btn.clicked.connect(self.reject)
            btns.addWidget(self.later_btn)

            self.dismiss_btn = QPushButton("Don't Ask Again")
            self.dismiss_btn.clicked.connect(self.on_dismiss)
            btns.addWidget(self.dismiss_btn)

            btns.addStretch(1)
            self.install_btn = QPushButton("Install Broadcom Wi-Fi Driver")
            self.install_btn.setObjectName("primaryBtn")
            self.install_btn.clicked.connect(self.on_install)
            btns.addWidget(self.install_btn)
            lay.addLayout(btns)
            self.worker = None

        def on_dismiss(self):
            try:
                DISMISS_FLAG.parent.mkdir(parents=True, exist_ok=True)
                DISMISS_FLAG.write_text("dismissed\n", encoding="utf-8")
            except Exception:
                pass
            self.reject()

        def on_install(self):
            self.install_btn.setEnabled(False)
            self.later_btn.setEnabled(False)
            self.dismiss_btn.setEnabled(False)
            self.log.show()
            self.log.appendPlainText("[*] Starting kernel-matched Broadcom Wi-Fi (wl) installation...")
            self.worker = InstallWorker()
            self.worker.line.connect(self.log.appendPlainText)
            self.worker.done.connect(self.on_done)
            self.worker.start()

        def on_done(self, rc: int):
            self.later_btn.setText("Close")
            self.later_btn.setEnabled(True)
            if already_installed():
                is_imm = os.path.exists("/etc/imagineos-immutable")
                if is_imm:
                    self.log.appendPlainText("\n[+] Installed into new Immutable snapshot — reboot to enable Wi-Fi!")
                else:
                    self.log.appendPlainText("\n[+] Broadcom Wi-Fi driver installed! Check your Wi-Fi tray icon (or reboot if needed).")
            else:
                self.install_btn.setEnabled(True)
                self.log.appendPlainText(f"\n[!] Could not install yet (rc={rc}). Make sure USB Ethernet/tethering is connected and retry.")

    app = QApplication(sys.argv)
    dlg = BroadcomDialog(card)
    dlg.exec()
    return 0


if __name__ == "__main__":
    sys.exit(main())
BCM_GUI_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-broadcom-firstboot"

cat <<'BCM_AUTO_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/imagineos-broadcom-firstboot.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Broadcom Wi-Fi Setup
Comment=Offers to install proprietary Broadcom wl Wi-Fi driver if a Broadcom wireless adapter is detected
Exec=/usr/bin/imagineos-broadcom-firstboot
Icon=network-wireless
Terminal=false
OnlyShowIn=KDE;
X-KDE-autostart-after=panel
BCM_AUTO_EOF

cat <<'SEAL_IMM_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-seal-immutable.sh"
#!/usr/bin/env bash
set -uo pipefail

# ImagineOS Immutable Root Sealer (openSUSE MicroOS / Kalpa read-only Btrfs + Snapper + nested /etc)
# Runs inside installer chroot (Calamares shellprocess@post_install or AutoYaST chroot-scripts)
# ONLY when building/installing ImagineOS Immutable.

LOG_FILE="/var/log/imagineos-seal-immutable.log"
mkdir -p /var/log
exec > >(tee -a "$LOG_FILE") 2>&1

echo "[*] ImagineOS Immutable Sealer starting..."

# Only run on Immutable installs (indicated by /etc/imagineos-immutable-live or /etc/imagineos-immutable or --force)
FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1
if [[ "$FORCE" -eq 0 && ! -f /etc/imagineos-immutable-live && ! -f /etc/imagineos-immutable ]]; then
    echo "[*] Mutable ImagineOS installation detected — skipping immutable sealing."
    exit 0
fi

# Mark installed OS as ImagineOS Immutable and clean up live-only marker
rm -f /etc/imagineos-immutable-live
printf 'IMAGINEOS_EDITION="immutable"\n' > /etc/imagineos-immutable

# Enable transactional-update & Snapper timers; disable snapper-zypp-plugin if present
systemctl enable transactional-update.timer 2>/dev/null || true
systemctl enable snapper-cleanup.timer 2>/dev/null || true
systemctl enable snapper-timeline.timer 2>/dev/null || true
systemctl disable snapper-boot.timer 2>/dev/null || true

# Ensure zypper multiversion is disabled (transactional-update manages kernels per snapshot)
if [[ -f /etc/zypp/zypp.conf ]]; then
    sed -i 's/^multiversion =.*/multiversion =/' /etc/zypp/zypp.conf 2>/dev/null || true
fi

# Ensure GRUB boots Btrfs snapshots natively
if [[ -f /etc/default/grub ]]; then
    if grep -q '^SUSE_BTRFS_SNAPSHOT_BOOTING=' /etc/default/grub; then
        sed -i 's/^SUSE_BTRFS_SNAPSHOT_BOOTING=.*/SUSE_BTRFS_SNAPSHOT_BOOTING=true/' /etc/default/grub
    else
        echo 'SUSE_BTRFS_SNAPSHOT_BOOTING=true' >> /etc/default/grub
    fi
    # Strip hardcoded rootflags=subvol=/@ and any Ventoy/live args cleanly (quote-safe Python)
    python3 - <<'PYSEAL_GRUB'
import re
from pathlib import Path
p = Path('/etc/default/grub')
out = []
for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
    m = re.match(r'^(GRUB_CMDLINE_LINUX(?:_DEFAULT)?=)(.*)$', line)
    if m:
        prefix, val = m.groups()
        vs = val.strip()
        body = vs[1:-1] if (len(vs) >= 2 and vs[0] in ('"', "'") and vs[-1] == vs[0]) else vs.strip('"\'')
        toks = []
        for t in body.split():
            k = t.split('=', 1)[0]
            if k in ('rdinit', 'iso-scan/filename', 'autoyast', 'self_update', 'insecure') or k.startswith('rd.live.') or k.startswith('vtoy') or t.startswith('rootflags=subvol='):
                continue
            toks.append(t)
        out.append(f'{prefix}"{" ".join(toks)}"')
    else:
        out.append(line)
p.write_text('\n'.join(out) + '\n', encoding='utf-8')
PYSEAL_GRUB
fi

# Verify target root filesystem is Btrfs
ROOT_FSTYPE="$(findmnt -n -o FSTYPE / 2>/dev/null || true)"
if [[ "$ROOT_FSTYPE" != "btrfs" ]]; then
    echo "[!] Root filesystem is '${ROOT_FSTYPE:-unknown}' (not btrfs) — cannot seal read-only Btrfs snapshot."
    exit 0
fi

# Check if YaST + read-only-root-fs ALREADY configured Snapper RO root & nested /etc subvolume
if grep -qE '^\S+\s+/\.snapshots\s+btrfs' /etc/fstab 2>/dev/null && grep -qE '^\S+\s+/etc\s+none\s+.*bind' /etc/fstab 2>/dev/null; then
    echo "[+] YaST/read-only-root-fs already created Snapper Btrfs RO layout + nested /etc subvolume."
    # Ensure root mount in fstab has ro=vfs
    if ! awk '$2 == "/" { print $4 }' /etc/fstab | grep -qw 'ro=vfs'; then
        gawk -i inplace '$2 == "/" { if ($4 !~ /(^|,)ro(=vfs)?(,|$)/) $4 = "ro=vfs," $4; else gsub(/(^|,)ro(,|$)/, "\\1ro=vfs\\2", $4) } { print }' /etc/fstab 2>/dev/null || true
    fi
    # Ensure /boot/writable exists
    if [[ ! -d /boot/writable ]] && command -v btrfs >/dev/null 2>&1; then
        btrfs subvolume create /boot/writable 2>/dev/null || mkdir -p /boot/writable
    fi
    dracut --force --regenerate-all 2>/dev/null || true
    flock -w 120 /run/imagineos-grub.lock grub2-mkconfig -o /boot/grub2/grub.cfg 2>/dev/null || true
    echo "[+] Immutable YaST target verified and finalized."
    exit 0
fi

# Calamares / fresh Btrfs root path: convert /@ into openSUSE MicroOS/Kalpa Snapper Snapshot #1 + nested /etc
ROOT_SRC="$(findmnt -n -o SOURCE / 2>/dev/null || true)"
ROOT_DEV="${ROOT_SRC%%\[*}"
ROOT_UUID="$(blkid -s UUID -o value "$ROOT_DEV" 2>/dev/null || true)"
if [[ -z "$ROOT_DEV" || -z "$ROOT_UUID" ]]; then
    echo "[!] Could not determine root Btrfs device/UUID (${ROOT_SRC}) — aborting seal."
    exit 1
fi

echo "[*] Sealing Btrfs root ${ROOT_DEV} (UUID=${ROOT_UUID}) into Snapper Snapshot #1..."
MNT_TOP="$(mktemp -d /tmp/imagineos-btrfs-top.XXXXXX)"
cleanup_top() {
    umount -R "${MNT_TOP}/@/.snapshots/1/snapshot/dev" 2>/dev/null || true
    umount "${MNT_TOP}/@/.snapshots/1/snapshot/proc" 2>/dev/null || true
    umount "${MNT_TOP}/@/.snapshots/1/snapshot/sys" 2>/dev/null || true
    umount "${MNT_TOP}/@/.snapshots/1/snapshot/boot/efi" 2>/dev/null || true
    umount "${MNT_TOP}" 2>/dev/null || true
    rmdir "${MNT_TOP}" 2>/dev/null || true
}
trap cleanup_top EXIT

mount -o subvolid=5 "$ROOT_DEV" "$MNT_TOP"

# Ensure base @ subvolume exists (Calamares creates /@)
if [[ ! -d "${MNT_TOP}/@" ]]; then
    echo "[!] Expected /@ subvolume not found under ${MNT_TOP} — skipping seal."
    exit 0
fi

# Create writable sibling subvolumes if Calamares/YaST didn't create them AND migrate existing contents
# so pre-installed apps (/opt/helium, /opt/bentopdf, /opt/artcraft, /opt/am-gui, /var/*, etc.) are never masked!
declare -A SUBVOL_MAP=(
    ["@var"]="var"
    ["@home"]="home"
    ["@opt"]="opt"
    ["@usr_local"]="usr/local"
    ["@root"]="root"
    ["@srv"]="srv"
)
for sub in @var @home @opt @usr_local @root @srv; do
    rel="${SUBVOL_MAP[$sub]}"
    created=0
    if [[ ! -d "${MNT_TOP}/${sub}" ]]; then
        btrfs subvolume create "${MNT_TOP}/${sub}"
        created=1
    fi
    src_dir="${MNT_TOP}/@/${rel}"
    dst_dir="${MNT_TOP}/${sub}"
    if [[ -d "$src_dir" ]] && [[ -n "$(ls -A "$src_dir" 2>/dev/null)" ]]; then
        if [[ "$created" -eq 1 ]] || [[ -z "$(ls -A "$dst_dir" 2>/dev/null)" ]]; then
            echo "[*] Migrating /${rel} into writable Btrfs subvolume ${sub}..."
            rsync --quiet --archive --xattrs --acls "${src_dir}/" "${dst_dir}/" || cp -a "${src_dir}/." "${dst_dir}/" || true
        fi
    fi
done

# Create /@/boot/writable subvolume for GRUB environment block on RO root
mkdir -p "${MNT_TOP}/@/boot"
if [[ ! -d "${MNT_TOP}/@/boot/writable" ]]; then
    btrfs subvolume create "${MNT_TOP}/@/boot/writable"
fi

# Create Snapper @/.snapshots subvolume and initial Snapshot #1
if [[ ! -d "${MNT_TOP}/@/.snapshots" ]]; then
    btrfs subvolume create "${MNT_TOP}/@/.snapshots"
fi
mkdir -p "${MNT_TOP}/@/.snapshots/1"

SNAP1="${MNT_TOP}/@/.snapshots/1/snapshot"
if [[ -d "$SNAP1" ]]; then
    btrfs property set -ts "$SNAP1" ro false 2>/dev/null || true
    btrfs subvolume delete "$SNAP1" 2>/dev/null || rm -rf "$SNAP1"
fi

# Create Snapshot #1 as writable first so we can nest the writable /etc subvolume & update fstab/initrd
btrfs subvolume snapshot "${MNT_TOP}/@" "$SNAP1"

# Create Snapper config + Snapshot #1 metadata
mkdir -p "${SNAP1}/etc/snapper/configs" "${SNAP1}/etc/sysconfig" "${SNAP1}/.snapshots" "${SNAP1}/boot/writable"
cat <<'SNAP_CFG_EOF' > "${SNAP1}/etc/snapper/configs/root"
SUBVOLUME="/"
FSTYPE="btrfs"
QGROUP=""
SPACE_LIMIT="0.5"
FREE_LIMIT="0.2"
ALLOW_USERS=""
ALLOW_GROUPS=""
SYNC_ACL="no"
BACKGROUND_COMPARISON="yes"
NUMBER_CLEANUP="yes"
NUMBER_MIN_AGE="1800"
NUMBER_LIMIT="2-10"
NUMBER_LIMIT_IMPORTANT="4-10"
TIMELINE_CREATE="no"
TIMELINE_CLEANUP="yes"
TIMELINE_MIN_AGE="1800"
TIMELINE_LIMIT_HOURLY="5"
TIMELINE_LIMIT_DAILY="7"
TIMELINE_LIMIT_WEEKLY="0"
TIMELINE_LIMIT_MONTHLY="0"
TIMELINE_LIMIT_YEARLY="0"
EMPTY_PRE_POST_CLEANUP="yes"
EMPTY_PRE_POST_MIN_AGE="1800"
SNAP_CFG_EOF

if [[ -f "${SNAP1}/etc/sysconfig/snapper" ]]; then
    grep -q '^SNAPPER_CONFIGS=' "${SNAP1}/etc/sysconfig/snapper" \
        && sed -i 's/^SNAPPER_CONFIGS=.*/SNAPPER_CONFIGS="root"/' "${SNAP1}/etc/sysconfig/snapper" \
        || echo 'SNAPPER_CONFIGS="root"' >> "${SNAP1}/etc/sysconfig/snapper"
else
    echo 'SNAPPER_CONFIGS="root"' > "${SNAP1}/etc/sysconfig/snapper"
fi

cat <<SNAP_INFO_EOF > "${MNT_TOP}/@/.snapshots/1/info.xml"
<?xml version="1.0"?>
<snapshot>
  <type>single</type>
  <num>1</num>
  <date>$(date -u '+%Y-%m-%d %H:%M:%S')</date>
  <description>Initial ImagineOS Immutable Snapshot</description>
</snapshot>
SNAP_INFO_EOF

# Convert /etc inside Snapshot #1 into a nested writable Btrfs subvolume (openSUSE 2026 read-only-root-fs layout)
echo "[*] Creating nested writable /etc Btrfs subvolume inside Snapshot #1..."
mv "${SNAP1}/etc" "${SNAP1}/etc.imagineos-orig"
btrfs subvolume create "${SNAP1}/etc"
rsync --quiet --archive --xattrs --acls "${SNAP1}/etc.imagineos-orig/" "${SNAP1}/etc/"
rm -rf "${SNAP1}/etc.imagineos-orig"

# Build canonical MicroOS/Kalpa fstab inside Snapshot #1 preserving EFI and swap entries
EFI_LINE="$(grep -E '\s/boot/efi\s' "${SNAP1}/etc/fstab" 2>/dev/null | head -n 1 || true)"
SWAP_LINE="$(grep -E '\sswap\s' "${SNAP1}/etc/fstab" 2>/dev/null | head -n 1 || true)"

cat <<FSTAB_EOF > "${SNAP1}/etc/fstab"
# /etc/fstab — ImagineOS Immutable (openSUSE transactional-update + Snapper read-only Btrfs root)
UUID=${ROOT_UUID}  /               btrfs  ro=vfs,defaults 0 0
UUID=${ROOT_UUID}  /.snapshots     btrfs  subvol=/@/.snapshots,defaults 0 0
/etc               /etc            none   bind,x-initrd.mount 0 0
UUID=${ROOT_UUID}  /var            btrfs  subvol=/@var,defaults,x-initrd.mount 0 0
UUID=${ROOT_UUID}  /home           btrfs  subvol=/@home,defaults 0 0
UUID=${ROOT_UUID}  /opt            btrfs  subvol=/@opt,defaults 0 0
UUID=${ROOT_UUID}  /usr/local      btrfs  subvol=/@usr_local,defaults 0 0
UUID=${ROOT_UUID}  /root           btrfs  subvol=/@root,defaults,x-initrd.mount 0 0
UUID=${ROOT_UUID}  /srv            btrfs  subvol=/@srv,defaults 0 0
UUID=${ROOT_UUID}  /boot/writable  btrfs  subvol=/@/boot/writable,defaults 0 0
tmpfs              /tmp            tmpfs  defaults,noatime,mode=1777 0 0
FSTAB_EOF
[[ -n "$EFI_LINE" ]] && printf '%s\n' "$EFI_LINE" >> "${SNAP1}/etc/fstab"
[[ -n "$SWAP_LINE" ]] && printf '%s\n' "$SWAP_LINE" >> "${SNAP1}/etc/fstab"

# Rebuild initrd & grub.cfg inside Snapshot #1 chroot so 50writable-etc & ro=vfs boot cleanly
mount --rbind /dev "${SNAP1}/dev"
mount -t proc proc "${SNAP1}/proc"
mount -t sysfs sysfs "${SNAP1}/sys"
if mountpoint -q /boot/efi 2>/dev/null; then
    mkdir -p "${SNAP1}/boot/efi"
    mount --bind /boot/efi "${SNAP1}/boot/efi"
fi

echo "[*] Rebuilding initrd (with 50writable-etc & btrfs) and GRUB inside Snapshot #1..."
chroot "$SNAP1" /usr/bin/dracut --force --regenerate-all 2>&1 || true
chroot "$SNAP1" /usr/sbin/grub2-mkconfig -o /boot/grub2/grub.cfg 2>&1 || true
if [[ -f "${SNAP1}/boot/grub2/grub.cfg" ]] && grep -qE "rdinit=/vtoy|rdinit=vtoy" "${SNAP1}/boot/grub2/grub.cfg" 2>/dev/null; then
    sed -i -E "s|[[:space:]]+rdinit=/vtoy/[^[:space:]]*||g; s|[[:space:]]+rdinit=vtoy/[^[:space:]]*||g" "${SNAP1}/boot/grub2/grub.cfg" 2>/dev/null || true
fi
if [[ -x "${SNAP1}/usr/sbin/imagineos-setup-secureboot.sh" ]]; then
    chroot "$SNAP1" /usr/sbin/imagineos-setup-secureboot.sh 2>&1 || true
fi

# Unmount chroot binds before sealing Snapshot #1 read-only
umount "${SNAP1}/boot/efi" 2>/dev/null || true
umount -R "${SNAP1}/dev" 2>/dev/null || true
umount "${SNAP1}/proc" 2>/dev/null || true
umount "${SNAP1}/sys" 2>/dev/null || true

# Seal Snapshot #1 read-only (nested /etc subvolume remains read-write!) and set as default Btrfs subvolume
btrfs property set -ts "$SNAP1" ro true
SNAP1_ID="$(btrfs subvolume list "$MNT_TOP" | awk '/@\/\.snapshots\/1\/snapshot$/ { print $2; exit }')"
if [[ -n "$SNAP1_ID" ]]; then
    btrfs subvolume set-default "$SNAP1_ID" "$MNT_TOP"
    echo "[+] Sealed Snapshot #1 (subvolid=${SNAP1_ID}, ro=true) as default bootable root!"
else
    echo "[!] Could not find Snapshot #1 subvolid!"
    exit 1
fi
SEAL_IMM_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-seal-immutable.sh"

cat <<'INSTALL_OPTS_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-install-options-gui"
#!/usr/bin/env python3
"""Pre-install options dialog for ImagineOS Live Installer (Optional Codecs & NVIDIA Auto-Detection)."""
import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

OPTS_FILE = Path("/run/imagineos-install-opts.env")


def detect_nvidia_gpu() -> str:
    try:
        r = subprocess.run(["lspci", "-nn"], capture_output=True, text=True, timeout=5)
        for line in r.stdout.splitlines():
            if any(k in line for k in ("VGA", "3D", "Display")) and "[10de:" in line.lower():
                parts = line.split(": ", 1)
                return parts[1].strip() if len(parts) > 1 else line.strip()
    except Exception:
        pass
    return ""


def detect_broadcom_wifi() -> str:
    wl_ids = (
        "[14e4:4311]", "[14e4:4312]", "[14e4:4313]", "[14e4:4315]",
        "[14e4:4328]", "[14e4:4329]", "[14e4:432b]", "[14e4:432c]", "[14e4:432d]",
        "[14e4:4353]", "[14e4:4357]", "[14e4:4358]", "[14e4:4359]", "[14e4:4365]",
        "[14e4:43a0]", "[14e4:43a3]", "[14e4:43b1]", "[14e4:43b2]", "[14e4:4727]",
    )
    try:
        r = subprocess.run(["lspci", "-nn"], capture_output=True, text=True, timeout=5)
        for line in r.stdout.splitlines():
            low = line.lower()
            if any(pid in low for pid in wl_ids):
                parts = line.split(": ", 1)
                return parts[1].strip() if len(parts) > 1 else line.strip()
    except Exception:
        pass
    return ""


class InstallOptionsDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.nv_gpu = detect_nvidia_gpu()
        self.bcm_wifi = detect_broadcom_wifi()
        is_immutable = os.path.exists("/etc/imagineos-immutable-live")
        edition = "ImagineOS Immutable" if is_immutable else "ImagineOS"

        self.setWindowTitle(f"{edition} — Optional Install Components")
        self.setFixedWidth(560)
        for ic in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(ic):
                self.setWindowIcon(QIcon(ic))
                break

        self.setStyleSheet("""
            QDialog, QWidget {
                background-color: #1a162b;
                color: #ede9fe;
                font-family: "Noto Sans", sans-serif;
                font-size: 10pt;
            }
            QFrame#card {
                background-color: #211b38;
                border: 1px solid #493b7a;
                border-radius: 10px;
            }
            QCheckBox {
                color: #f5f3ff;
                font-weight: 600;
                spacing: 10px;
            }
            QPushButton {
                background-color: #2a2146;
                color: #f3ecff;
                border: 1px solid #493b7a;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #3b2672; border-color: #a855f7; }
            QPushButton#primaryBtn {
                background-color: #7c3aed;
                border-color: #a855f7;
                color: #ffffff;
            }
            QPushButton#primaryBtn:hover { background-color: #8b5cf6; }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        logo = QLabel()
        for ic in ("/usr/share/pixmaps/imagineos-start.png", "/usr/share/pixmaps/distributor-logo.png"):
            if os.path.exists(ic):
                logo.setPixmap(QPixmap(ic).scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                break
        hdr.addWidget(logo)
        tcol = QVBoxLayout()
        t = QLabel(f"{edition} Install Options")
        t.setStyleSheet("font-size: 14pt; font-weight: bold; color: #f5f3ff;")
        sub = QLabel("Choose optional components to install automatically before first boot (requires internet; safely skipped if offline).")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #c4b5fd; font-size: 9.2pt;")
        tcol.addWidget(t)
        tcol.addWidget(sub)
        hdr.addLayout(tcol, 1)
        lay.addLayout(hdr)

        # Codecs card
        c_card = QFrame()
        c_card.setObjectName("card")
        cl = QVBoxLayout(c_card)
        cl.setContentsMargins(14, 12, 14, 12)
        self.codecs_cb = QCheckBox("Install Extra Media Codecs during installation (Recommended)")
        self.codecs_cb.setChecked(True)
        cl.addWidget(self.codecs_cb)
        c_desc = QLabel(
            "Downloads H.264, H.265/HEVC, AAC, MP3, and VLC codecs from Packman Essentials & OpenH264 directly into your initial system snapshot."
        )
        c_desc.setWordWrap(True)
        c_desc.setStyleSheet("color: #c4b5e0; font-size: 9pt; background: transparent; margin-left: 26px;")
        cl.addWidget(c_desc)
        lay.addWidget(c_card)

        # NVIDIA card
        n_card = QFrame()
        n_card.setObjectName("card")
        nl = QVBoxLayout(n_card)
        nl.setContentsMargins(14, 12, 14, 12)
        if self.nv_gpu:
            self.nvidia_cb = QCheckBox("Install NVIDIA Graphics Drivers during installation (Detected)")
            self.nvidia_cb.setChecked(True)
            n_desc_txt = f"Detected GPU: {self.nv_gpu}\nInstalls kernel-matched NVIDIA G06 drivers so your system boots directly with full hardware acceleration."
        else:
            self.nvidia_cb = QCheckBox("NVIDIA Graphics Drivers (No NVIDIA GPU detected)")
            self.nvidia_cb.setChecked(False)
            self.nvidia_cb.setEnabled(False)
            n_desc_txt = "AMD, Intel, and VirtualBox/KVM GPUs already use built-in open-source Mesa drivers out of the box."
        nl.addWidget(self.nvidia_cb)
        n_desc = QLabel(n_desc_txt)
        n_desc.setWordWrap(True)
        n_desc.setStyleSheet("color: #c4b5e0; font-size: 9pt; background: transparent; margin-left: 26px;")
        nl.addWidget(n_desc)
        lay.addWidget(n_card)

        # Broadcom Wi-Fi (wl) card
        b_card = QFrame()
        b_card.setObjectName("card")
        bl = QVBoxLayout(b_card)
        bl.setContentsMargins(14, 12, 14, 12)
        if self.bcm_wifi:
            self.broadcom_cb = QCheckBox("Install Broadcom Wi-Fi Driver (wl) during installation (Detected)")
            self.broadcom_cb.setChecked(True)
            b_desc_txt = f"Detected Wi-Fi: {self.bcm_wifi}\nInstalls kernel-matched proprietary broadcom-wl drivers (MacBook Air/Pro & Broadcom laptops; requires internet)."
        else:
            self.broadcom_cb = QCheckBox("Broadcom Wi-Fi Driver (No proprietary Broadcom Wi-Fi detected)")
            self.broadcom_cb.setChecked(False)
            self.broadcom_cb.setEnabled(False)
            b_desc_txt = "Intel, AMD/MediaTek, Realtek, and Atheros Wi-Fi adapters already use built-in open-source Linux drivers."
        bl.addWidget(self.broadcom_cb)
        b_desc = QLabel(b_desc_txt)
        b_desc.setWordWrap(True)
        b_desc.setStyleSheet("color: #c4b5e0; font-size: 9pt; background: transparent; margin-left: 26px;")
        bl.addWidget(b_desc)
        lay.addWidget(b_card)

        # Buttons
        btns = QHBoxLayout()
        skip_btn = QPushButton("Skip Extras & Continue")
        skip_btn.clicked.connect(self.on_skip)
        btns.addWidget(skip_btn)
        btns.addStretch(1)
        go_btn = QPushButton("Continue to Installer →")
        go_btn.setObjectName("primaryBtn")
        go_btn.clicked.connect(self.on_continue)
        btns.addWidget(go_btn)
        lay.addLayout(btns)

    def _write_opts(self, codecs: bool, nvidia: bool, broadcom: bool):
        try:
            OPTS_FILE.write_text(
                f"INSTALL_CODECS={1 if codecs else 0}\n"
                f"INSTALL_NVIDIA={1 if nvidia else 0}\n"
                f"INSTALL_BROADCOM={1 if broadcom else 0}\n",
                encoding="utf-8",
            )
            os.chmod(OPTS_FILE, 0o644)
        except Exception:
            pass

    def on_skip(self):
        self._write_opts(False, False, False)
        self.accept()

    def on_continue(self):
        self._write_opts(
            self.codecs_cb.isChecked(),
            self.nvidia_cb.isChecked() and bool(self.nv_gpu),
            self.broadcom_cb.isChecked() and bool(self.bcm_wifi),
        )
        self.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    dlg = InstallOptionsDialog()
    dlg.exec()
    sys.exit(0)
INSTALL_OPTS_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-install-options-gui"

cat <<'IMOS_AI_EOF' > "${OVERLAY_DIR}/usr/bin/imos-appimage"
#!/usr/bin/env python3
"""ImagineOS GitHub AppImage Manager — download, register, desktop-integrate, and auto-update AppImages."""
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

APP_DIR = Path(os.path.expanduser("~/Applications"))
REG_FILE = Path(os.path.expanduser("~/.config/imagineos/appimages.json"))
DESK_DIR = Path(os.path.expanduser("~/.local/share/applications"))
USER_AGENT = "ImagineOS-imos/1.0"


def load_registry() -> dict:
    if REG_FILE.is_file():
        try:
            data = json.loads(REG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("apps"), dict):
                return data
        except Exception:
            pass
    return {"apps": {}}


def save_registry(reg: dict) -> None:
    REG_FILE.parent.mkdir(parents=True, exist_ok=True)
    REG_FILE.write_text(json.dumps(reg, indent=2) + "\n", encoding="utf-8")


def parse_github_repo(spec: str) -> tuple[str, str] | None:
    spec = spec.strip().rstrip("/")
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git|/releases.*)?$", spec, re.I)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", spec)
    if m:
        return m.group(1), m.group(2)
    return None


def gh_latest_release(owner: str, repo: str) -> dict:
    url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def pick_appimage_asset(assets: list[dict]) -> dict | None:
    import platform as _plat
    mach = _plat.machine().lower()
    is_arm = mach in ("aarch64", "arm64")
    candidates = []
    for a in assets:
        name = str(a.get("name", ""))
        low = name.lower()
        if not low.endswith(".appimage"):
            continue
        if is_arm:
            if any(bad in low for bad in ("x86_64", "amd64", "x64", "i386", "i686", "32bit")):
                continue
            score = 10 if ("aarch64" in low or "arm64" in low) else 0
        else:
            if any(bad in low for bad in ("arm64", "aarch64", "armv7", "i386", "i686", "32bit", "riscv", "ppc64")):
                continue
            score = 10 if ("x86_64" in low or "amd64" in low or "x64" in low) else 0
        if "linux" in low:
            score += 3
        candidates.append((score, a))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _parse_elf_headers_readonly(app_path: Path) -> tuple[bool, int, int, dict[bytes, tuple[int, int]]]:
    """Strictly read-only ELF32/ELF64 section & extent parser (never mutates the AppImage)."""
    sections: dict[bytes, tuple[int, int]] = {}
    try:
        with open(app_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            file_size = fh.tell()
            if file_size < 52:
                return False, 0, file_size, sections
            fh.seek(0)
            ehdr = fh.read(64)
            if len(ehdr) < 52 or ehdr[:4] != b"\x7fELF":
                return False, 0, file_size, sections
            ei_class, ei_data = ehdr[4], ehdr[5]
            if ei_class not in (1, 2) or ei_data not in (1, 2):
                return False, 0, file_size, sections
            endian = "<" if ei_data == 1 else ">"
            if ei_class == 2:
                if len(ehdr) < 64:
                    return False, 0, file_size, sections
                e_phoff = struct.unpack_from(f"{endian}Q", ehdr, 32)[0]
                e_shoff = struct.unpack_from(f"{endian}Q", ehdr, 40)[0]
                e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(f"{endian}HHHHH", ehdr, 54)
                min_shent, min_phent = 64, 56
            else:
                e_phoff = struct.unpack_from(f"{endian}I", ehdr, 28)[0]
                e_shoff = struct.unpack_from(f"{endian}I", ehdr, 32)[0]
                e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(f"{endian}HHHHH", ehdr, 42)
                min_shent, min_phent = 40, 32
            elf_end = 64 if ei_class == 2 else 52
            if e_phoff > 0 and e_phnum > 0 and e_phentsize >= min_phent and e_phnum <= 256:
                ph_end = e_phoff + e_phnum * e_phentsize
                elf_end = max(elf_end, ph_end)
                if ph_end <= file_size:
                    fh.seek(e_phoff)
                    phtab = fh.read(e_phnum * e_phentsize)
                    for i in range(e_phnum):
                        off = i * e_phentsize
                        if ei_class == 2:
                            p_off = struct.unpack_from(f"{endian}Q", phtab, off + 8)[0]
                            p_fsz = struct.unpack_from(f"{endian}Q", phtab, off + 32)[0]
                        else:
                            p_off = struct.unpack_from(f"{endian}I", phtab, off + 4)[0]
                            p_fsz = struct.unpack_from(f"{endian}I", phtab, off + 16)[0]
                        if p_fsz > 0:
                            elf_end = max(elf_end, p_off + p_fsz)
            if e_shoff > 0 and e_shentsize >= min_shent:
                if e_shoff + e_shentsize <= file_size and (e_shnum == 0 or e_shstrndx == 0xFFFF):
                    fh.seek(e_shoff)
                    sh0 = fh.read(e_shentsize)
                    if len(sh0) >= min_shent:
                        sh0_sz = struct.unpack_from(f"{endian}Q", sh0, 32)[0] if ei_class == 2 else struct.unpack_from(f"{endian}I", sh0, 20)[0]
                        sh0_lk = struct.unpack_from(f"{endian}I", sh0, 40)[0] if ei_class == 2 else struct.unpack_from(f"{endian}I", sh0, 24)[0]
                        if e_shnum == 0:
                            e_shnum = sh0_sz
                        if e_shstrndx == 0xFFFF:
                            e_shstrndx = sh0_lk
                if 0 < e_shnum <= 4096:
                    sh_end = e_shoff + e_shnum * e_shentsize
                    elf_end = max(elf_end, sh_end)
                    if sh_end <= file_size:
                        fh.seek(e_shoff)
                        shtab = fh.read(e_shnum * e_shentsize)
                        parsed = []
                        for i in range(e_shnum):
                            off = i * e_shentsize
                            sh_name, sh_type = struct.unpack_from(f"{endian}II", shtab, off)
                            if ei_class == 2:
                                sh_off, sh_sz = struct.unpack_from(f"{endian}QQ", shtab, off + 24)
                            else:
                                sh_off, sh_sz = struct.unpack_from(f"{endian}II", shtab, off + 16)
                            parsed.append((sh_name, sh_type, sh_off, sh_sz))
                            if sh_type != 8 and sh_sz > 0:
                                elf_end = max(elf_end, sh_off + sh_sz)
                        if e_shstrndx < len(parsed):
                            _, _, str_off, str_sz = parsed[e_shstrndx]
                            if str_off > 0 and 0 < str_sz <= 262144 and str_off + str_sz <= file_size:
                                fh.seek(str_off)
                                shstrtab = fh.read(str_sz)
                                for sh_name, _sh_type, sh_off, sh_sz in parsed:
                                    if sh_name < len(shstrtab):
                                        nul = shstrtab.find(b"\x00", sh_name)
                                        name = shstrtab[sh_name:nul] if nul != -1 else shstrtab[sh_name:]
                                        if name:
                                            sections[name] = (sh_off, sh_sz)
            return True, elf_end, file_size, sections
    except Exception:
        return False, 0, 0, sections


def _read_elf_section_readonly(app_path: Path, section_name: bytes = b".upd_info") -> bytes:
    is_elf, _elf_end, file_size, sections = _parse_elf_headers_readonly(app_path)
    if not is_elf:
        return b""
    sec = sections.get(section_name)
    if not sec:
        return b""
    sh_off, sh_sz = sec
    if sh_off <= 0 or sh_sz <= 0 or sh_off + sh_sz > file_size:
        return b""
    try:
        with open(app_path, "rb") as fh:
            fh.seek(sh_off)
            return fh.read(min(sh_sz, 65536))
    except Exception:
        return b""


def download_file(url: str, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    total = 0
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if total > 0 and sys.stdout.isatty():
                    pct = int(done * 100 / total)
                    sys.stdout.write(f"\r  Downloading {dest.name}: {pct}% ({done // 1048576}/{total // 1048576} MiB)")
                    sys.stdout.flush()
            out.flush()
            os.fsync(out.fileno())
        if sys.stdout.isatty():
            sys.stdout.write("\n")
        if done <= 0 or (total > 0 and done != total):
            raise OSError(f"Incomplete/truncated AppImage download ({done}/{total} bytes).")
        if done < 65536:
            raise OSError(f"Downloaded file is too small to be a valid AppImage ({done} bytes).")
        is_elf, elf_end, fsize, _secs = _parse_elf_headers_readonly(tmp)
        if not is_elf or elf_end > fsize or (elf_end > 0 and fsize <= elf_end + 4096):
            raise OSError("Downloaded file is not a complete ELF AppImage (missing payload or truncated).")
        os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return h.hexdigest()


def write_desktop_entry(slug: str, display_name: str, app_path: Path) -> Path:
    DESK_DIR.mkdir(parents=True, exist_ok=True)
    desk = DESK_DIR / f"imos-appimage-{slug}.desktop"
    clean_orig = re.sub(r"\s*(?:\(AppImage\)|\[AppImage\]|\(AIMG\)|\[AIMG\]|AIMG)\s*$", "", display_name.strip(), flags=re.IGNORECASE).strip() or display_name.strip()
    shown_name = f"{clean_orig} AIMG"
    desk.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={shown_name}\n"
        f"Comment=AppImage managed by ImagineOS (imos)\n"
        f'Exec="{app_path}" %U\n'
        "Icon=application-x-executable\n"
        "Terminal=false\n"
        "Categories=Utility;Application;\n"
        "StartupNotify=true\n"
        "X-Chameleon-Shortcut-Tagged=AIMG\n"
        f"X-Chameleon-Orig-Name={clean_orig}\n",
        encoding="utf-8",
    )
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(DESK_DIR)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return desk


def cmd_install(spec: str) -> int:
    reg = load_registry()
    gh = parse_github_repo(spec)
    if gh:
        owner, repo = gh
        slug = re.sub(r"[^a-z0-9._-]+", "-", repo.lower()).strip("-")
        print(f"[*] Querying GitHub latest release for {owner}/{repo}...")
        try:
            rel = gh_latest_release(owner, repo)
        except Exception as exc:
            print(f"[!] Could not query GitHub release for {owner}/{repo}: {exc}", file=sys.stderr)
            return 1
        tag = str(rel.get("tag_name") or rel.get("name") or "latest")
        asset = pick_appimage_asset(rel.get("assets") or [])
        if not asset:
            print(f"[!] No x86_64 .AppImage asset found in {owner}/{repo} release {tag}.", file=sys.stderr)
            return 1
        dl_url = str(asset["browser_download_url"])
        fname = f"{slug}.AppImage"
        dest = APP_DIR / fname
        print(f"[*] Found {asset['name']} ({tag}) — downloading to {dest}...")
        sha = download_file(dl_url, dest)
        desk = write_desktop_entry(slug, repo, dest)
        reg["apps"][slug] = {
            "name": repo,
            "source_type": "github",
            "repo": f"{owner}/{repo}",
            "source_url": f"https://github.com/{owner}/{repo}",
            "download_url": dl_url,
            "asset_name": str(asset["name"]),
            "tag": tag,
            "sha256": sha,
            "path": str(dest),
            "desktop": str(desk),
        }
        save_registry(reg)
        print(f"[+] Installed {repo} ({tag}) -> {dest}")
        print(f"    Tracked in {REG_FILE} (will update automatically via 'imos update' & System Updater!).")
        return 0

    if re.match(r"^https?://.*\.appimage(\?.*)?$", spec, re.I):
        base = spec.split("?")[0].rstrip("/").split("/")[-1]
        slug = re.sub(r"\.appimage$", "", base, flags=re.I)
        slug = re.sub(r"[^a-z0-9._-]+", "-", slug.lower()).strip("-") or "app"
        dest = APP_DIR / f"{slug}.AppImage"
        print(f"[*] Downloading direct AppImage -> {dest}...")
        sha = download_file(spec, dest)
        desk = write_desktop_entry(slug, slug, dest)
        reg["apps"][slug] = {
            "name": slug,
            "source_type": "url",
            "source_url": spec,
            "download_url": spec,
            "asset_name": base,
            "tag": "direct",
            "sha256": sha,
            "path": str(dest),
            "desktop": str(desk),
        }
        save_registry(reg)
        print(f"[+] Installed {slug} -> {dest}")
        return 0

    print(f"[!] Unsupported AppImage source: {spec}", file=sys.stderr)
    print("    Pass a GitHub repo (owner/repo or https://github.com/owner/repo) or a direct .AppImage URL.", file=sys.stderr)
    return 2


def cmd_check() -> int:
    reg = load_registry()
    apps = reg.get("apps") or {}
    for slug, info in sorted(apps.items()):
        if info.get("source_type") != "github" or not info.get("repo"):
            continue
        owner, repo = info["repo"].split("/", 1)
        try:
            rel = gh_latest_release(owner, repo)
            tag = str(rel.get("tag_name") or "")
            cur = str(info.get("tag") or "")
            if tag and tag != cur and pick_appimage_asset(rel.get("assets") or []):
                print(f"APPIMAGE_UPDATE|{info.get('name', slug)}|{slug}|{cur} -> {tag}")
        except Exception:
            pass
    return 0


def cmd_update(target_slug: str = "") -> int:
    reg = load_registry()
    apps = reg.get("apps") or {}
    if not apps:
        print("[*] No tracked GitHub AppImages installed yet.")
        return 0
    updated = 0
    for slug, info in sorted(apps.items()):
        if target_slug and slug != target_slug.lower():
            continue
        if info.get("source_type") != "github" or not info.get("repo"):
            continue
        owner, repo = info["repo"].split("/", 1)
        cur_tag = str(info.get("tag") or "")
        try:
            rel = gh_latest_release(owner, repo)
            new_tag = str(rel.get("tag_name") or rel.get("name") or "")
            if not new_tag or new_tag == cur_tag:
                print(f"  [ok] {info.get('name', slug)} ({cur_tag}) is up to date.")
                continue
            asset = pick_appimage_asset(rel.get("assets") or [])
            if not asset:
                print(f"  [skip] {repo} {new_tag} has no x86_64 AppImage asset.")
                continue
            dest = Path(info.get("path") or (APP_DIR / f"{slug}.AppImage"))
            print(f"  [update] {repo}: {cur_tag} -> {new_tag} ({asset['name']})...")
            sha = download_file(str(asset["browser_download_url"]), dest)
            info["tag"] = new_tag
            info["asset_name"] = str(asset["name"])
            info["download_url"] = str(asset["browser_download_url"])
            info["sha256"] = sha
            updated += 1
            print(f"  [+] Updated {repo} to {new_tag}!")
        except Exception as exc:
            print(f"  [!] Failed checking {owner}/{repo}: {exc}")
    if updated > 0:
        save_registry(reg)
    print(f"[*] AppImage update check complete ({updated} updated).")
    return 0


def cmd_list() -> int:
    reg = load_registry()
    apps = reg.get("apps") or {}
    if not apps:
        print("No AppImages registered via imos yet. Try: imos appimage install owner/repo")
        return 0
    for slug, info in sorted(apps.items()):
        src = info.get("repo") or info.get("source_url", "")
        print(f"  {slug:22s}  {str(info.get('tag', '')):<14s}  {src}  ->  {info.get('path', '')}")
    return 0


def cmd_remove(slug: str) -> int:
    reg = load_registry()
    apps = reg.get("apps") or {}
    key = slug.lower()
    if key not in apps:
        print(f"[!] AppImage '{slug}' not found in registry. Run 'imos appimage list' to see tracked apps.", file=sys.stderr)
        return 1
    info = apps.pop(key)
    for pkey in ("path", "desktop"):
        p = Path(info.get(pkey, ""))
        if p.is_file():
            p.unlink(missing_ok=True)
    save_registry(reg)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(DESK_DIR)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"[+] Removed AppImage '{slug}' and its menu shortcut.")
    return 0


def read_embedded_upd_info(app_path: Path) -> str:
    """Extract AppImage Type-2 embedded update information (.upd_info ELF section or gh-releases-zsync marker).

    Strictly read-only: parses the ELF .upd_info section in pure Python instead of
    invoking `objcopy --dump-section` (which truncates AppImages in-place).
    """
    # 1. Strictly read-only pure-Python ELF .upd_info section extraction
    raw_sec = _read_elf_section_readonly(app_path, b".upd_info")
    if raw_sec:
        raw = raw_sec.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        if raw:
            return raw
    # 2. Pure-Python fast read-only scan of ELF header/runtime (first 2 MiB) for gh-releases-zsync / zsync
    try:
        with open(app_path, "rb") as fh:
            head = fh.read(2097152)
        m = re.search(rb"(gh-releases-zsync\|[^\x00\r\n]{3,240}|zsync\|https?://[^\x00\r\n]{4,240})", head)
        if m:
            return m.group(1).decode("utf-8", errors="ignore").strip()
    except Exception:
        pass
    return ""


def parse_upd_info_to_source(upd_info: str) -> tuple[str, str] | None:
    """Convert AppImage .upd_info string into ('github', 'owner/repo') or ('url', 'https://...')."""
    if not upd_info:
        return None
    parts = upd_info.split("|")
    if parts[0] == "gh-releases-zsync" and len(parts) >= 3 and parts[1] and parts[2]:
        return ("github", f"{parts[1]}/{parts[2]}")
    if parts[0] == "zsync" and len(parts) >= 2 and parts[1].startswith(("http://", "https://")):
        url = parts[1]
        if url.lower().endswith(".zsync"):
            url = url[:-6]
        return ("url", url)
    return None


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _try_chameleon_engine():
    chameleon_lib = "/usr/lib/chameleon-installer"
    if os.path.isdir(chameleon_lib):
        if chameleon_lib not in sys.path:
            sys.path.insert(0, chameleon_lib)
        try:
            from chameleon import appimage_engine  # type: ignore
            return appimage_engine
        except Exception:
            return None
    return None


def cmd_adopt(path_str: str, source_spec: str = "") -> int:
    eng = _try_chameleon_engine()
    if eng is not None:
        ok, msg = eng.adopt_local_appimage(path_str, source_spec, log_cb=print, auto_discover=True)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1

    src_path = Path(os.path.expanduser(path_str)).resolve()
    if not src_path.is_file():
        print(f"[!] AppImage file not found: {src_path}", file=sys.stderr)
        return 1

    src_type = ""
    src_val = ""
    if source_spec:
        gh = parse_github_repo(source_spec)
        if gh:
            src_type, src_val = "github", f"{gh[0]}/{gh[1]}"
        elif source_spec.startswith(("http://", "https://")):
            src_type, src_val = "url", source_spec
        else:
            print(f"[!] Invalid source URL or GitHub repo: {source_spec}", file=sys.stderr)
            return 2
    else:
        upd_info = read_embedded_upd_info(src_path)
        parsed = parse_upd_info_to_source(upd_info)
        if parsed:
            src_type, src_val = parsed
            print(f"[+] Detected embedded AppImage update info: {src_type} -> {src_val}")
        else:
            print(f"[!] No embedded update info found inside {src_path.name}.")
            print(f"    Specify a source manually: imos appimage adopt \"{src_path}\" owner/repo")
            return 1

    base = re.sub(r"\.appimage$", "", src_path.name, flags=re.I)
    slug = re.sub(r"[^a-z0-9._-]+", "-", base.lower()).strip("-") or "app"
    dest = src_path
    if not str(src_path).startswith(str(APP_DIR.resolve())):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        dest = APP_DIR / f"{slug}.AppImage"
        shutil.copy2(src_path, dest)
    os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    sha = file_sha256(dest)
    desk = write_desktop_entry(slug, base, dest)
    reg = load_registry()
    entry = {
        "name": base,
        "source_type": src_type,
        "source_url": f"https://github.com/{src_val}" if src_type == "github" else src_val,
        "download_url": "" if src_type == "github" else src_val,
        "asset_name": dest.name,
        "tag": "adopted",
        "sha256": sha,
        "path": str(dest),
        "desktop": str(desk),
    }
    if src_type == "github":
        entry["repo"] = src_val
    reg["apps"][slug] = entry
    save_registry(reg)
    print(f"[+] Adopted '{slug}' ({src_type}: {src_val}) -> {dest}")
    print("    Run 'imos appimage update' (or System Updater) to check/pull the latest release!")
    return 0


def cmd_set_source(slug: str, source_spec: str) -> int:
    reg = load_registry()
    apps = reg.get("apps") or {}
    key = slug.lower()
    if key not in apps:
        print(f"[!] AppImage '{slug}' not found. Use 'imos appimage adopt <path> <source>' for new files.", file=sys.stderr)
        return 1
    gh = parse_github_repo(source_spec)
    if gh:
        apps[key]["source_type"] = "github"
        apps[key]["repo"] = f"{gh[0]}/{gh[1]}"
        apps[key]["source_url"] = f"https://github.com/{gh[0]}/{gh[1]}"
        apps[key]["tag"] = apps[key].get("tag") or "adopted"
    elif source_spec.startswith(("http://", "https://")):
        apps[key]["source_type"] = "url"
        apps[key]["source_url"] = source_spec
        apps[key]["download_url"] = source_spec
        apps[key].pop("repo", None)
    else:
        print(f"[!] Invalid GitHub repo or URL: {source_spec}", file=sys.stderr)
        return 2
    save_registry(reg)
    print(f"[+] Updated source for '{slug}' -> {apps[key]['source_url']}")
    return 0


def cmd_scan(scan_dir: str = "") -> int:
    eng = _try_chameleon_engine()
    if eng is not None:
        dirs = [Path(os.path.expanduser(scan_dir))] if scan_dir else None
        res = eng.discover_system_appimages(scan_dirs=dirs, force_retry_local=True, log_cb=print)
        for ln in res.get("lines") or []:
            print(f"  {ln}")
        print(
            f"[*] Auto-discovery complete: {res['adopted']} newly adopted, "
            f"{res['upgraded']} existing AppImage(s) linked to upstream repos, "
            f"{res['unresolved']} local-only."
        )
        return 0

    target = Path(os.path.expanduser(scan_dir or str(APP_DIR)))
    if not target.is_dir():
        print(f"[*] Directory does not exist: {target}")
        return 0
    reg = load_registry()
    tracked_paths = {str(Path(v.get("path", "")).resolve()) for v in (reg.get("apps") or {}).values() if v.get("path")}
    found = sorted(p for p in target.iterdir() if p.is_file() and p.name.lower().endswith(".appimage"))
    if not found:
        print(f"[*] No .AppImage files found in {target}.")
        return 0
    adopted = 0
    for fp in found:
        if str(fp.resolve()) in tracked_paths:
            print(f"  [tracked]   {fp.name}")
            continue
        upd = read_embedded_upd_info(fp)
        parsed = parse_upd_info_to_source(upd)
        if parsed:
            print(f"  [auto-add]  {fp.name} -> {parsed[0]}:{parsed[1]}")
            if cmd_adopt(str(fp)) == 0:
                adopted += 1
        else:
            print(f"  [untracked] {fp.name}  (no embedded update info — link via: imos appimage adopt \"{fp}\" owner/repo)")
    print(f"[*] Scan complete ({adopted} newly registered from embedded update info).")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: imos-appimage {install <repo-or-url>|adopt <file> [repo-or-url]|set-source <slug> <repo-or-url>|scan [dir]|update [slug]|check|list|remove <slug>}")
        return 2
    sub = sys.argv[1]
    if sub == "install" and len(sys.argv) >= 3:
        return cmd_install(sys.argv[2])
    if sub in ("adopt", "track", "link", "register") and len(sys.argv) >= 3:
        return cmd_adopt(sys.argv[2], sys.argv[3] if len(sys.argv) >= 4 else "")
    if sub in ("set-source", "set-url") and len(sys.argv) >= 4:
        return cmd_set_source(sys.argv[2], sys.argv[3])
    if sub == "scan":
        return cmd_scan(sys.argv[2] if len(sys.argv) >= 3 else "")
    if sub == "update":
        return cmd_update(sys.argv[2] if len(sys.argv) >= 3 else "")
    if sub == "check":
        return cmd_check()
    if sub == "list":
        return cmd_list()
    if sub in ("remove", "rm") and len(sys.argv) >= 3:
        return cmd_remove(sys.argv[2])
    print("Usage: imos-appimage {install <repo-or-url>|adopt <file> [repo-or-url]|set-source <slug> <repo-or-url>|scan [dir]|update [slug]|check|list|remove <slug>}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
IMOS_AI_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imos-appimage"

cat <<'IMOS_CLI_EOF' > "${OVERLAY_DIR}/usr/bin/imos"
#!/usr/bin/env bash
set -uo pipefail

# ==============================================================================
# imos — ImagineOS Unified CLI (RPMs, Immutable Atomic Overlays, Flatpaks & GitHub AppImages)
# ==============================================================================

PURPLE='\033[1;35m'
CYAN='\033[1;36m'
GREEN='\033[1;32m'
YELLOW='\033[1;33m'
RED='\033[1;31m'
DIM='\033[2m'
RESET='\033[0m'

is_immutable() {
    command -v transactional-update >/dev/null 2>&1 && {
        [[ -f /etc/imagineos-immutable ]] || findmnt -n -o OPTIONS / 2>/dev/null | grep -qw ro
    }
}

need_root() {
    if [[ "$(id -u)" -ne 0 ]]; then
        exec sudo -E "$0" "$@"
    fi
}

# Run zypper / transactional-update through a transparent PTY while hiding the confusing
# "The following N items are locked and will not be changed by any action:" notice block.
run_clean_pkg_cmd() {
    python3 - "$@" <<'PYCLEAN_ZYP'
import fcntl, os, pty, re, select, signal, struct, subprocess, sys, termios, tty

cmd = sys.argv[1:]
ansi_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
lock_hdr_re = re.compile(r"^The following \d+ items? (?:is|are) locked and will not be changed by any action:")

is_tty = sys.stdin.isatty()
orig_termios = None
master_fd, slave_fd = pty.openpty()

def sync_winsize(*_):
    if is_tty:
        try:
            ws = fcntl.ioctl(sys.stdin.fileno(), termios.TIOCGWINSZ, b"\x00" * 8)
            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, ws)
        except OSError:
            pass

sync_winsize()
if is_tty:
    signal.signal(signal.SIGWINCH, sync_winsize)
    orig_termios = termios.tcgetattr(sys.stdin.fileno())
    tty.setraw(sys.stdin.fileno())

proc = subprocess.Popen(cmd, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, close_fds=True)
os.close(slave_fd)

skip_locked = False
pending = ""

def handle_line(raw_line: str) -> None:
    global skip_locked
    plain = ansi_re.sub("", raw_line).rstrip("\r\n")
    if lock_hdr_re.match(plain):
        skip_locked = True
        return
    if skip_locked:
        if plain.strip() == "":
            skip_locked = False
            return
        if plain.startswith((" ", "\t", "Available:", "Installed:")):
            return
        skip_locked = False
    os.write(sys.stdout.fileno(), raw_line.encode("utf-8", errors="replace"))

try:
    fds = [master_fd] + ([sys.stdin.fileno()] if is_tty else [])
    while True:
        try:
            r, _, _ = select.select(fds, [], [], 0.08)
        except InterruptedError:
            continue
        if is_tty and sys.stdin.fileno() in r:
            try:
                inp = os.read(sys.stdin.fileno(), 1024)
            except OSError:
                inp = b""
            if inp:
                os.write(master_fd, inp)
        if master_fd in r:
            try:
                data = os.read(master_fd, 4096)
            except OSError:
                break
            if not data:
                break
            pending += data.decode("utf-8", errors="replace")
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                handle_line(line + "\n")
            # Flush partial interactive prompts (e.g. "Continue? [y/n]: ") or carriage-return progress bars immediately
            if pending and not skip_locked:
                plain_p = ansi_re.sub("", pending)
                if not plain_p.startswith("The following ") and ("\r" in pending or plain_p.rstrip().endswith((":", "?", "]"))):
                    os.write(sys.stdout.fileno(), pending.encode("utf-8", errors="replace"))
                    pending = ""
        elif proc.poll() is not None:
            break
    if pending:
        handle_line(pending)
finally:
    if is_tty and orig_termios is not None:
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, orig_termios)
    try:
        os.close(master_fd)
    except OSError:
        pass

sys.exit(proc.wait())
PYCLEAN_ZYP
}

edition_label() {
    if is_immutable; then
        echo "ImagineOS Immutable (Atomic Btrfs / transactional-update)"
    else
        echo "ImagineOS Slowroll (Mutable / zypper)"
    fi
}

print_help() {
    echo -e "${PURPLE}imos${RESET} — ImagineOS Unified Package, Flatpak & AppImage CLI  ${DIM}[$(edition_label)]${RESET}"
    echo ""
    echo -e "${CYAN}Unified Package Commands (Auto-detects RPM / Flatpak / GitHub AppImage):${RESET}"
    echo "  imos install <pkg|app-id|github-url>  Install RPM (atomic overlay on Immutable), Flatpak, or GitHub AppImage"
    echo "  imos remove  <pkg>                    Remove RPM package(s) (aliases: rm, uninstall)"
    echo "  imos update                           Update system RPMs + Flatpaks + tracked GitHub AppImages"
    echo "  imos search  <query>                  Search RPM & Flatpak repositories (alias: se)"
    echo "  imos info    <pkg>                    Show detailed RPM package info"
    echo ""
    echo -e "${CYAN}Flatpak Commands (alias: fp):${RESET}"
    echo "  imos flatpak install <app-id>         Install Flatpak app from Flathub"
    echo "  imos flatpak remove  <app-id>         Uninstall Flatpak app"
    echo "  imos flatpak search  <query>          Search Flathub & configured Flatpak remotes"
    echo "  imos flatpak list                     List installed Flatpak apps"
    echo "  imos flatpak update                   Update system & user Flatpaks"
    echo ""
    echo -e "${CYAN}GitHub AppImage Commands (alias: ai):${RESET}"
    echo "  imos appimage install <owner/repo|url>      Download latest AppImage from GitHub, create shortcut & track updates"
    echo "  imos appimage adopt   <file> [repo|url]     Register an existing AppImage (auto-reads embedded .upd_info if present!)"
    echo "  imos appimage set-source <name> <repo|url>  Attach or change the GitHub/download URL for a tracked AppImage"
    echo "  imos appimage scan    [dir]                 Scan ~/Applications for untracked AppImages & auto-register embedded sources"
    echo "  imos appimage update  [name]                Check GitHub & update all tracked AppImages"
    echo "  imos appimage list                          List tracked AppImages"
    echo "  imos appimage remove  <name>                Remove a tracked AppImage and its shortcut"
    echo ""
    echo -e "${CYAN}Immutable Snapshot Commands:${RESET}"
    echo "  imos status                           Show neofetch-style system info, edition, snapshot & imos commands"
    echo "  imos changelog [--all|--online|N]     Show text-only ImagineOS release changelog"
    echo "  imos snapshots                        List Snapper Btrfs snapshots"
    echo "  imos rollback [num]                   Roll back to previous (or specified) snapshot"
    echo "  imos shell                            Open an interactive transactional-update snapshot shell"
    echo "  imos apply                            Apply pending snapshot live (when supported)"
    echo ""
    echo -e "${CYAN}Performance & Benchmarks:${RESET}"
    echo "  imos sched [status|lavd|bpfland|cosmos|flash|default]  Show or switch live sched_ext CPU scheduler"
    echo "  imos bench [--quick|--compare [a.json b.json]]         Run standardized latency/CPU/RAM/NVMe benchmark"
    echo "  imos sound [gui|list|detect|stereo|2.1|5.1|7.1|7.1-dual-sub|reset]  PipeWire Sound Configurator (Experimental)"
    echo ""
    echo -e "${CYAN}Community OBS Installer (Unsupported — AUR-style):${RESET}"
    echo "  imos opi <query>                      Search/install community OBS packages via OPI (UNSUPPORTED; use at own risk)"
    echo ""
    echo -e "${CYAN}ImagineOS Helpers:${RESET}"
    echo "  imos store | chameleon | codecs | nvidia | mok | welcome | updater | guide"
    echo ""
}

CMD="${1:-help}"
shift || true

case "$CMD" in
    -h|--help|help)
        print_help
        exit 0
        ;;

    flatpak|fp)
        SUB="${1:-help}"
        shift || true
        case "$SUB" in
            install|in|add)
                flatpak install --system -y flathub "$@" || flatpak install -y "$@"
                exit $?
                ;;
            remove|rm|uninstall)
                flatpak uninstall -y "$@"
                exit $?
                ;;
            search|se)
                flatpak search "$@"
                exit $?
                ;;
            list|ls)
                flatpak list --app
                exit $?
                ;;
            update|up)
                flatpak update --system -y --noninteractive || true
                flatpak update --user -y --noninteractive || true
                exit 0
                ;;
            *)
                echo "Usage: imos flatpak {install|remove|search|list|update} [args...]"
                exit 2
                ;;
        esac
        ;;

    appimage|ai)
        exec /usr/bin/imos-appimage "$@"
        ;;

    install|in|add)
        if [[ $# -eq 0 ]]; then
            echo -e "${RED}[!] Usage: imos install <rpm-pkg | flatpak-id | https://github.com/owner/repo>${RESET}" >&2
            exit 2
        fi
        # Smart auto-routing for single GitHub/AppImage URL or reverse-DNS Flatpak ID
        if [[ $# -eq 1 ]]; then
            if [[ "$1" =~ ^https?://github\.com/[^/]+/[^/]+ ]] || [[ "$1" =~ \.[Aa]pp[Ii]mage(\?.*)?$ ]]; then
                exec /usr/bin/imos-appimage install "$1"
            fi
            if [[ "$1" =~ ^[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+$ ]] && [[ ! "$1" =~ \.rpm$ ]]; then
                echo -e "${PURPLE}[imos]${RESET} Detected Flatpak app ID — installing via Flathub: $1"
                flatpak install --system -y flathub "$1" || flatpak install -y "$1"
                exit $?
            fi
        fi
        need_root "$CMD" "$@"
        if is_immutable; then
            echo -e "${PURPLE}[imos]${RESET} Installing into next atomic Btrfs snapshot overlay: $*"
            run_clean_pkg_cmd transactional-update --continue pkg install --auto-agree-with-licenses "$@"
            rc=$?
            if [[ "$rc" -eq 0 ]]; then
                echo -e "${GREEN}[+] Installed in new atomic snapshot!${RESET} Reboot to activate (or run ${CYAN}imos status${RESET})."
            fi
            exit "$rc"
        else
            echo -e "${PURPLE}[imos]${RESET} Installing via zypper: $*"
            run_clean_pkg_cmd zypper --gpg-auto-import-keys in --auto-agree-with-licenses "$@"
            exit $?
        fi
        ;;

    remove|rm|uninstall|del)
        if [[ $# -eq 0 ]]; then
            echo -e "${RED}[!] Usage: imos remove <package...>${RESET}" >&2
            exit 2
        fi
        if [[ $# -eq 1 ]] && [[ "$1" =~ ^[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+$ ]]; then
            flatpak uninstall -y "$1"
            exit $?
        fi
        need_root "$CMD" "$@"
        if is_immutable; then
            echo -e "${PURPLE}[imos]${RESET} Removing from next atomic Btrfs snapshot: $*"
            run_clean_pkg_cmd transactional-update --continue pkg remove "$@"
            rc=$?
            [[ "$rc" -eq 0 ]] && echo -e "${GREEN}[+] Removed in new atomic snapshot!${RESET} Reboot to activate."
            exit "$rc"
        else
            echo -e "${PURPLE}[imos]${RESET} Removing via zypper: $*"
            run_clean_pkg_cmd zypper rm "$@"
            exit $?
        fi
        ;;

    update|up|upgrade|dup)
        # Update user-owned tracked GitHub AppImages & user Flatpaks BEFORE elevating to root
        if [[ "$(id -u)" -ne 0 ]]; then
            if command -v imos-appimage >/dev/null 2>&1; then
                echo -e "${PURPLE}[imos]${RESET} Checking tracked GitHub AppImages for updates..."
                /usr/bin/imos-appimage update || true
            fi
            if command -v flatpak >/dev/null 2>&1; then
                echo -e "${PURPLE}[imos]${RESET} Updating user Flatpaks..."
                flatpak update --user -y --noninteractive || true
            fi
        fi
        need_root "$CMD" "$@"
        if systemctl is-active --quiet imagineos-repo-refresh.service 2>/dev/null; then
            systemctl stop imagineos-repo-refresh.service >/dev/null 2>&1 || true
        fi
        if is_immutable; then
            echo -e "${PURPLE}[imos]${RESET} Updating ImagineOS Immutable (atomic transactional-update dup)..."
            run_clean_pkg_cmd transactional-update --continue dup "$@"
            rc=$?
            if command -v flatpak >/dev/null 2>&1; then
                echo -e "${PURPLE}[imos]${RESET} Updating system Flatpaks..."
                flatpak update --system -y --noninteractive || true
            fi
            if [[ -x /usr/sbin/imagineos-update-github-apps.sh ]]; then
                echo -e "${PURPLE}[imos]${RESET} Checking bundled GitHub apps (Euro-Office, Helium, ArtCraft, AM-GUI, BentoPDF)..."
                /usr/sbin/imagineos-update-github-apps.sh --apply || true
            fi
            [[ "$rc" -eq 0 ]] && echo -e "${GREEN}[+] Atomic update complete!${RESET} Reboot to activate the new snapshot (${CYAN}imos status${RESET})."
            exit "$rc"
        else
            echo -e "${PURPLE}[imos]${RESET} Refreshing repositories & updating ImagineOS Slowroll..."
            zypper --gpg-auto-import-keys ref && run_clean_pkg_cmd zypper dup --auto-agree-with-licenses "$@"
            rc=$?
            if command -v flatpak >/dev/null 2>&1; then
                echo -e "${PURPLE}[imos]${RESET} Updating system Flatpaks..."
                flatpak update --system -y --noninteractive || true
            fi
            if [[ -x /usr/sbin/imagineos-update-github-apps.sh ]]; then
                echo -e "${PURPLE}[imos]${RESET} Checking bundled GitHub apps (Euro-Office, Helium, ArtCraft, AM-GUI, BentoPDF)..."
                /usr/sbin/imagineos-update-github-apps.sh --apply || true
            fi
            exit "$rc"
        fi
        ;;

    check-apps)
        if [[ -x /usr/sbin/imagineos-update-github-apps.sh ]]; then
            echo -e "${PURPLE}[imos]${RESET} Checking upstream GitHub versions for bundled apps..."
            /usr/sbin/imagineos-update-github-apps.sh --check
        fi
        ;;

    update-apps)
        need_root "$CMD" "$@"
        if [[ -x /usr/sbin/imagineos-update-github-apps.sh ]]; then
            /usr/sbin/imagineos-update-github-apps.sh --apply
        fi
        ;;

    label-shortcuts)
        if command -v chameleon-tui >/dev/null 2>&1; then
            exec chameleon-tui --label-shortcuts "$@"
        elif command -v chameleon-installer >/dev/null 2>&1; then
            exec chameleon-installer --label-shortcuts "$@"
        else
            echo -e "${RED}[!] Chameleon Installer is not installed. Install imagineos-chameleon first.${RESET}" >&2
            exit 1
        fi
        ;;

    search|se)
        if [[ $# -eq 0 ]]; then
            echo -e "${RED}[!] Usage: imos search <query> [--source all|native|flatpak|appimage|nix|snap|community]${RESET}" >&2
            exit 2
        fi
        if [[ -x /usr/bin/imos-chameleon ]]; then
            exec /usr/bin/imos-chameleon search "$@"
        fi
        echo -e "${PURPLE}=== RPM Packages ===${RESET}"
        zypper se "$@" || true
        if command -v flatpak >/dev/null 2>&1; then
            echo -e "\n${PURPLE}=== Flatpak Apps (Flathub) ===${RESET}"
            flatpak search "$@" 2>/dev/null | head -n 20 || true
        fi
        exit 0
        ;;

    info)
        if [[ $# -eq 0 ]]; then
            echo -e "${RED}[!] Usage: imos info <package>${RESET}" >&2
            exit 2
        fi
        zypper info "$@"
        exit $?
        ;;

    status)
        if command -v fastfetch >/dev/null 2>&1; then
            fastfetch --config /etc/fastfetch/config.jsonc 2>/dev/null || fastfetch
            echo ""
        else
            PRETTY_OS="$(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | head -n 1 | cut -d= -f2- | tr -d '"')"
            CPU_MODEL="$(awk -F: '/^model name/{gsub(/^[ 	]+/,"",$2); print $2; exit}' /proc/cpuinfo 2>/dev/null || echo unknown)"
            MEM_INFO="$(free -h 2>/dev/null | awk '/^Mem:/{print $3 " / " $2}')"
            UP_INFO="$(awk '{s=int($1); d=int(s/86400); h=int((s%86400)/3600); m=int((s%3600)/60); if(d>0) printf "%dd %dh %dm",d,h,m; else if(h>0) printf "%dh %dm",h,m; else printf "%dm",m}' /proc/uptime 2>/dev/null || echo n/a)"
            echo -e "${PURPLE}   ___                   _             ___  ___  ${RESET}  ${PURPLE}${PRETTY_OS:-ImagineOS}${RESET}"
            echo -e "${PURPLE}  |_ _|_ __ ___   __ _  __ _(_)_ __   ___ / _ \\/ __| ${RESET}  ${CYAN}Edition:${RESET}  $(edition_label)"
            echo -e "${PURPLE}   | || '_ \` _ \\ / _\` |/ _\` | | '_ \\ / _ \\ | | \\__ \\ ${RESET}  ${CYAN}Kernel:${RESET}   $(uname -r)"
            echo -e "${PURPLE}   | || | | | | | (_| | (_| | | | | |  __/ |_| |__) | ${RESET}  ${CYAN}Uptime:${RESET}   ${UP_INFO:-n/a}"
            echo -e "${PURPLE}  |___|_| |_| |_|\\__,_|\\__, |_|_| |_|\\___|\\___/____/  ${RESET}  ${CYAN}CPU:${RESET}      ${CPU_MODEL}"
            echo -e "${PURPLE}                       |___/                          ${RESET}  ${CYAN}Memory:${RESET}   ${MEM_INFO:-n/a}"
            echo ""
        fi
        echo -e "${PURPLE}ImagineOS Status${RESET}"
        echo -e "  ${CYAN}Edition:${RESET}   $(edition_label)"
        echo -e "  ${CYAN}Root FS:${RESET}   $(findmnt -n -o FSTYPE,OPTIONS / 2>/dev/null || true)"
        if is_immutable; then
            ACTIVE_SUBVOL="$(findmnt -n -o OPTIONS / 2>/dev/null | grep -oE 'subvol=[^,]+' | cut -d= -f2 || true)"
            ACTIVE_SNAP="$(echo "$ACTIVE_SUBVOL" | grep -oE '[0-9]+' | head -n 1 || true)"
            echo -e "  ${CYAN}Snapshot:${RESET}  #${ACTIVE_SNAP:-active} (${ACTIVE_SUBVOL:-read-only Btrfs})"
            if [[ "$(id -u)" -eq 0 ]] && command -v snapper >/dev/null 2>&1; then
                snapper list --columns number,default,active,date,description 2>/dev/null | tail -n 6 | sed 's/^/  /' || true
            fi
        fi
        echo ""
        echo -e "${PURPLE}Quick imos Commands:${RESET}"
        echo -e "  ${CYAN}imos update${RESET}             Update system RPMs, Flatpaks & tracked AppImages"
        echo -e "  ${CYAN}imos install <pkg|url>${RESET}  Install RPM (atomic overlay on Immutable), Flatpak, or AppImage"
        echo -e "  ${CYAN}imos remove <pkg>${RESET}       Remove RPM or Flatpak cleanly"
        echo -e "  ${CYAN}imos changelog${RESET}          View ImagineOS release notes & changelog (text-only)"
        echo -e "  ${CYAN}imos label-shortcuts${RESET}    Preview / apply FPAK & AIMG labels to Flatpak & AppImage shortcuts"
        echo -e "  ${CYAN}imos sched [mode]${RESET}       Inspect or switch live sched_ext CPU scheduler"
        echo -e "  ${CYAN}imos bench [--quick]${RESET}    Run kernel/system benchmark suite"
        if is_immutable; then
            echo -e "  ${CYAN}imos snapshots${RESET}          List Snapper Btrfs snapshots"
            echo -e "  ${CYAN}imos rollback [num]${RESET}     Roll back to previous snapshot on next reboot"
        fi
        echo -e "  ${CYAN}imos opi <query>${RESET}        Search/install OBS community packages (unsupported)"
        echo -e "  ${CYAN}imos --help${RESET}             Show full imos command reference"
        exit 0
        ;;

    changelog|changes|whatsnew)
        python3 - "$@" <<'PYCL_CLI'
import json, sys, textwrap, urllib.request
from pathlib import Path

args = sys.argv[1:]
show_all = "--all" in args or "-a" in args
fetch_online = "--online" in args or "-o" in args
limit = 3
for a in args:
    if a.isdigit() and int(a) > 0:
        limit = int(a)

PURPLE = "\033[1;35m"
CYAN = "\033[1;36m"
GREEN = "\033[1;32m"
YELLOW = "\033[1;33m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"
TAG_COLORS = {
    "new": GREEN,
    "improved": CYAN,
    "fixed": YELLOW,
    "visual": PURPLE,
    "licensing": DIM,
}

local_paths = [
    Path("/usr/share/imagineos/changelog.json"),
    Path("/usr/share/imagineos/docs/changelog.json"),
]
data = None
source_label = "offline"

if fetch_online:
    try:
        with urllib.request.urlopen(urllib.request.Request("https://imagineos.net/changelog.json", headers={"User-Agent": "ImagineOS-CLI/1.0"}), timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
            source_label = "https://imagineos.net/changelog.json"
    except Exception as e:
        print(f"{YELLOW}[!] Online fetch failed ({e}); falling back to local changelog.{RESET}")

if data is None:
    for lp in local_paths:
        if lp.is_file():
            try:
                data = json.loads(lp.read_text(encoding="utf-8"))
                source_label = str(lp)
                break
            except Exception:
                pass

if data is None:
    try:
        with urllib.request.urlopen(urllib.request.Request("https://imagineos.net/changelog.json", headers={"User-Agent": "ImagineOS-CLI/1.0"}), timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
            source_label = "https://imagineos.net/changelog.json"
    except Exception as e:
        print(f"[!] Could not load changelog locally or online: {e}", file=sys.stderr)
        sys.exit(1)

releases = data.get("releases", [])
if not releases:
    print("No changelog entries found.")
    sys.exit(0)

shown = releases if show_all else releases[:limit]
print(f"{PURPLE}ImagineOS Changelog{RESET} {DIM}({source_label} — showing {len(shown)} of {len(releases)} releases){RESET}")
print(f"{DIM}" + "=" * 72 + f"{RESET}")

for rel in shown:
    ver = rel.get("version", "unknown")
    date = rel.get("date", "")
    status = rel.get("status", "Release")
    summary = rel.get("summary", "")
    print(f"\n{BOLD}{PURPLE}ImagineOS {ver}{RESET}  {DIM}[{status} · {date}]{RESET}")
    if summary:
        for ln in textwrap.wrap(summary, width=76):
            print(f"  {ln}")
    for h in rel.get("highlights", []):
        if isinstance(h, dict):
            tag = str(h.get("tag", "note")).lower()
            txt = str(h.get("text", ""))
        else:
            tag = "note"
            txt = str(h)
        col = TAG_COLORS.get(tag, CYAN)
        prefix = f"  {col}[{tag.upper()}]{RESET} "
        wrapped = textwrap.wrap(txt, width=70)
        if wrapped:
            print(prefix + wrapped[0])
            for cont in wrapped[1:]:
                print(" " * (len(tag) + 5) + cont)

if not show_all and len(releases) > len(shown):
    print(f"\n{DIM}Tip: run 'imos changelog --all' for full history or 'imos changelog --online' for latest live notes.{RESET}")
PYCL_CLI
        exit $?
        ;;

    snapshots|snap|snaps)
        need_root "$CMD" "$@"
        command -v snapper >/dev/null 2>&1 && exec snapper list "$@"
        echo -e "${YELLOW}[!] snapper is not installed on this system.${RESET}"
        exit 1
        ;;

    rollback)
        need_root "$CMD" "$@"
        if ! is_immutable; then
            echo -e "${YELLOW}[!] Rollback via transactional-update is for ImagineOS Immutable.${RESET}"
            exit 1
        fi
        transactional-update rollback "$@"
        rc=$?
        [[ "$rc" -eq 0 ]] && echo -e "${GREEN}[+] Rollback prepared — reboot to boot the restored snapshot.${RESET}"
        exit "$rc"
        ;;

    shell)
        need_root "$CMD" "$@"
        if ! is_immutable; then
            exec bash -l
        fi
        exec transactional-update --continue shell "$@"
        ;;

    apply)
        need_root "$CMD" "$@"
        is_immutable && exec transactional-update apply "$@"
        echo -e "${GREEN}[*] Mutable edition applies updates immediately.${RESET}"
        exit 0
        ;;

    codecs)
        need_root "$CMD" "$@"
        exec /usr/sbin/imagineos-install-codecs.sh "$@"
        ;;

    nvidia)
        need_root "$CMD" "$@"
        exec /usr/sbin/imagineos-install-nvidia.sh --force "$@"
        ;;

    mok)
        need_root "$CMD" "$@"
        exec /usr/sbin/imagineos-setup-secureboot.sh --mok-only "$@"
        ;;

    welcome)
        exec /usr/bin/imagineos-welcome "$@"
        ;;

    updater)
        if [[ -x /usr/bin/chameleon-installer ]]; then
            exec /usr/bin/chameleon-installer --updates "$@"
        fi
        exec /usr/bin/imagineos-updater "$@"
        ;;

    tui)
        if [[ -x /usr/bin/chameleon-tui ]]; then
            exec /usr/bin/chameleon-tui "$@"
        fi
        echo -e "${YELLOW}[!] Chameleon-TUI (/usr/bin/chameleon-tui) is not installed yet.${RESET}" >&2
        exit 1
        ;;

    tray|security|audit|cve|set-default|setup-nix|setup-snap|hide-snaps|show-snaps|self-update)
        if [[ -x /usr/bin/imos-chameleon ]]; then
            exec /usr/bin/imos-chameleon "$CMD" "$@"
        fi
        echo -e "${YELLOW}[!] Chameleon CLI (/usr/bin/imos-chameleon) is not installed yet.${RESET}" >&2
        exit 1
        ;;

    store|chameleon|gui)
        if [[ -x /usr/bin/chameleon-installer ]]; then
            exec /usr/bin/chameleon-installer "$@"
        fi
        echo -e "${YELLOW}[!] Chameleon Installer (/usr/bin/chameleon-installer) is not installed yet.${RESET}" >&2
        exit 1
        ;;

    sched|scheduler|scx)
        SUB="${1:-status}"
        shift || true
        if [[ "$SUB" == "status" ]]; then
            STATE="$(cat /sys/kernel/sched_ext/state 2>/dev/null || echo unavailable)"
            OPS="$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo EEVDF)"
            [[ "$STATE" != "enabled" || -z "$OPS" ]] && OPS="EEVDF (stock Linux scheduler)"
            ANANICY="$(systemctl is-active ananicy-cpp.service 2>/dev/null || true)"; [[ -z "$ANANICY" ]] && ANANICY=inactive
            THP_EN="$(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null || echo n/a)"
            THP_SH="$(cat /sys/kernel/mm/transparent_hugepage/shmem_enabled 2>/dev/null || echo n/a)"
            MGLRU="$(cat /sys/kernel/mm/lru_gen/enabled 2>/dev/null || echo n/a)"
            COMP="$(cat /proc/sys/vm/compaction_proactiveness 2>/dev/null || echo n/a)"
            NTSYNC="$([ -e /dev/ntsync ] && echo loaded || echo not-loaded)"
            GOV="$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo n/a)"
            EPP="$(cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference 2>/dev/null || echo n/a)"
            AMD_FAM="$(awk -F: '/^cpu family/{gsub(/[^0-9]/,"",$2); print $2; exit}' /proc/cpuinfo 2>/dev/null || echo n/a)"
            CSTATE="$(grep -o 'processor.max_cstate=[^ ]*' /proc/cmdline 2>/dev/null || echo unrestricted)"
            echo -e "${PURPLE}ImagineOS Kernel & Scheduler Performance Status${RESET}"
            echo "  Kernel         : $(uname -r)"
            echo "  CPU Scheduler  : ${OPS} (sched_ext=${STATE})"
            echo "  ananicy-cpp    : ${ANANICY}"
            echo "  THP / shmem    : ${THP_EN} | shmem=${THP_SH}"
            echo "  MGLRU / Comp   : ${MGLRU} | compaction_proactiveness=${COMP}"
            echo "  ntsync / Gov   : ${NTSYNC} | gov=${GOV} (epp=${EPP})"
            echo "  CPU Family/Cst : family=${AMD_FAM} | max_cstate=${CSTATE}"
            echo ""
            echo "Switch live: imos sched {lavd|bpfland|cosmos|flash|default}"
            exit 0
        fi
        need_root "$CMD" "$SUB" "$@"
        exec /usr/sbin/imagineos-setup-helper.sh set-scheduler "$SUB"
        ;;

    bench|benchmark)
        exec /usr/bin/imos-bench "$@"
        ;;

    sound|audio)
        if [[ ! -x /usr/bin/imagineos-sound-config ]]; then
            echo -e "${RED}[!] ImagineOS Sound Configurator is not installed. Run 'imos update' first.${RESET}" >&2
            exit 1
        fi
        SUB="${1:-gui}"
        shift || true
        case "$SUB" in
            gui|--gui) exec /usr/bin/imagineos-sound-config --gui "$@" ;;
            list|--list) exec /usr/bin/imagineos-sound-config --list ;;
            detect|status|--detect|--status) exec /usr/bin/imagineos-sound-config --detect ;;
            reset|--reset) exec /usr/bin/imagineos-sound-config --reset "$@" ;;
            stereo|2.1|5.1|5.1-direct|7.1|7.1-dual-sub)
                exec /usr/bin/imagineos-sound-config --apply "$SUB" "$@" ;;
            *) exec /usr/bin/imagineos-sound-config "$SUB" "$@" ;;
        esac
        ;;

    opi)
        echo -e "${YELLOW}[!] ImagineOS Notice — OPI (OBS Package Installer) is UNSUPPORTED:${RESET}" >&2
        echo "    Think of OPI as the AUR for openSUSE. Third-party OBS/home repositories are" >&2
        echo "    community-maintained and NOT supported by ImagineOS due to potential instability" >&2
        echo "    or dependency conflicts. Use at your own risk." >&2
        echo "" >&2
        if ! command -v /usr/bin/opi >/dev/null 2>&1; then
            echo -e "${RED}[!] 'opi' is not installed yet. Install it with: imos install opi${RESET}" >&2
            exit 1
        fi
        if is_immutable; then
            echo -e "${CYAN}[*] Immutable edition — running OPI inside an atomic snapshot (reversible via 'imos rollback')...${RESET}" >&2
            need_root "$CMD" "$@"
            exec transactional-update --continue run /usr/bin/opi "$@"
        fi
        exec /usr/bin/opi "$@"
        ;;

    guide)
        exec xdg-open /usr/share/imagineos/docs/imagineos-guide.html
        ;;

    *)
        echo -e "${RED}[!] Unknown imos command: ${CMD}${RESET}" >&2
        echo "    Run 'imos --help' to see available commands." >&2
        exit 2
        ;;
esac
IMOS_CLI_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imos"

cat <<'IMOS_BENCH_EOF' > "${OVERLAY_DIR}/usr/bin/imos-bench"
#!/usr/bin/env python3
"""imos-bench — Reproducible ImagineOS Kernel, Scheduler, CPU, RAM & NVMe Benchmark Suite."""
import argparse
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OUT_DIR = Path.home() / "Benchmarks"


def read_txt(path: str, default: str = "n/a") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return default


def run_cmd(cmd: list[str], timeout: int = 300) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def collect_snapshot() -> dict:
    cpu_model = "unknown"
    cpu_family = "n/a"
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("model name") and cpu_model == "unknown":
                cpu_model = line.split(":", 1)[1].strip()
            elif line.startswith("cpu family") and cpu_family == "n/a":
                cpu_family = line.split(":", 1)[1].strip()
    except Exception:
        pass
    scx_state = read_txt("/sys/kernel/sched_ext/state", "unavailable")
    scx_ops = read_txt("/sys/kernel/sched_ext/root/ops", "")
    sched = f"{scx_ops} (sched_ext)" if scx_state == "enabled" and scx_ops else "EEVDF (stock)"
    _, ananicy = run_cmd(["systemctl", "is-active", "ananicy-cpp.service"], timeout=5)
    cmdline = read_txt("/proc/cmdline", "")
    m_cs = re.search(r"processor\.max_cstate=\S+", cmdline)
    return {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "hostname": platform.node(),
        "kernel": platform.release(),
        "cpu_model": cpu_model,
        "cpu_family": cpu_family,
        "cpus": os.cpu_count() or 1,
        "scheduler": sched,
        "ananicy_cpp": ananicy.strip() or "inactive",
        "thp_enabled": read_txt("/sys/kernel/mm/transparent_hugepage/enabled"),
        "thp_defrag": read_txt("/sys/kernel/mm/transparent_hugepage/defrag"),
        "thp_shmem": read_txt("/sys/kernel/mm/transparent_hugepage/shmem_enabled"),
        "mglru": read_txt("/sys/kernel/mm/lru_gen/enabled"),
        "ntsync": "loaded" if Path("/dev/ntsync").exists() else "not-loaded",
        "governor": read_txt("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
        "epp": read_txt("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"),
        "max_cstate": m_cs.group(0) if m_cs else "unrestricted",
    }


def bench_schbench(quick: bool) -> dict:
    if not shutil.which("schbench"):
        return {"skipped": "install schbench (imos install schbench)"}
    ncpu = os.cpu_count() or 2
    m_threads = max(1, min(2, ncpu // 2))
    workers = max(1, ncpu // m_threads)
    dur = 8 if quick else 15
    rc, out = run_cmd(["schbench", "-m", str(m_threads), "-t", str(workers), "-r", str(dur)], timeout=dur + 30)
    if rc != 0:
        return {"error": out.strip()[-200:]}
    res = {"duration_s": dur, "msg_threads": m_threads, "workers_per_msg": workers}
    # Parse Wakeup Latencies block
    in_wake = False
    for line in out.splitlines():
        if "Wakeup Latencies" in line:
            in_wake = True
            continue
        if in_wake and ("Request Latencies" in line or "RPS percentiles" in line or not line.strip()):
            in_wake = False
        if in_wake:
            m = re.search(r"(50\.0|90\.0|99\.0|99\.9)th:\s*(\d+)", line)
            if m:
                k = "p" + m.group(1).replace(".0", "").replace(".", "_") + "_us"
                res[k] = int(m.group(2))
        m_rps = re.search(r"average rps:\s*([0-9.]+)", line, re.I)
        if m_rps:
            res["avg_rps"] = float(m_rps.group(1))
    return res


def bench_sysbench_cpu(quick: bool) -> dict:
    if not shutil.which("sysbench"):
        return {"skipped": "install sysbench (imos install sysbench)"}
    ncpu = os.cpu_count() or 2
    dur = 8 if quick else 15
    rc, out = run_cmd(["sysbench", "cpu", f"--threads={ncpu}", f"--time={dur}", "--cpu-max-prime=20000", "run"])
    if rc != 0:
        return {"error": out.strip()[-200:]}
    res = {"threads": ncpu, "duration_s": dur}
    m_eps = re.search(r"events per second:\s*([0-9.]+)", out)
    m_p95 = re.search(r"95th percentile:\s*([0-9.]+)", out)
    if m_eps:
        res["events_per_sec"] = float(m_eps.group(1))
    if m_p95:
        res["p95_ms"] = float(m_p95.group(1))
    return res


def bench_sysbench_threads(quick: bool) -> dict:
    if not shutil.which("sysbench"):
        return {"skipped": "install sysbench (imos install sysbench)"}
    ncpu = os.cpu_count() or 2
    dur = 6 if quick else 10
    rc, out = run_cmd(["sysbench", "threads", f"--threads={ncpu * 2}", f"--time={dur}", "run"])
    if rc != 0:
        return {"error": out.strip()[-200:]}
    res = {"threads": ncpu * 2, "duration_s": dur}
    m_eps = re.search(r"events per second:\s*([0-9.]+)", out)
    m_p95 = re.search(r"95th percentile:\s*([0-9.]+)", out)
    if m_eps:
        res["events_per_sec"] = float(m_eps.group(1))
    if m_p95:
        res["p95_ms"] = float(m_p95.group(1))
    return res


def bench_sysbench_mem(quick: bool) -> dict:
    if not shutil.which("sysbench"):
        return {"skipped": "install sysbench (imos install sysbench)"}
    ncpu = os.cpu_count() or 2
    total_sz = "16G" if quick else "32G"
    rc, out = run_cmd([
        "sysbench", "memory", f"--threads={ncpu}",
        "--memory-block-size=1M", f"--memory-total-size={total_sz}", "run"
    ])
    if rc != 0:
        return {"error": out.strip()[-200:]}
    res = {"threads": ncpu, "total_size": total_sz}
    m_mb = re.search(r"\(([0-9.]+)\s*MiB/sec\)", out)
    if m_mb:
        res["mib_per_sec"] = float(m_mb.group(1))
    return res


def bench_zstd(quick: bool) -> dict:
    if not shutil.which("zstd"):
        return {"skipped": "install zstd"}
    size_mb = 128 if quick else 256
    shm = Path("/dev/shm") if Path("/dev/shm").exists() else Path(tempfile.gettempdir())
    payload = shm / f"imos-bench-zstd-{os.getpid()}.bin"
    try:
        # Deterministic compressible + mixed entropy payload in RAM (zero disk noise)
        chunk = (b"ImagineOS-Slowroll-Kernel-Benchmark-2026-" * 1024 + bytes(range(256)) * 256)[:1024 * 1024]
        with open(payload, "wb") as f:
            for i in range(size_mb):
                f.write(chunk)
        t0 = time.perf_counter()
        rc, out = run_cmd(["zstd", "-T0", "-3", "-c", str(payload), "-o", "/dev/null"])
        dt = max(0.001, time.perf_counter() - t0)
        if rc != 0:
            return {"error": out.strip()[-200:]}
        return {"size_mb": size_mb, "elapsed_s": round(dt, 3), "mb_per_sec": round(size_mb / dt, 1)}
    finally:
        try:
            payload.unlink(missing_ok=True)
        except Exception:
            pass


def bench_fio(quick: bool) -> dict:
    if not shutil.which("fio"):
        return {"skipped": "install fio (imos install fio)"}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    testfile = OUT_DIR / f".fio-test-{os.getpid()}"
    dur = 6 if quick else 12
    try:
        rc, out = run_cmd([
            "fio", "--name=randrw4k", f"--filename={testfile}",
            "--ioengine=io_uring", "--direct=1", "--rw=randrw", "--rwmixread=70",
            "--bs=4k", "--size=256M", "--iodepth=32", "--numjobs=1",
            "--time_based", f"--runtime={dur}", "--group_reporting", "--output-format=json"
        ], timeout=dur + 40)
        if rc != 0:
            return {"error": out.strip()[-200:]}
        data = json.loads(out[out.find("{"):])
        job = data["jobs"][0]
        return {
            "duration_s": dur,
            "read_iops": round(job["read"]["iops"], 1),
            "write_iops": round(job["write"]["iops"], 1),
            "read_p99_us": round(job["read"]["clat_ns"]["percentile"].get("99.000000", 0) / 1000.0, 1),
            "write_p99_us": round(job["write"]["clat_ns"]["percentile"].get("99.000000", 0) / 1000.0, 1),
        }
    except Exception as e:
        return {"error": str(e)}
    finally:
        try:
            testfile.unlink(missing_ok=True)
        except Exception:
            pass


def compare_runs(files: list[Path]) -> int:
    if len(files) < 2:
        jsons = sorted(OUT_DIR.glob("imagineos-bench-*.json"))
        if len(jsons) < 2:
            print("[!] Need at least 2 saved runs in ~/Benchmarks/ to compare. Run 'imos bench' twice (e.g., before & after switching schedulers).")
            return 1
        a_path, b_path = jsons[-2], jsons[-1]
    else:
        a_path, b_path = files[0], files[1]

    a = json.loads(a_path.read_text(encoding="utf-8"))
    b = json.loads(b_path.read_text(encoding="utf-8"))

    print(f"=== ImagineOS Benchmark Comparison ===")
    print(f"Run A: {a_path.name}  [{a['snapshot']['scheduler']} | {a['snapshot']['kernel']} | {a['snapshot']['max_cstate']}]")
    print(f"Run B: {b_path.name}  [{b['snapshot']['scheduler']} | {b['snapshot']['kernel']} | {b['snapshot']['max_cstate']}]")
    print("")
    rows = [
        ("schbench wakeup p50 (us)  [lower=better]", ("schbench", "p50_us"), False),
        ("schbench wakeup p99 (us)  [lower=better]", ("schbench", "p99_us"), False),
        ("schbench wakeup p99.9(us) [lower=better]", ("schbench", "p99_9_us"), False),
        ("schbench avg RPS          [higher=better]", ("schbench", "avg_rps"), True),
        ("sysbench CPU events/sec   [higher=better]", ("sysbench_cpu", "events_per_sec"), True),
        ("sysbench Threads ev/sec   [higher=better]", ("sysbench_threads", "events_per_sec"), True),
        ("sysbench Memory MiB/sec   [higher=better]", ("sysbench_memory", "mib_per_sec"), True),
        ("zstd -T0 RAM MB/sec       [higher=better]", ("zstd", "mb_per_sec"), True),
        ("fio 4K RandRead IOPS      [higher=better]", ("fio", "read_iops"), True),
        ("fio 4K RandWrite IOPS     [higher=better]", ("fio", "write_iops"), True),
        ("fio 4K Read p99 (us)      [lower=better]", ("fio", "read_p99_us"), False),
    ]
    print(f"{'Metric':<44} {'Run A':>12} {'Run B':>12} {'Delta':>12}")
    print("-" * 84)
    for label, (sec, key), higher_better in rows:
        va = a.get("results", {}).get(sec, {}).get(key)
        vb = b.get("results", {}).get(sec, {}).get(key)
        if va is None or vb is None:
            continue
        if va == 0:
            delta_s = "n/a"
        else:
            pct = ((vb - va) / abs(va)) * 100.0
            good = (pct > 0) if higher_better else (pct < 0)
            tag = "+" if pct >= 0 else ""
            mark = " (better)" if abs(pct) >= 0.5 and good else (" (slower)" if abs(pct) >= 0.5 else "")
            delta_s = f"{tag}{pct:.1f}%{mark}"
        print(f"{label:<44} {va:>12} {vb:>12} {delta_s:>12}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="ImagineOS reproducible kernel & scheduler benchmark suite")
    ap.add_argument("--quick", action="store_true", help="Fast ~45-second A/B test pass")
    ap.add_argument("--compare", nargs="*", metavar="JSON", help="Compare last 2 runs (or 2 specified JSON files)")
    args = ap.parse_args()

    if args.compare is not None:
        return compare_runs([Path(x) for x in args.compare])

    snap = collect_snapshot()
    mode = "quick" if args.quick else "standard"
    print(f"=== ImagineOS Performance Benchmark ({mode}) ===")
    print(f"  Kernel      : {snap['kernel']}")
    print(f"  CPU         : {snap['cpu_model']} (family={snap['cpu_family']}, threads={snap['cpus']})")
    print(f"  Scheduler   : {snap['scheduler']} | ananicy-cpp={snap['ananicy_cpp']}")
    print(f"  Memory/MM   : THP={snap['thp_enabled']} | shmem={snap['thp_shmem']} | MGLRU={snap['mglru']} | ntsync={snap['ntsync']}")
    print(f"  Power/Boost : gov={snap['governor']} | epp={snap['epp']} | max_cstate={snap['max_cstate']}")
    print("")

    results = {}
    steps = [
        ("schbench", "1/6 Scheduler wakeup latency (schbench)", bench_schbench),
        ("sysbench_cpu", "2/6 Multi-core CPU throughput (sysbench cpu)", bench_sysbench_cpu),
        ("sysbench_threads", "3/6 Thread contention & locking (sysbench threads)", bench_sysbench_threads),
        ("sysbench_memory", "4/6 Memory bandwidth / THP (sysbench memory)", bench_sysbench_mem),
        ("zstd", "5/6 In-RAM multi-thread compression (zstd -T0)", bench_zstd),
        ("fio", "6/6 Storage 4K io_uring random I/O (fio)", bench_fio),
    ]
    for key, title, fn in steps:
        print(f"[*] {title}...", flush=True)
        res = fn(args.quick)
        results[key] = res
        print("    ->", ", ".join(f"{k}={v}" for k, v in res.items()), flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    jpath = OUT_DIR / f"imagineos-bench-{stamp}.json"
    tpath = OUT_DIR / f"imagineos-bench-{stamp}.txt"

    payload = {"mode": mode, "snapshot": snap, "results": results}
    jpath.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"ImagineOS Benchmark Report ({mode}) - {snap['timestamp']}",
        "=" * 70,
        f"Kernel      : {snap['kernel']}",
        f"CPU         : {snap['cpu_model']} (family={snap['cpu_family']}, threads={snap['cpus']})",
        f"Scheduler   : {snap['scheduler']} | ananicy-cpp={snap['ananicy_cpp']}",
        f"Memory/MM   : THP={snap['thp_enabled']} | defrag={snap['thp_defrag']} | shmem={snap['thp_shmem']} | MGLRU={snap['mglru']}",
        f"Power/Boost : gov={snap['governor']} | epp={snap['epp']} | max_cstate={snap['max_cstate']}",
        "",
    ]
    for k, v in results.items():
        lines.append(f"[{k}] " + ", ".join(f"{rk}={rv}" for rk, rv in v.items()))
    tpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("")
    print(f"[+] Saved report: {tpath}")
    print(f"[+] Saved JSON  : {jpath}")
    print("Tip: Switch scheduler with 'imos sched bpfland' (or 'imos sched default') and run 'imos bench --quick', then 'imos bench --compare'!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
IMOS_BENCH_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imos-bench"


mkdir -p "${OVERLAY_DIR}/usr/share/imagineos/docs" "${OVERLAY_DIR}/etc/skel/Documents"
cat <<'IMOS_GUIDE_EOF' > "${OVERLAY_DIR}/usr/share/imagineos/docs/imagineos-guide.html"
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ImagineOS Guide &amp; imos Reference</title>
<style>
  :root {
    --bg: #141122;
    --card: #1e1933;
    --border: #3c2f68;
    --accent: #a855f7;
    --accent-bg: #7c3aed;
    --text: #ede9fe;
    --muted: #b9add6;
    --code-bg: #120e21;
    --green: #4ade80;
    --cyan: #38bdf8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 32px 20px;
    background: var(--bg); color: var(--text);
    font-family: "Noto Sans", system-ui, sans-serif;
    line-height: 1.6;
  }
  .wrap { max-width: 960px; margin: 0 auto; }
  header {
    background: linear-gradient(135deg, #241944, #1b1433);
    border: 1px solid var(--border);
    border-radius: 14px; padding: 28px 32px; margin-bottom: 24px;
  }
  h1 { margin: 0 0 6px; font-size: 2rem; color: #f5f3ff; }
  h2 { color: #d8b4fe; margin: 0 0 12px; font-size: 1.35rem; }
  h3 { color: var(--cyan); margin: 16px 0 8px; font-size: 1.05rem; }
  p.sub { margin: 0; color: var(--muted); }
  section {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 22px 26px; margin-bottom: 20px;
  }
  table { width: 100%; border-collapse: collapse; margin-top: 10px; }
  th, td {
    text-align: left; padding: 10px 12px;
    border-bottom: 1px solid #302557; vertical-align: top;
  }
  th { color: #e9d5ff; background: #261f42; }
  code, pre {
    font-family: "Hack", "DejaVu Sans Mono", monospace;
    background: var(--code-bg); color: #e9d5ff;
    border: 1px solid #312654; border-radius: 6px;
  }
  code { padding: 2px 6px; font-size: 0.92em; }
  pre { padding: 14px 16px; overflow-x: auto; line-height: 1.5; }
  .badge {
    display: inline-block; padding: 2px 10px; border-radius: 99px;
    background: var(--accent-bg); color: #fff; font-size: 0.8rem; font-weight: 700;
    margin-bottom: 8px;
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
  .box { background: #18132b; border: 1px solid #35295e; border-radius: 10px; padding: 16px 18px; }
  ul { padding-left: 20px; margin: 6px 0; }
  li { margin-bottom: 5px; }
  footer { text-align: center; color: var(--muted); font-size: 0.88rem; margin-top: 28px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <span class="badge">ImagineOS Offline Reference</span>
    <h1>ImagineOS Guide &amp; <code>imos</code> CLI Reference</h1>
    <p class="sub">Everything you need for ImagineOS Slowroll (Rolling) and ImagineOS Immutable (Atomic Btrfs) — available anytime offline.</p>
  </header>

  <section>
    <h2>1. The <code>imos</code> Unified Command-Line Tool</h2>
    <p><code>imos</code> is ImagineOS's unified CLI for installing, removing, and updating <strong>RPM packages</strong> (automatic atomic overlay on Immutable, direct <code>zypper</code> on Rolling), <strong>Flatpaks</strong>, and <strong>GitHub AppImages</strong>.</p>
    <pre># System updates (RPMs + Flatpaks + all tracked GitHub AppImages!)
imos update

# Install RPM packages (automatically layered into next atomic snapshot on Immutable)
imos install htop fastfetch neovim

# Install Flatpak apps (auto-detects Flathub IDs or use `imos flatpak`)
imos install com.spotify.Client
imos flatpak search blender

# Download, adopt &amp; auto-update AppImages (auto-reads embedded .upd_info too!)
imos appimage install owner/repo
imos install https://github.com/owner/repo
imos appimage adopt ~/Applications/MyApp.AppImage                 # auto-reads embedded update info!
imos appimage adopt ~/Applications/MyApp.AppImage owner/repo      # or link a GitHub repo manually
imos appimage scan                                                # scan ~/Applications &amp; auto-register
imos appimage set-source myapp https://github.com/owner/repo
imos appimage list
imos appimage update
imos appimage remove &lt;name&gt;

# Immutable snapshot &amp; rollback commands
imos status
imos snapshots
imos rollback          # Roll back to previous snapshot on next reboot
imos shell             # Open an interactive transactional-update snapshot shell

# Built-in ImagineOS helpers
imos codecs            # Install Packman + OpenH264 Extra Media Codecs
imos nvidia            # Auto-detect &amp; install kernel-matched NVIDIA G06 drivers
imos sched status      # Show active sched_ext CPU scheduler, ananicy-cpp, THP &amp; C-state tuning
imos sched lavd        # Switch live to scx_lavd (or bpfland / cosmos / flash / default)
imos bench --quick     # Run standardized latency, CPU, memory &amp; NVMe benchmark
imos bench --compare   # Side-by-side % delta between your last two benchmark runs
imos mok               # Queue UEFI Secure Boot MOK enrollment (password: imagineos)
imos welcome           # Open ImagineOS Welcome &amp; Quick Setup GUI
imos gui               # Open Chameleon Installer (Unified App Store &amp; System Updater)
imos updater           # Open Chameleon's Integrated System Updater directly
imos tui               # Launch Chameleon-TUI interactive terminal App Store
imos security          # Run installed-app CVE &amp; distro security advisory scan
imos label-shortcuts   # Preview / apply FPAK, AIMG, NIX &amp; SNAP desktop shortcut labels</pre>
  </section>

  <section>
    <h2>1b. Chameleon Installer &amp; <code>chameleon-tui</code> (GUI + Terminal App Store &amp; Updater)</h2>
    <p><strong>Chameleon Installer</strong> is ImagineOS's unified App Store and integrated System Updater — managing native packages, Flatpaks, AppImages (with automatic repo discovery &amp; updates), Nixpkgs/Flakes, Snaps (optional / hideable), and community packages with a single login per session (15-minute AFK timeout) and taskbar update notifications (<code>chameleon-tray</code>). On non-ImagineOS Linux distros, installing Chameleon also installs the cross-distro <code>imos</code> CLI wrapper and <code>chameleon-tui</code> automatically.</p>
    <pre># Launch interactive purple terminal App Store &amp; Updater
chameleon-tui              # or: imos tui

# Inside Chameleon-TUI keybindings:
#   1-7  Switch tabs (Discover, Search, Updates, Installed, Sources, Security, Help)
#   /    Search across native repos, Flatpak, AppImage, Nix, Snap &amp; community repos
#   i/r  Install or remove selected application
#   u/a  Update selected item or run unified Update All
#   L    Label Flatpak (FPAK), AppImage (AIMG), Nix (NIX) &amp; Snap (SNAP) shortcuts
#   U    Check &amp; apply Chameleon self-update
#   q    Quit Chameleon-TUI

# Direct CLI subcommands (work on ImagineOS &amp; every supported Linux distro):
chameleon-tui --security-audit           # Scan installed apps &amp; distro for CVEs
chameleon-tui --check-deps &lt;pkg&gt;         # YaST-style dependency &amp; conflict preflight
chameleon-tui --cve &lt;pkg&gt; [version]      # Inspect CVSS v3.1 score &amp; advisories
chameleon-tui --cleanup-appimages        # Preview / trash older duplicate AppImages
chameleon-tui --label-shortcuts --apply  # Apply FPAK/AIMG/NIX/SNAP labels (--restore to undo)
chameleon-tui --setup-nix                # Guided Nix setup on any distro
chameleon-tui --setup-snap               # Guided snapd / 3rd-party Snap backend setup
chameleon-tui --hide-snaps               # Completely hide Snap across GUI, TUI &amp; imos
chameleon-tui --set-default-pkgmgr       # Register Chameleon as default package manager</pre>
  </section>

  <section>
    <h2>2. ImagineOS Immutable vs. ImagineOS Slowroll (Rolling)</h2>
    <p>Both editions share the exact same KDE Plasma 6 purple desktop, universal Intel &amp; AMD kernel tuning, curated repos, Secure Boot support, and pre-installed tools. Choose the model that fits how you work:</p>
    <table>
      <thead>
        <tr>
          <th>Feature</th>
          <th>ImagineOS Immutable (Atomic Btrfs)</th>
          <th>ImagineOS Slowroll (Rolling)</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>Root Filesystem</strong></td>
          <td>Read-only Btrfs snapshot (<code>ro=vfs</code>) + writable <code>/etc</code>, <code>/var</code>, <code>/home</code></td>
          <td>Traditional writable Btrfs root</td>
        </tr>
        <tr>
          <td><strong>System Updates</strong></td>
          <td>Atomic background snapshots (<code>transactional-update</code>); active on reboot with instant GRUB rollback</td>
          <td>Live in-place rolling updates via System Updater / <code>zypper dup</code></td>
        </tr>
        <tr>
          <td><strong>App Installation</strong></td>
          <td>Flatpaks (Bazaar), GitHub AppImages (<code>imos</code> / AM-GUI), Distrobox/Podman, or overlay RPMs via <code>imos install</code></td>
          <td>Direct RPMs (Myrlyn / <code>imos</code> / <code>zypper</code>), Flatpaks, and AppImages</td>
        </tr>
        <tr>
          <td><strong>Best For</strong></td>
          <td>Everyday users, gamers, creators, and anyone who wants an unbreakable desktop with 1-click GRUB rollbacks</td>
          <td>Power users &amp; tinkerers who frequently modify system libraries, kernel modules, or custom services live</td>
        </tr>
      </tbody>
    </table>
  </section>

  <section>
    <h2>3. UEFI Secure Boot &amp; MOK Enrollment</h2>
    <p>ImagineOS ships Microsoft-signed <code>shim</code> and openSUSE-signed GRUB/kernel packages. If Secure Boot is enabled on your PC, a blue <strong>Perform MOK management</strong> screen may appear <strong>once</strong> after install or after adding NVIDIA/VirtualBox drivers:</p>
    <div class="box">
      <ol>
        <li>Select <strong>Enroll MOK</strong></li>
        <li>Select <strong>Continue &rarr; Yes</strong></li>
        <li>Enter the one-time enrollment password: <code>imagineos</code></li>
        <li>Select <strong>Reboot</strong></li>
      </ol>
      <p style="margin:6px 0 0;color:#b9add6;font-size:0.9rem;">Note: <code>imagineos</code> is a one-time UEFI key confirmation code cleared automatically after reboot (not your login password).</p>
    </div>
  </section>

  <section>
    <h2>4. Built-In System Tools</h2>
    <div class="grid">
      <div class="box">
        <h3>ImagineOS Welcome &amp; Quick Setup</h3>
        <p>Switch or install your Default Web Browser, connect Tailscale VPN, toggle VM Host SSH Access, install Extra Media Codecs, or check Secure Boot status.</p>
      </div>
      <div class="box">
        <h3>Chameleon Installer, Updater &amp; TUI</h3>
        <p>Unified App Store, integrated System Updater, CVE Security Center, and Taskbar Notifier (<code>chameleon-tray</code>) for RPMs (atomic snapshots on Immutable), Flatpaks, AppImages, Nix &amp; Snaps — plus <code>chameleon-tui</code> in the terminal.</p>
      </div>
      <div class="box">
        <h3>System Settings (Cockpit) &amp; YaST</h3>
        <p>Accessible directly from both the Application Menu and <strong>KDE System Settings &rarr; System</strong> for storage, Btrfs snapshots, services, and advanced configuration.</p>
      </div>
    </div>
  </section>

  <footer>ImagineOS &middot; Built on openSUSE Slowroll &middot; https://imagineos.net</footer>
</div>
</body>
</html>
IMOS_GUIDE_EOF
cp -f "${OVERLAY_DIR}/usr/share/imagineos/docs/imagineos-guide.html" "${OVERLAY_DIR}/etc/skel/Documents/ImagineOS-Guide.html"

cat <<'IMOS_GUIDE_DESK_EOF' > "${OVERLAY_DIR}/usr/share/applications/imagineos-guide.desktop"
[Desktop Entry]
Type=Application
Name=ImagineOS Guide & imos Reference
GenericName=Offline Documentation
Comment=Offline guide for ImagineOS Rolling & Immutable, imos CLI, AppImages, and Secure Boot
Exec=xdg-open /usr/share/imagineos/docs/imagineos-guide.html
Icon=help-contents
Terminal=false
Categories=Documentation;System;Utility;
StartupNotify=true
IMOS_GUIDE_DESK_EOF

cat <<INNER_EOF > "${CAL_MOD}/shellprocess_post_install.conf"
---
dontChroot: false
timeout: 600
script:
    - "if [ -f /run/imagineos-install-opts.env ]; then . /run/imagineos-install-opts.env; [ \"\${INSTALL_NVIDIA:-0}\" = 1 ] && /usr/sbin/imagineos-install-nvidia.sh --in-installer || true; [ \"\${INSTALL_BROADCOM:-0}\" = 1 ] && /usr/sbin/imagineos-install-broadcom-wifi.sh --in-installer || true; [ \"\${INSTALL_CODECS:-0}\" = 1 ] && /usr/sbin/imagineos-install-codecs.sh --in-installer || true; fi"
    - "/usr/sbin/imagineos-hardware-tuning.sh || true"
    - "if [ -f /etc/imagineos-immutable-live ]; then /usr/sbin/imagineos-seal-immutable.sh || true; else sed -i 's/^SUSE_BTRFS_SNAPSHOT_BOOTING=.*/SUSE_BTRFS_SNAPSHOT_BOOTING=false/' /etc/default/grub 2>/dev/null || true; grub2-mkconfig -o /boot/grub2/grub.cfg || true; sed -i -E 's|[[:space:]]+rdinit=/vtoy/[^[:space:]]*||g; s|[[:space:]]+rdinit=vtoy/[^[:space:]]*||g' /boot/grub2/grub.cfg 2>/dev/null || true; /usr/sbin/imagineos-setup-secureboot.sh || true; fi"
    - "touch /.autorelabel"
INNER_EOF

cat <<'CAL_ROOT_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-calamares-launch"
#!/usr/bin/env bash
set -euo pipefail

# Runs as root via pkexec (allow_gui=true) so /etc/calamares/modules/unpackfs.conf is writable.
# KIWI-NG dracut-kiwi-live mounts the read-only ext4 rootfs at /run/overlay/rootfsbase.
UNPACK_CONF="/etc/calamares/modules/unpackfs.conf"
SRC_PATH="/run/overlay/rootfsbase"
SRC_FS="ext4"

if [[ -d /run/overlay/rootfsbase/usr ]]; then
    SRC_PATH="/run/overlay/rootfsbase"
    SRC_FS="ext4"
elif [[ -d /run/rootfsbase/usr ]]; then
    SRC_PATH="/run/rootfsbase"
    SRC_FS="ext4"
elif [[ -f /run/overlay/squashfs_container/LiveOS/rootfs.img ]]; then
    SRC_PATH="/run/overlay/squashfs_container/LiveOS/rootfs.img"
    SRC_FS="ext4"
elif [[ -f /run/overlay/live/LiveOS/squashfs.img ]]; then
    SRC_PATH="/run/overlay/live/LiveOS/squashfs.img"
    SRC_FS="squashfs"
elif [[ -f /run/initramfs/live/LiveOS/squashfs.img ]]; then
    SRC_PATH="/run/initramfs/live/LiveOS/squashfs.img"
    SRC_FS="squashfs"
fi

cat <<YAML > "$UNPACK_CONF"
---
unpack:
    - source: "${SRC_PATH}"
      sourcefs: "${SRC_FS}"
      destination: ""
YAML

# Pre-populate Calamares default hostname as imagineos-<last4mac> (e.g. imagineos-23bc), editable by user
USERS_CONF="/etc/calamares/modules/users.conf"
if [[ -f "$USERS_CONF" && -x /usr/sbin/imagineos-default-hostname.sh ]]; then
    DEFAULT_HOST="$(/usr/sbin/imagineos-default-hostname.sh --print 2>/dev/null || true)"
    if [[ "$DEFAULT_HOST" =~ ^imagineos-[0-9a-f]{4}$ ]]; then
        sed -i "s|^[[:space:]]*template:.*|    template: \"${DEFAULT_HOST}\"|" "$USERS_CONF" || true
    fi
fi

# Ensure root Qt6 GUI inherits ImagineOS Dark Purple palette (no white fallback!)
mkdir -p /root/.config
if [[ -f /etc/xdg/kdeglobals && ! -f /root/.config/kdeglobals ]]; then
    cp -f /etc/xdg/kdeglobals /root/.config/kdeglobals
fi
export XDG_CONFIG_HOME=/root/.config
export QT_QPA_PLATFORMTHEME=kde
# On KDE Plasma 6 Wayland/XWayland, root Qt6 GUIs run reliably via XWayland (DISPLAY preserved by allow_gui=true)
if [[ -n "${DISPLAY:-}" ]]; then
    export QT_QPA_PLATFORM=xcb
fi
export QT_AUTO_SCREEN_SCALE_FACTOR=1
if [[ -x /usr/bin/imagineos-install-options-gui && -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    /usr/bin/imagineos-install-options-gui || true
fi
exec /usr/bin/calamares "$@"
CAL_ROOT_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-calamares-launch"

cat <<'CAL_POL_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/actions/org.imagineos.calamares.policy"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>ImagineOS Project</vendor>
  <vendor_url>https://imagineos.net</vendor_url>
  <action id="org.imagineos.calamares.run">
    <description>Run ImagineOS Live Installer</description>
    <message>Authentication is required to launch the ImagineOS system installer.</message>
    <icon_name>distributor-logo</icon_name>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>yes</allow_inactive>
      <allow_active>yes</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/sbin/imagineos-calamares-launch</annotate>
    <annotate key="org.freedesktop.policykit.exec.allow_gui">true</annotate>
  </action>
</policyconfig>
CAL_POL_EOF

# Live-CD only rule (deleted on installed systems by shellprocess@cleanup_live & excluded from DVD tar)
cat <<'CAL_RULES_EOF' > "${OVERLAY_DIR}/usr/share/polkit-1/rules.d/48-imagineos-calamares-live.rules"
polkit.addRule(function(action, subject) {
    if (action.id == "org.imagineos.calamares.run" && subject.local) {
        return polkit.Result.YES;
    }
    return polkit.Result.NOT_HANDLED;
});
CAL_RULES_EOF

cat <<'LAUNCHER_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-installer"
#!/usr/bin/env bash
set -euo pipefail

# Grant root XWayland display access before pkexec launches Qt6 Calamares
if command -v xhost >/dev/null 2>&1; then
    xhost +si:localuser:root >/dev/null 2>&1 || true
fi

exec pkexec /usr/sbin/imagineos-calamares-launch "$@"
LAUNCHER_EOF
chmod +x "${OVERLAY_DIR}/usr/bin/imagineos-installer"

mkdir -p "${OVERLAY_DIR}/usr/share/applications"
cat <<INNER_EOF > "${OVERLAY_DIR}/usr/share/applications/imagineos-installer.desktop"
[Desktop Entry]
Type=Application
Version=1.0
Name=Install ${DISTRO_NAME}
GenericName=System Installer
Comment=Install ${DISTRO_NAME} ${DISTRO_VERSION} to your disk
Exec=/usr/bin/imagineos-installer
Icon=distributor-logo
Terminal=false
Categories=System;
StartupNotify=true
INNER_EOF

# ==============================================================================
# F. Package DVD inst-sys overlay & Post-Install Branding Archive
# ==============================================================================
echo "[*] Building DVD inst-sys overlay and post-install branding archive..."
mkdir -p "${INSTSYS_DIR}/usr/share/YaST2/theme/current/wizard" \
         "${INSTSYS_DIR}/usr/share/YaST2/theme/openSUSE/wizard" \
         "${INSTSYS_DIR}/usr/lib" \
         "${INSTSYS_DIR}/etc"

cp -a "${YAST_CURRENT}/." "${INSTSYS_DIR}/usr/share/YaST2/theme/current/wizard/"
cp -a "${YAST_OPENSUSE}/." "${INSTSYS_DIR}/usr/share/YaST2/theme/openSUSE/wizard/"
cp "${OVERLAY_DIR}/usr/lib/os-release" "${INSTSYS_DIR}/usr/lib/os-release"
ln -sfn ../usr/lib/os-release "${INSTSYS_DIR}/etc/os-release"



# ==============================================================================
# G. Custom DVD Initrd Plymouth Splash Theme (Eliminates green tribar & Slowroll text)
# ==============================================================================
echo "[*] Generating custom DVD early-boot Plymouth theme (${DISTRO_ID})..."
PLY_INITRD="${DVD_DIR}/initrd-plymouth"
PLY_THEME_DIR="${PLY_INITRD}/themes/${DISTRO_ID}"
rm -rf "$PLY_INITRD"
mkdir -p "$PLY_THEME_DIR" "${PLY_INITRD}/themes/details" "${PLY_INITRD}/themes/text"

# Convert hex BG_COLOR to normalized 0..1 RGB floats for Plymouth script.so
read -r BG_R BG_G BG_B < <(python3 - "$BG_COLOR" <<'PYCOLOR'
import sys
h = sys.argv[1].lstrip('#')
print(f"{int(h[0:2],16)/255:.4f} {int(h[2:4],16)/255:.4f} {int(h[4:6],16)/255:.4f}")
PYCOLOR
)

# Pre-render 3-frame animated ImagineOS lightbulb-galaxy logo + crisp title PNGs
LOGO_F0="${PROJECT_DIR}/assets/logo_frame0.png"
LOGO_F1="${PROJECT_DIR}/assets/logo_frame1.png"
LOGO_F2="${PROJECT_DIR}/assets/logo_frame2.png"

if [[ -n "$IM_CMD" && -f "$LOGO_F0" && -f "$LOGO_F1" && -f "$LOGO_F2" ]]; then
    "$IM_CMD" "$LOGO_F0" -resize 240x255 "PNG32:${PLY_THEME_DIR}/logo_0.png"
    "$IM_CMD" "$LOGO_F1" -resize 240x255 "PNG32:${PLY_THEME_DIR}/logo_1.png"
    "$IM_CMD" "$LOGO_F2" -resize 240x255 "PNG32:${PLY_THEME_DIR}/logo_2.png"
else
    cp "${GRUB_BOOT_DIR}/logo.png" "${PLY_THEME_DIR}/logo_0.png"
    cp "${GRUB_BOOT_DIR}/logo.png" "${PLY_THEME_DIR}/logo_1.png"
    cp "${GRUB_BOOT_DIR}/logo.png" "${PLY_THEME_DIR}/logo_2.png"
fi

if [[ -n "$IM_CMD" ]]; then
    "$IM_CMD" -size 720x120 "xc:${BG_COLOR}" \
        -fill "#c084fc" -gravity north -pointsize 36 -annotate +0+10 "${DISTRO_NAME}" \
        -fill "${TEXT_COLOR}" -gravity north -pointsize 17 -annotate +0+62 "${DISTRO_TAGLINE}" \
        -fill "${TEXT_COLOR}" -gravity north -pointsize 13 -annotate +0+94 "Initializing installer..." \
        "PNG32:${PLY_THEME_DIR}/title.png"
    "$IM_CMD" -size 460x8 "xc:${BTN_COLOR}" "PNG32:${PLY_THEME_DIR}/bar_bg.png"
    "$IM_CMD" -size 460x8 "xc:${ACCENT_COLOR}" "PNG32:${PLY_THEME_DIR}/bar_fg.png"
else
    generate_png "${PLY_THEME_DIR}/title.png" 460 60 "${BG_COLOR}"
    generate_png "${PLY_THEME_DIR}/bar_bg.png" 460 8 "${BTN_COLOR}"
    generate_png "${PLY_THEME_DIR}/bar_fg.png" 460 8 "${ACCENT_COLOR}"
fi

cat <<PLY_DESC_EOF > "${PLY_THEME_DIR}/${DISTRO_ID}.plymouth"
[Plymouth Theme]
Name=${DISTRO_NAME}
Description=${DISTRO_NAME} Animated Graphical Boot Splash
ModuleName=script

[script]
ImageDir=/usr/share/plymouth/themes/${DISTRO_ID}
ScriptFile=/usr/share/plymouth/themes/${DISTRO_ID}/${DISTRO_ID}.script
PLY_DESC_EOF

cat <<PLY_SCRIPT_EOF > "${PLY_THEME_DIR}/${DISTRO_ID}.script"
Window.SetBackgroundTopColor(${BG_R}, ${BG_G}, ${BG_B});
Window.SetBackgroundBottomColor(${BG_R}, ${BG_G}, ${BG_B});

logo0_img = Image("logo_0.png");
logo1_img = Image("logo_1.png");
logo2_img = Image("logo_2.png");

cx = Window.GetWidth() / 2;
cy = Window.GetHeight() / 2;

logo_x = cx - logo0_img.GetWidth() / 2;
logo_y = cy - logo0_img.GetHeight() / 2 - 58;

s0 = Sprite(logo0_img);
s0.SetPosition(logo_x, logo_y, 10);
s0.SetOpacity(1.0);

s1 = Sprite(logo1_img);
s1.SetPosition(logo_x, logo_y, 11);
s1.SetOpacity(0.0);

s2 = Sprite(logo2_img);
s2.SetPosition(logo_x, logo_y, 12);
s2.SetOpacity(0.0);

title_img = Image("title.png");
title_sprite = Sprite(title_img);
title_sprite.SetPosition(cx - title_img.GetWidth() / 2, logo_y + logo0_img.GetHeight() + 10, 15);

bar_bg_img = Image("bar_bg.png");
bar_bg_sprite = Sprite(bar_bg_img);
bar_x = cx - bar_bg_img.GetWidth() / 2;
bar_y = logo_y + logo0_img.GetHeight() + title_img.GetHeight() + 20;
bar_bg_sprite.SetPosition(bar_x, bar_y, 20);

bar_fg_img = Image("bar_fg.png");
bar_fg_sprite = Sprite();
bar_fg_sprite.SetPosition(bar_x, bar_y, 25);

// Smooth 50fps 3-frame breathing glow animation (frame0 -> frame1 -> frame2 -> frame1 -> frame0)
anim_tick = 0;
anim_cycle = 160;
fun refresh_callback() {
    anim_tick = (anim_tick + 1) % anim_cycle;
    half = anim_cycle / 2.0;
    if (anim_tick <= half) {
        phase = (anim_tick / half) * 2.0;
    } else {
        phase = ((anim_cycle - anim_tick) / half) * 2.0;
    }
    if (phase <= 1.0) {
        s1.SetOpacity(phase);
        s2.SetOpacity(0.0);
    } else {
        s1.SetOpacity(1.0);
        s2.SetOpacity(phase - 1.0);
    }
}
Plymouth.SetRefreshFunction(refresh_callback);

fun progress_callback(duration, progress) {
    if (progress < 0.05) progress = 0.05;
    if (progress > 1.0) progress = 1.0;
    w = Math.Int(bar_fg_img.GetWidth() * progress);
    if (w < 4) w = 4;
    scaled = bar_fg_img.Scale(w, bar_fg_img.GetHeight());
    bar_fg_sprite.SetImage(scaled);
}
Plymouth.SetBootProgressFunction(progress_callback);
progress_callback(0, 0.15);
PLY_SCRIPT_EOF

cat <<PLY_FB_EOF > "${PLY_INITRD}/themes/details/details.plymouth"
[Plymouth Theme]
Name=Details
Description=Verbose fallback theme
ModuleName=details
PLY_FB_EOF

cat <<PLY_TXT_EOF > "${PLY_INITRD}/themes/text/text.plymouth"
[Plymouth Theme]
Name=Text
Description=${DISTRO_NAME} Text Fallback
ModuleName=text
PLY_TXT_EOF

# Install ImagineOS graphical boot logo theme into OVERLAY_DIR (for installed OS & Live ISO!)
OS_PLY_DIR="${OVERLAY_DIR}/usr/share/plymouth/themes/${DISTRO_ID}"
mkdir -p "$OS_PLY_DIR" "${OVERLAY_DIR}/etc/plymouth" "${OVERLAY_DIR}/etc/dracut.conf.d"
cp -a "${PLY_THEME_DIR}/." "$OS_PLY_DIR/"
if [[ -n "$IM_CMD" ]]; then
    "$IM_CMD" -size 720x105 "xc:${BG_COLOR}" \
        -fill "#c084fc" -gravity north -pointsize 36 -annotate +0+12 "${DISTRO_NAME}" \
        -fill "${TEXT_COLOR}" -gravity north -pointsize 17 -annotate +0+64 "${DISTRO_TAGLINE}" \
        "PNG32:${OS_PLY_DIR}/title.png"
fi
cat <<OS_PLY_CONF > "${OVERLAY_DIR}/etc/plymouth/plymouthd.conf"
[Daemon]
Theme=${DISTRO_ID}
ShowDelay=0
DeviceTimeout=8
OS_PLY_CONF
cat <<OS_DRACUT_CONF > "${OVERLAY_DIR}/etc/dracut.conf.d/10-imagineos-plymouth.conf"
add_dracutmodules+=" plymouth "
add_drivers+=" simpledrm "
OS_DRACUT_CONF

# ==============================================================================
# ImagineOS Persistent Branding Vault, Reapply Guard & Native libzypp Commit Plugin
# Guarantees upstream openSUSE updates (openSUSE-release, cockpit-ws, yast2-theme,
# distribution-logos-openSUSE-*, wallpaper-branding-openSUSE, etc.) NEVER revert
# ImagineOS branding back to openSUSE!
# ==============================================================================
BRAND_VAULT="${OVERLAY_DIR}/usr/share/imagineos/branding"
mkdir -p "${BRAND_VAULT}/cockpit" "${BRAND_VAULT}/sddm" "${BRAND_VAULT}/yast2" "${BRAND_VAULT}/hicolor"

cp -f "${OVERLAY_DIR}/usr/lib/os-release" "${BRAND_VAULT}/os-release"
cp -f "${OVERLAY_DIR}/etc/SUSE-brand" "${BRAND_VAULT}/SUSE-brand"
cp -f "${OVERLAY_DIR}/etc/issue" "${BRAND_VAULT}/issue"
cp -f "${OVERLAY_DIR}/etc/products.d/${DISTRO_ID}.prod" "${BRAND_VAULT}/${DISTRO_ID}.prod"
cp -f "${OVERLAY_DIR}/etc/xdg/kcm-about-distrorc" "${BRAND_VAULT}/kcm-about-distrorc"
cp -f "${OVERLAY_DIR}/etc/plymouth/plymouthd.conf" "${BRAND_VAULT}/plymouthd.conf"
cp -f "${OVERLAY_DIR}/etc/sddm.conf.d/zz-99-imagineos.conf" "${BRAND_VAULT}/sddm/zz-99-imagineos.conf"
cp -f "${OVERLAY_DIR}/etc/xdg/kscreenlockerrc" "${BRAND_VAULT}/kscreenlockerrc"
cp -f "${OVERLAY_DIR}/etc/xdg/ksplashrc" "${BRAND_VAULT}/ksplashrc"
mkdir -p "${BRAND_VAULT}/gtk-3.0" "${BRAND_VAULT}/gtk-4.0"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/settings.ini" "${BRAND_VAULT}/gtk-3.0/settings.ini"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-3.0/gtk.css" "${BRAND_VAULT}/gtk-3.0/gtk.css"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/settings.ini" "${BRAND_VAULT}/gtk-4.0/settings.ini"
cp -f "${OVERLAY_DIR}/etc/skel/.config/gtk-4.0/gtk.css" "${BRAND_VAULT}/gtk-4.0/gtk.css"
cp -f "${OVERLAY_DIR}/usr/share/sddm/themes/breeze/theme.conf.user" "${BRAND_VAULT}/sddm/theme.conf.user"
cp -f "${GRUB_BOOT_DIR}/logo.png" "${BRAND_VAULT}/logo.png"
[[ -f "$WALLPAPER_OUT" ]] && cp -f "$WALLPAPER_OUT" "${BRAND_VAULT}/wallpaper.png"
[[ -f "${YAST_CURRENT}/style.qss" ]] && cp -f "${YAST_CURRENT}/style.qss" "${BRAND_VAULT}/yast2/style.qss"
[[ -f "${YAST_CURRENT}/logo.png" ]] && cp -f "${YAST_CURRENT}/logo.png" "${BRAND_VAULT}/yast2/logo.png"
cp -f "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/branding.css" "${BRAND_VAULT}/cockpit/branding.css" 2>/dev/null || true
cp -f "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/css-overrides.css" "${BRAND_VAULT}/cockpit/css-overrides.css" 2>/dev/null || true
cp -f "${OVERLAY_DIR}/usr/share/cockpit/branding/${DISTRO_ID}/logo.png" "${BRAND_VAULT}/cockpit/logo.png" 2>/dev/null || true

for sz in 16 22 24 32 48 64 96 128 256; do
    if [[ -f "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png" ]]; then
        cp -f "${OVERLAY_DIR}/usr/share/icons/hicolor/${sz}x${sz}/apps/imagineos-start.png" "${BRAND_VAULT}/hicolor/${sz}.png"
    fi
done

cat <<GRUB_VAULT_EOF > "${BRAND_VAULT}/grub.env"
IMAGINEOS_DISTRO_NAME="${DISTRO_NAME}"
IMAGINEOS_DISTRO_ID="${DISTRO_ID}"
IMAGINEOS_DISTRO_VERSION="${DISTRO_VERSION}"
IMAGINEOS_GRUB_DISTRIBUTOR="${DISTRO_NAME} ${DISTRO_VERSION}"
IMAGINEOS_GRUB_THEME="/boot/grub2/themes/${DISTRO_ID}/theme.txt"
GRUB_VAULT_EOF

cat <<'REAPPLY_BRAND_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-reapply-branding.sh"
#!/usr/bin/env bash
# Idempotent, sub-second ImagineOS branding guard.
# Restores ImagineOS identity, logos, wallpapers, SDDM, Plymouth, GRUB, YaST2, Cockpit, and Euro-Office
# whenever upstream openSUSE/third-party packages update.
set -uo pipefail

VAULT="/usr/share/imagineos/branding"
[[ -d "$VAULT" ]] || exit 0
# On Immutable systems at runtime, /usr is read-only (RPM %post & libzypp commit plugin run inside the writable snapshot chroot)
if [[ ! -w /usr ]]; then
    exit 0
fi
[[ -f "${VAULT}/grub.env" ]] && source "${VAULT}/grub.env"
DISTRO_ID="${IMAGINEOS_DISTRO_ID:-imagineos}"
IS_IMMUTABLE_BRAND=0
if [[ -f /etc/imagineos-immutable ]]; then
    IS_IMMUTABLE_BRAND=1
    if [[ -n "${IMAGINEOS_GRUB_DISTRIBUTOR:-}" && "${IMAGINEOS_GRUB_DISTRIBUTOR}" != *"Immutable"* ]]; then
        IMAGINEOS_GRUB_DISTRIBUTOR="${IMAGINEOS_GRUB_DISTRIBUTOR/ImagineOS /ImagineOS Immutable }"
    fi
fi

# 1. OS Identity (openSUSE-release overwrites /usr/lib/os-release on Slowroll snapshots)
if [[ -f "${VAULT}/os-release" ]]; then
    install -Dm644 "${VAULT}/os-release" /usr/lib/os-release
    if [[ "$IS_IMMUTABLE_BRAND" -eq 1 ]]; then
        sed -i 's/^PRETTY_NAME="ImagineOS \([^I]\)/PRETTY_NAME="ImagineOS Immutable \1/' /usr/lib/os-release 2>/dev/null || true
    fi
    ln -sfn ../usr/lib/os-release /etc/os-release
fi
[[ -f "${VAULT}/SUSE-brand" ]] && install -Dm644 "${VAULT}/SUSE-brand" /etc/SUSE-brand
if [[ -f "${VAULT}/issue" ]]; then
    install -Dm644 "${VAULT}/issue" /etc/issue
    install -Dm644 "${VAULT}/issue" /etc/issue.net
fi
if [[ -f "${VAULT}/${DISTRO_ID}.prod" ]]; then
    install -Dm644 "${VAULT}/${DISTRO_ID}.prod" "/etc/products.d/${DISTRO_ID}.prod"
    ln -sfn "${DISTRO_ID}.prod" /etc/products.d/baseproduct
fi
if [[ -f "${VAULT}/kcm-about-distrorc" ]]; then
    install -Dm644 "${VAULT}/kcm-about-distrorc" /etc/xdg/kcm-about-distrorc
    if [[ "$IS_IMMUTABLE_BRAND" -eq 1 ]]; then
        sed -i 's/^Name=ImagineOS$/Name=ImagineOS Immutable/' /etc/xdg/kcm-about-distrorc 2>/dev/null || true
    fi
fi

# 2. Distributor & Start Icons (distribution-logos-openSUSE-* overwrites these)
if [[ -f "${VAULT}/logo.png" ]]; then
    mkdir -p /usr/share/pixmaps
    for icon_name in imagineos-start distributor-logo opensuse-logo suse-logo start-here-branding; do
        cp -f "${VAULT}/logo.png" "/usr/share/pixmaps/${icon_name}.png" 2>/dev/null || true
    done
fi
for sz in 16 22 24 32 48 64 96 128 256; do
    src_ic="${VAULT}/hicolor/${sz}.png"
    [[ -f "$src_ic" ]] || continue
    dst_dir="/usr/share/icons/hicolor/${sz}x${sz}/apps"
    mkdir -p "$dst_dir"
    for icon_name in imagineos-start distributor-logo opensuse-logo suse-logo start-here-branding; do
        cp -f "$src_ic" "${dst_dir}/${icon_name}.png" 2>/dev/null || true
    done
done

# 2b. Breeze-Dark start-here-branding menu icons
for sz in 64 48 32; do
    src_ic="${VAULT}/hicolor/${sz}.png"
    [[ -f "$src_ic" ]] || continue
    install -Dm644 "$src_ic" "/usr/share/icons/breeze-dark/places/${sz}/start-here-branding.png" 2>/dev/null || true
done

# 3. Wallpapers (wallpaper-branding-openSUSE ships default.png, default-dark.png, 1920x1200.png, openSUSEtumbleweed.png!)
if [[ -f "${VAULT}/wallpaper.png" ]]; then
    install -Dm644 "${VAULT}/wallpaper.png" "/usr/share/wallpapers/${DISTRO_ID}/contents/images/1920x1080.png"
    install -Dm644 "${VAULT}/wallpaper.png" "/usr/share/wallpapers/${DISTRO_ID}/contents/images_dark/1920x1080.png"
    install -Dm644 "${VAULT}/wallpaper.png" /usr/share/wallpapers/default.png
    install -Dm644 "${VAULT}/wallpaper.png" /usr/share/wallpapers/openSUSEtumbleweed.png
    for wp_name in 1920x1080.png 1920x1200.png default.png default-dark.png; do
        install -Dm644 "${VAULT}/wallpaper.png" "/usr/share/wallpapers/openSUSEdefault/contents/images/${wp_name}"
        install -Dm644 "${VAULT}/wallpaper.png" "/usr/share/wallpapers/openSUSEdefault/contents/images_dark/${wp_name}"
    done
    install -Dm644 "${VAULT}/wallpaper.png" /usr/share/wallpapers/openSUSEdefault/screenshot.png
    # Replace any other image file dropped inside openSUSEdefault/contents/images* by upstream updates
    for extra_wp in /usr/share/wallpapers/openSUSEdefault/contents/images/* /usr/share/wallpapers/openSUSEdefault/contents/images_dark/*; do
        [[ -f "$extra_wp" ]] && cp -f "${VAULT}/wallpaper.png" "$extra_wp" 2>/dev/null || true
    done
fi

# 3b. KDE Lockscreen (kscreenlockerrc) & KDE Splash (ksplashrc) — system defaults + sanitize openSUSE paths in user configs
if [[ -f "${VAULT}/kscreenlockerrc" ]]; then
    install -Dm644 "${VAULT}/kscreenlockerrc" /etc/xdg/kscreenlockerrc
    install -Dm644 "${VAULT}/kscreenlockerrc" /etc/skel/.config/kscreenlockerrc
    for uhome in /home/*; do
        [[ -d "$uhome" ]] || continue
        u_owner="$(stat -c '%u:%g' "$uhome" 2>/dev/null || true)"
        uksl="${uhome}/.config/kscreenlockerrc"
        if [[ ! -f "$uksl" ]] || grep -qiE "(openSUSE|default\.png)" "$uksl" 2>/dev/null; then
            mkdir -p "${uhome}/.config"
            cp -f "${VAULT}/kscreenlockerrc" "$uksl"
            [[ -n "$u_owner" ]] && chown "$u_owner" "$uksl" 2>/dev/null || true
        fi
    done
fi
if [[ -f "${VAULT}/ksplashrc" ]]; then
    install -Dm644 "${VAULT}/ksplashrc" /etc/xdg/ksplashrc
    install -Dm644 "${VAULT}/ksplashrc" /etc/skel/.config/ksplashrc
fi

# 4. Plymouth Boot Splash
[[ -f "${VAULT}/plymouthd.conf" ]] && install -Dm644 "${VAULT}/plymouthd.conf" /etc/plymouth/plymouthd.conf
if [[ -f "${VAULT}/logo.png" && -d /usr/share/plymouth/themes/spinner ]]; then
    cp -f "${VAULT}/logo.png" /usr/share/plymouth/themes/spinner/watermark.png 2>/dev/null || true
    cp -f "${VAULT}/logo.png" /usr/share/plymouth/themes/spinner/bgrt-fallback.png 2>/dev/null || true
fi

# 5. SDDM Login Screen (zz-99-imagineos.conf sorts AFTER kde_settings.conf & 20-breeze-openSUSE.conf!)
if [[ -f "${VAULT}/sddm/zz-99-imagineos.conf" ]]; then
    rm -f /etc/sddm.conf.d/10-imagineos.conf /etc/sddm.conf.d/99-imagineos.conf
    install -Dm644 "${VAULT}/sddm/zz-99-imagineos.conf" /etc/sddm.conf.d/zz-99-imagineos.conf
fi
if [[ -f /etc/sddm.conf.d/kde_settings.conf ]]; then
    sed -i 's/^Current=breeze-openSUSE$/Current=breeze/' /etc/sddm.conf.d/kde_settings.conf 2>/dev/null || true
fi
if [[ -f "${VAULT}/sddm/theme.conf.user" ]]; then
    for sddm_theme in breeze breeze-openSUSE; do
        [[ -d "/usr/share/sddm/themes/${sddm_theme}" ]] || continue
        install -Dm644 "${VAULT}/sddm/theme.conf.user" "/usr/share/sddm/themes/${sddm_theme}/theme.conf.user"
    done
fi
# Neutralize openSUSE gecko logo inside breeze-openSUSE if that legacy theme exists on an upgraded system
if [[ -d /usr/share/sddm/themes/breeze-openSUSE ]]; then
    rm -f /usr/share/sddm/themes/breeze-openSUSE/default-logo.svg 2>/dev/null || true
    [[ -f "${VAULT}/wallpaper.png" ]] && cp -f "${VAULT}/wallpaper.png" /usr/share/sddm/themes/breeze-openSUSE/preview.png 2>/dev/null || true
fi

# 6. GRUB2 Branding in /etc/default/grub + auto-refresh /boot/grub2/grub.cfg when build number changes!
if [[ -f /etc/default/grub ]]; then
    if [[ -n "${IMAGINEOS_GRUB_DISTRIBUTOR:-}" ]]; then
        if grep -q '^GRUB_DISTRIBUTOR=' /etc/default/grub; then
            sed -i "s|^GRUB_DISTRIBUTOR=.*|GRUB_DISTRIBUTOR=\"${IMAGINEOS_GRUB_DISTRIBUTOR}\"|" /etc/default/grub
        else
            echo "GRUB_DISTRIBUTOR=\"${IMAGINEOS_GRUB_DISTRIBUTOR}\"" >> /etc/default/grub
        fi
    fi
    if [[ -n "${IMAGINEOS_GRUB_THEME:-}" && -f "${IMAGINEOS_GRUB_THEME}" ]]; then
        if grep -q '^GRUB_THEME=' /etc/default/grub; then
            sed -i "s|^GRUB_THEME=.*|GRUB_THEME=\"${IMAGINEOS_GRUB_THEME}\"|" /etc/default/grub
        else
            echo "GRUB_THEME=\"${IMAGINEOS_GRUB_THEME}\"" >> /etc/default/grub
        fi
    fi
    # Keep the GRUB graphical theme banner header in sync with the updated build version too
    if [[ -n "${IMAGINEOS_GRUB_DISTRIBUTOR:-}" && -n "${IMAGINEOS_GRUB_THEME:-}" && -f "${IMAGINEOS_GRUB_THEME}" ]]; then
        sed -i "s|text = \"${IMAGINEOS_DISTRO_NAME:-ImagineOS} [^\"]*\"|text = \"${IMAGINEOS_GRUB_DISTRIBUTOR}\"|g" "${IMAGINEOS_GRUB_THEME}" 2>/dev/null || true
    fi
    # On a booted installed system (never Live CD or chroot), regenerate grub.cfg whenever the build version changes
    if [[ -n "${IMAGINEOS_GRUB_DISTRIBUTOR:-}" \
          && -d /run/systemd/system \
          && ! -d /run/overlay/rootfsbase \
          && ! -d /run/rootfsbase \
          && -f /boot/grub2/grub.cfg ]] \
          && command -v grub2-mkconfig >/dev/null 2>&1; then
        if ! grep -qF "${IMAGINEOS_GRUB_DISTRIBUTOR}" /boot/grub2/grub.cfg 2>/dev/null; then
            echo "[ImagineOS] Updating GRUB boot menu to ${IMAGINEOS_GRUB_DISTRIBUTOR}..."
            if flock -w 120 /run/imagineos-grub.lock grub2-mkconfig -o /boot/grub2/grub.cfg >/dev/null 2>&1; then
                if command -v restorecon >/dev/null 2>&1 && selinuxenabled 2>/dev/null; then
                    restorecon -F /boot/grub2/grub.cfg >/dev/null 2>&1 || true
                fi
            fi
        fi
    fi
fi

# 7. YaST2 Theme (yast2-theme / yast2-qt-branding-openSUSE overwrite these & ship openSUSE logo.svg)
if [[ -f "${VAULT}/yast2/style.qss" ]]; then
    for ydir in /usr/share/YaST2/theme/current/wizard /usr/share/YaST2/theme/openSUSE/wizard; do
        [[ -d "$ydir" ]] || continue
        cp -f "${VAULT}/yast2/style.qss" "${ydir}/style.qss" 2>/dev/null || true
        [[ -f "${VAULT}/yast2/logo.png" ]] && cp -f "${VAULT}/yast2/logo.png" "${ydir}/logo.png" 2>/dev/null || true
        rm -f "${ydir}/logo.svg" 2>/dev/null || true
    done
fi
# Hide YaST Network Settings module (networking is managed by NetworkManager; RPM kept for yast2-installation compatibility)
if [[ -f /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop ]]; then
    grep -q '^NoDisplay=' /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop         && sed -i 's/^NoDisplay=.*/NoDisplay=true/' /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop         || echo 'NoDisplay=true' >> /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop
    grep -q '^Hidden=' /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop         && sed -i 's/^Hidden=.*/Hidden=true/' /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop         || echo 'Hidden=true' >> /usr/share/applications/YaST2/org.opensuse.yast.LAN.desktop
fi

# 8. Cockpit Web Console (cockpit-ws overwrites opensuse/suse/default on updates)
if [[ -f "${VAULT}/cockpit/branding.css" ]]; then
    for bdir in "/usr/share/cockpit/branding/${DISTRO_ID}" /usr/share/cockpit/branding/opensuse /usr/share/cockpit/branding/suse /usr/share/cockpit/branding/default; do
        [[ -d "$bdir" ]] || continue
        cp -f "${VAULT}/cockpit/branding.css" "${bdir}/branding.css" 2>/dev/null || true
        [[ -f "${VAULT}/cockpit/css-overrides.css" ]] && cp -f "${VAULT}/cockpit/css-overrides.css" "${bdir}/css-overrides.css" 2>/dev/null || true
        [[ -f "${VAULT}/cockpit/logo.png" ]] && cp -f "${VAULT}/cockpit/logo.png" "${bdir}/logo.png" 2>/dev/null || true
    done
fi

# 8b. GTK3 & GTK4/Libadwaita Purple Dark Theme (GNOME Disks, Baobab, Flatpaks, etc.)
if [[ -f "${VAULT}/gtk-3.0/gtk.css" && -f "${VAULT}/gtk-4.0/gtk.css" ]]; then
    for gver in gtk-3.0 gtk-4.0; do
        install -Dm644 "${VAULT}/${gver}/settings.ini" "/etc/xdg/${gver}/settings.ini"
        install -Dm644 "${VAULT}/${gver}/gtk.css" "/etc/xdg/${gver}/gtk.css"
        install -Dm644 "${VAULT}/${gver}/settings.ini" "/etc/skel/.config/${gver}/settings.ini"
        install -Dm644 "${VAULT}/${gver}/gtk.css" "/etc/skel/.config/${gver}/gtk.css"
    done
    for uhome in /home/*; do
        [[ -d "$uhome" ]] || continue
        u_owner="$(stat -c '%u:%g' "$uhome" 2>/dev/null || true)"
        for gver in gtk-3.0 gtk-4.0; do
            mkdir -p "${uhome}/.config/${gver}"
            cp -f "${VAULT}/${gver}/settings.ini" "${uhome}/.config/${gver}/settings.ini" 2>/dev/null || true
            cp -f "${VAULT}/${gver}/gtk.css" "${uhome}/.config/${gver}/gtk.css" 2>/dev/null || true
            [[ -n "$u_owner" ]] && chown -R "$u_owner" "${uhome}/.config/${gver}" 2>/dev/null || true
        done
    done
    # Grant Flatpaks (Bazaar, Gear Lever, etc.) read access to gtk-4.0/gtk-3.0 CSS without forcing GTK_THEME over libadwaita
    if command -v flatpak >/dev/null 2>&1; then
        flatpak override --system --filesystem=xdg-config/gtk-4.0:ro --filesystem=xdg-config/gtk-3.0:ro --unset-env=GTK_THEME >/dev/null 2>&1 || true
    fi
fi

# 8b. Remove stale offline DVD/USB/Ventoy installation media .repo files if present
for _rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$_rf" ]] || continue
    if grep -qiE '^\s*baseurl\s*=\s*(cd|dvd|hd|iso):|dm-name-ventoy|imagineos-local' "$_rf" 2>/dev/null; then
        rm -f "$_rf" 2>/dev/null || true
    fi
done

# 9. Euro-Office Purple Dark Theme
if [[ -x /usr/sbin/imagineos-theme-euro-office.sh ]]; then
    /usr/sbin/imagineos-theme-euro-office.sh >/dev/null 2>&1 || true
fi

# Restore SELinux labels if enabled (fast, targeted)
# Ensure YaST appears cleanly under KDE Plasma 6 System Settings -> System (fixes upstream trailing space & description)
if [ -x /sbin/yast2 ] || [ -x /usr/sbin/yast2 ]; then
    mkdir -p /usr/share/plasma/systemsettings/externalmodules
    cat <<'YAST_KCM_EOF' > /usr/share/plasma/systemsettings/externalmodules/YaST-systemsettings.desktop
[Desktop Entry]
Type=Service
Name=YaST
GenericName=Administrator Settings
Comment=Manage system-wide administration settings
Icon=yast-control-center
Exec=/usr/bin/xdg-su -c /sbin/yast2
X-KDE-System-Settings-Parent-Category=system-administration
X-KDE-ServiceTypes=SystemSettingsExternalApp
X-KDE-Weight=90
YAST_KCM_EOF
    chmod 644 /usr/share/plasma/systemsettings/externalmodules/YaST-systemsettings.desktop 2>/dev/null || true
fi

# Ensure global zshrc also invokes /etc/zsh.zshrc.local if zsh is installed
if [ -f /etc/zshrc ] && ! grep -qE 'zsh\.zshrc\.local|imagineos-fastfetch' /etc/zshrc 2>/dev/null; then
    printf '\n# ImagineOS global interactive fastfetch startup\n[ -f /etc/zsh.zshrc.local ] && . /etc/zsh.zshrc.local\n' >> /etc/zshrc 2>/dev/null || true
fi
# Ensure XDG fastfetch default config stays synced to /etc/fastfetch/config.jsonc
if [ -f /etc/fastfetch/config.jsonc ]; then
    mkdir -p /etc/xdg/fastfetch 2>/dev/null || true
    cp -f /etc/fastfetch/config.jsonc /etc/xdg/fastfetch/config.jsonc 2>/dev/null || true
fi

if command -v restorecon >/dev/null 2>&1 && selinuxenabled 2>/dev/null; then
    restorecon -F /usr/lib/os-release /etc/os-release /etc/default/grub /etc/plymouth/plymouthd.conf /etc/sddm.conf.d/zz-99-imagineos.conf /etc/xdg/kscreenlockerrc /etc/fastfetch/config.jsonc /etc/fastfetch/imagineos-logo.txt /etc/xdg/fastfetch/config.jsonc >/dev/null 2>&1 || true
fi
exit 0
REAPPLY_BRAND_EOF
chmod +x "${OVERLAY_DIR}/usr/sbin/imagineos-reapply-branding.sh"

# Native libzypp commit plugin: fires automatically at the end of EVERY zypper / Myrlyn / System Updater transaction!
mkdir -p "${OVERLAY_DIR}/usr/lib/zypp/plugins/commit"
cat <<'ZYPP_PLUGIN_EOF' > "${OVERLAY_DIR}/usr/lib/zypp/plugins/commit/imagineos-branding-guard"
#!/usr/bin/env python3
"""Native libzypp commit plugin that re-applies ImagineOS branding after every package transaction."""
import os
import subprocess
import sys


def respond(header: str) -> None:
    sys.stdout.buffer.write(f"{header}\n\n\x00".encode("ascii"))
    sys.stdout.buffer.flush()


def main() -> int:
    stdin = sys.stdin.buffer
    buf = bytearray()
    while True:
        chunk = stdin.read(1)
        if not chunk:
            break
        if chunk != b"\x00":
            buf.extend(chunk)
            continue
        frame = buf.decode("utf-8", errors="replace")
        buf.clear()
        cmd = frame.splitlines()[0].strip().split()[0] if frame.strip() else ""
        if cmd == "COMMITEND":
            guard = "/usr/sbin/imagineos-reapply-branding.sh"
            if os.path.isfile(guard) and os.access(guard, os.X_OK):
                try:
                    subprocess.run([guard], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                except Exception:
                    pass
            respond("ACK")
        elif cmd == "_DISCONNECT":
            respond("ACK")
            break
        else:
            respond("_ENOMETHOD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
ZYPP_PLUGIN_EOF
chmod +x "${OVERLAY_DIR}/usr/lib/zypp/plugins/commit/imagineos-branding-guard"

# ==============================================================================
# ImagineOS Cosmic Lightbulb ASCII Fastfetch Logo, Global Default Config & Universal Console/TTY Autoload
# ==============================================================================
mkdir -p "${OVERLAY_DIR}/etc/fastfetch" \
         "${OVERLAY_DIR}/etc/xdg/fastfetch" \
         "${OVERLAY_DIR}/etc/profile.d" \
         "${OVERLAY_DIR}/etc/fish/conf.d" \
         "${OVERLAY_DIR}/etc/skel/.config/fish" \
         "${OVERLAY_DIR}/etc/xdg/autostart"

cat <<'FASTFETCH_LOGO_EOF' > "${OVERLAY_DIR}/etc/fastfetch/imagineos-logo.txt"
                $1@@@@@@@@%_$2           +$1
            $1_@%"$3     .   $1"%@_$2       .+|+.  $3.$1
          $1_@%' $4..--===--..$1 `%@_      $2'|'   $3+$1
         $1@"  $4%#*****%%%#$3.  $1"@,       $2'   $1/^\
       $1_@' $4."$2.%@@@@@@@@%%@%$4, :%. $1`@,   $1/ o \
     $3*$1 @'  $2/%%%%@@$3*$2%@@@%%;  $4%  $1'@  $1/-| |-\
       $1@  $4%%#$2,@@@@@$3 .:. $2@@@@% $4##  $1@ $1./'  /'
       $1@ $4:%# $2%@@@@$3::   ::$2#@%%'$4.%#.$1  ./%`
   $4.+$1  '@  $4@, $2%@%$3,$2%@%%$3*:$2@@$4#%#% $5.%"`   $3+$1
$4-+|+- $1_:@, $4`% $2. $4%%%,$2`@@@@@%%'$4.%" $1,@' $3-+|+-
   $4'$1 $3*$1 .@'  $1`@, $3:.  $4"%%%%%,$2-_$4*"" $1_@"   $3'$1
      $1@'  $3+$1  $4'%%    $3*   $5=*%%"$1   @%    $3*
      $1%x.$3-+- $1.-=*=@%%=m.$2  .  $1@`   $3+
       $1.#=====^*  @   $3.$1 @   @'   $3.+|+.
         $4+$1       $1@`     @' ,@`    $3'|'
       $4-+|+-     $1@:    .@  @`      $3'
         $4'        $1"&ms="`
                 $1msms#%#%@"
                $1@*msmmsss%#@
                 $1sssss##*`
                $1@_-m@@@@
                  $1'"=='
FASTFETCH_LOGO_EOF
chmod 0644 "${OVERLAY_DIR}/etc/fastfetch/imagineos-logo.txt"

cat <<'FASTFETCH_CFG_EOF' > "${OVERLAY_DIR}/etc/fastfetch/config.jsonc"
{
  "$schema": "https://github.com/fastfetch-cli/fastfetch/raw/dev/doc/json_schema.json",
  "logo": {
    "type": "file",
    "source": "/etc/fastfetch/imagineos-logo.txt",
    "color": {
      "1": "bright_cyan",
      "2": "magenta",
      "3": "bright_yellow",
      "4": "cyan",
      "5": "bright_magenta"
    },
    "padding": {
      "top": 1,
      "left": 2,
      "right": 4
    }
  },
  "display": {
    "separator": ": ",
    "color": {
      "keys": "bright_cyan",
      "title": "bright_cyan"
    }
  },
  "modules": [
    "title",
    "separator",
    "os",
    "host",
    "kernel",
    "uptime",
    "packages",
    "shell",
    "display",
    "de",
    "wm",
    "terminal",
    "cpu",
    "gpu",
    "memory",
    {
      "type": "disk",
      "folders": "/"
    },
    "localip",
    "break",
    "colors"
  ]
}
FASTFETCH_CFG_EOF
chmod 0644 "${OVERLAY_DIR}/etc/fastfetch/config.jsonc"
cp -f "${OVERLAY_DIR}/etc/fastfetch/config.jsonc" "${OVERLAY_DIR}/etc/xdg/fastfetch/config.jsonc"
chmod 0644 "${OVERLAY_DIR}/etc/xdg/fastfetch/config.jsonc"

# Universal interactive console & TTY startup: runs fastfetch once per interactive shell/TTY regardless of user profile
cat <<'FF_PROFILED_EOF' > "${OVERLAY_DIR}/etc/profile.d/imagineos-fastfetch.sh"
# ImagineOS interactive terminal & TTY welcome banner (fastfetch)
# Set NO_FASTFETCH=1 in your shell environment to opt out.
case "$-" in
    *i*)
        if [ -t 0 ] && [ -t 1 ] && [ -z "${NO_FASTFETCH:-}" ] \
           && [ "${IMAGINEOS_FF_PID:-}" != "$$" ] \
           && [ -z "${VSCODE_INJECTION:-}" ] && [ "${TERM:-dumb}" != "dumb" ]; then
            IMAGINEOS_FF_PID="$$"
            if command -v fastfetch >/dev/null 2>&1; then
                fastfetch --config /etc/fastfetch/config.jsonc 2>/dev/null || fastfetch
            elif command -v neofetch >/dev/null 2>&1; then
                neofetch
            fi
        fi
        ;;
esac
FF_PROFILED_EOF
chmod 0644 "${OVERLAY_DIR}/etc/profile.d/imagineos-fastfetch.sh"

cat <<'FF_PROFILED_CSH_EOF' > "${OVERLAY_DIR}/etc/profile.d/imagineos-fastfetch.csh"
# ImagineOS interactive csh/tcsh welcome banner (fastfetch)
if ( $?prompt && ! $?NO_FASTFETCH && ! $?IMAGINEOS_FF_SHOWN && ! $?VSCODE_INJECTION ) then
    if ( -t 1 ) then
        set IMAGINEOS_FF_SHOWN=1
        which fastfetch >& /dev/null
        if ( $status == 0 ) then
            fastfetch --config /etc/fastfetch/config.jsonc
        endif
    endif
endif
FF_PROFILED_CSH_EOF
chmod 0644 "${OVERLAY_DIR}/etc/profile.d/imagineos-fastfetch.csh"

# System-wide interactive non-login hooks (openSUSE /etc/bash.bashrc sources these for ALL users & TTYs)
cat <<'BASH_LOCAL_EOF' > "${OVERLAY_DIR}/etc/bash.bashrc.local"
# ImagineOS global interactive bash startup (all users & TTYs)
[ -f /etc/profile.d/imagineos-fastfetch.sh ] && . /etc/profile.d/imagineos-fastfetch.sh
BASH_LOCAL_EOF
chmod 0644 "${OVERLAY_DIR}/etc/bash.bashrc.local"

cp -f "${OVERLAY_DIR}/etc/bash.bashrc.local" "${OVERLAY_DIR}/etc/ksh.kshrc.local"
cp -f "${OVERLAY_DIR}/etc/bash.bashrc.local" "${OVERLAY_DIR}/etc/ash.ashrc.local"

cat <<'ZSH_LOCAL_EOF' > "${OVERLAY_DIR}/etc/zsh.zshrc.local"
# ImagineOS global interactive zsh startup (all users & TTYs)
if [[ -o interactive && -t 0 && -t 1 && -z "${NO_FASTFETCH:-}" && "${IMAGINEOS_FF_PID:-}" != "$$" && -z "${VSCODE_INJECTION:-}" && "${TERM:-dumb}" != "dumb" ]]; then
    IMAGINEOS_FF_PID="$$"
    if command -v fastfetch >/dev/null 2>&1; then
        fastfetch --config /etc/fastfetch/config.jsonc 2>/dev/null || fastfetch
    elif command -v neofetch >/dev/null 2>&1; then
        neofetch
    fi
fi
ZSH_LOCAL_EOF
chmod 0644 "${OVERLAY_DIR}/etc/zsh.zshrc.local"

cat <<'FISH_CONFD_EOF' > "${OVERLAY_DIR}/etc/fish/conf.d/99-imagineos-fastfetch.fish"
# ImagineOS global interactive fish startup (all users & TTYs)
if status is-interactive; and test -t 0; and test -t 1; and not set -q NO_FASTFETCH; and not set -q VSCODE_INJECTION; and test "$TERM" != "dumb"
    if not set -q IMAGINEOS_FF_PID; or test "$IMAGINEOS_FF_PID" != "$fish_pid"
        set -g IMAGINEOS_FF_PID $fish_pid
        if type -q fastfetch
            fastfetch --config /etc/fastfetch/config.jsonc 2>/dev/null; or fastfetch
        else if type -q neofetch
            neofetch
        end
    end
end
FISH_CONFD_EOF
chmod 0644 "${OVERLAY_DIR}/etc/fish/conf.d/99-imagineos-fastfetch.fish"

cat <<'SKEL_BASHRC_EOF' > "${OVERLAY_DIR}/etc/skel/.bashrc"
# ImagineOS default ~/.bashrc
[[ $- != *i* ]] && return
[ -f /etc/profile.d/imagineos-fastfetch.sh ] && . /etc/profile.d/imagineos-fastfetch.sh
SKEL_BASHRC_EOF

cat <<'SKEL_ZSHRC_EOF' > "${OVERLAY_DIR}/etc/skel/.zshrc"
# ImagineOS default ~/.zshrc
[[ -o interactive ]] || return
[ -f /etc/zsh.zshrc.local ] && . /etc/zsh.zshrc.local
SKEL_ZSHRC_EOF

cat <<'SKEL_FISH_EOF' > "${OVERLAY_DIR}/etc/skel/.config/fish/config.fish"
# ImagineOS default Fish config
if test -f /etc/fish/conf.d/99-imagineos-fastfetch.fish
    source /etc/fish/conf.d/99-imagineos-fastfetch.fish
end
SKEL_FISH_EOF

# ==============================================================================
# Default Unique Hostname Helper: imagineos-<last4-of-first-MAC> (e.g. imagineos-23bc)
# ==============================================================================
mkdir -p "${OVERLAY_DIR}/usr/sbin" "${OVERLAY_DIR}/etc/systemd/system"
cat <<'DEF_HOST_EOF' > "${OVERLAY_DIR}/usr/sbin/imagineos-default-hostname.sh"
#!/usr/bin/env bash
# Generate or apply the ImagineOS default hostname: imagineos-<last4mac> (e.g. imagineos-23bc).
# Never overwrites a user-customized hostname; only replaces generic defaults on first boot / live boot.
set -euo pipefail

STAMP="/var/lib/imagineos/hostname-initialized"
PREFIX="imagineos"

detect_mac4() {
    local iface mac clean
    # Pass 1: physical hardware NICs (PCI/USB/SDIO/platform -> have /sys/class/net/<if>/device)
    for p in /sys/class/net/*; do
        [[ -d "$p" ]] || continue
        iface="$(basename "$p")"
        [[ "$iface" == "lo" ]] && continue
        [[ -e "${p}/device" ]] || continue
        [[ -r "${p}/address" ]] || continue
        mac="$(tr '[:upper:]' '[:lower:]' < "${p}/address" 2>/dev/null | tr -d '[:space:]')"
        if [[ "$mac" =~ ^([0-9a-f]{2}:){5}[0-9a-f]{2}$ ]] \
           && [[ "$mac" != "00:00:00:00:00:00" ]] \
           && [[ "$mac" != "ff:ff:ff:ff:ff:ff" ]]; then
            clean="${mac//:/}"
            printf '%s\n' "${clean: -4}"
            return 0
        fi
    done

    # Pass 2: fallback to any Ethernet/Wi-Fi ARPHRD_ETHER (type=1) interface with non-zero MAC
    for p in /sys/class/net/*; do
        [[ -d "$p" ]] || continue
        iface="$(basename "$p")"
        case "$iface" in
            lo|docker*|virbr*|veth*|br-*|tailscale*|wg*|tun*|tap*|podman*|dummy*) continue ;;
        esac
        [[ -r "${p}/type" && "$(cat "${p}/type" 2>/dev/null || true)" == "1" ]] || continue
        [[ -r "${p}/address" ]] || continue
        mac="$(tr '[:upper:]' '[:lower:]' < "${p}/address" 2>/dev/null | tr -d '[:space:]')"
        if [[ "$mac" =~ ^([0-9a-f]{2}:){5}[0-9a-f]{2}$ ]] \
           && [[ "$mac" != "00:00:00:00:00:00" ]] \
           && [[ "$mac" != "ff:ff:ff:ff:ff:ff" ]]; then
            clean="${mac//:/}"
            printf '%s\n' "${clean: -4}"
            return 0
        fi
    done

    # Pass 3: last-resort fallback to last 4 hex chars of /etc/machine-id
    if [[ -r /etc/machine-id ]]; then
        clean="$(tr '[:upper:]' '[:lower:]' < /etc/machine-id 2>/dev/null | tr -cd '0-9a-f')"
        if [[ ${#clean} -ge 4 ]]; then
            printf '%s\n' "${clean: -4}"
            return 0
        fi
    fi

    printf '0000\n'
}

MAC4="$(detect_mac4)"
TARGET_HOST="${PREFIX}-${MAC4}"

if [[ "${1:-}" == "--print" ]]; then
    printf '%s\n' "$TARGET_HOST"
    exit 0
fi

FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

if [[ "$FORCE" -eq 0 && -f "$STAMP" ]]; then
    exit 0
fi

CUR_HOST=""
if [[ -r /etc/hostname ]]; then
    CUR_HOST="$(tr '[:upper:]' '[:lower:]' < /etc/hostname 2>/dev/null | tr -d '[:space:]')"
fi
if [[ -z "$CUR_HOST" ]]; then
    CUR_HOST="$(hostname 2>/dev/null | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]' || true)"
fi

IS_LIVE=0
if [[ -d /etc/calamares || -d /run/overlay/rootfsbase ]]; then
    IS_LIVE=1
fi

is_generic_hostname() {
    case "${1:-}" in
        ""|localhost|localhost.localdomain|install|linux|suse|suse-linux|opensuse|imagineos|imagineos-live)
            return 0 ;;
        *)
            return 1 ;;
    esac
}

if [[ "$FORCE" -eq 0 ]] && ! is_generic_hostname "$CUR_HOST"; then
    # Respect user-chosen hostname
    if [[ "$IS_LIVE" -eq 0 ]]; then
        mkdir -p "$(dirname "$STAMP")"
        printf '%s\n' "$CUR_HOST" > "$STAMP" 2>/dev/null || true
    fi
    exit 0
fi

printf '%s\n' "$TARGET_HOST" > /etc/hostname 2>/dev/null || true
if command -v hostnamectl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
    hostnamectl set-hostname "$TARGET_HOST" >/dev/null 2>&1 || hostname "$TARGET_HOST" 2>/dev/null || true
else
    hostname "$TARGET_HOST" 2>/dev/null || true
fi

# Ensure /etc/hosts resolves the hostname cleanly (prevents sudo / mDNS warnings)
if [[ -w /etc/hosts ]]; then
    if grep -qE '^127\.0\.1\.1[[:space:]]+' /etc/hosts 2>/dev/null; then
        sed -i -E "s|^127\.0\.1\.1[[:space:]]+.*|127.0.1.1\t${TARGET_HOST}|" /etc/hosts 2>/dev/null || true
    else
        printf '127.0.1.1\t%s\n' "$TARGET_HOST" >> /etc/hosts 2>/dev/null || true
    fi
fi

if [[ "$IS_LIVE" -eq 0 ]]; then
    mkdir -p "$(dirname "$STAMP")"
    printf '%s\n' "$TARGET_HOST" > "$STAMP" 2>/dev/null || true
fi
exit 0
DEF_HOST_EOF
chmod 0755 "${OVERLAY_DIR}/usr/sbin/imagineos-default-hostname.sh"

cat <<'DEF_HOST_SVC_EOF' > "${OVERLAY_DIR}/etc/systemd/system/imagineos-default-hostname.service"
[Unit]
Description=ImagineOS Default Unique Hostname Setup (imagineos-<last4mac>)
After=local-fs.target systemd-udev-settle.service
Before=network-pre.target avahi-daemon.service
Wants=systemd-udev-settle.service
ConditionPathExists=!/var/lib/imagineos/hostname-initialized

[Service]
Type=oneshot
ExecStart=/usr/sbin/imagineos-default-hostname.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
DEF_HOST_SVC_EOF
chmod 0644 "${OVERLAY_DIR}/etc/systemd/system/imagineos-default-hostname.service"

# Enable Chameleon Taskbar Update & Security Notifier by default on ImagineOS desktops
cat <<'CHAM_TRAY_AUTO_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/chameleon-tray.desktop"
[Desktop Entry]
Type=Application
Version=1.0
Name=Chameleon Update Notifier
GenericName=Software Update Notifier
Comment=Taskbar update & CVE security notifier for Chameleon Installer (launches Chameleon's integrated System Updater)
Exec=/usr/bin/chameleon-tray
Icon=chameleon-installer
Terminal=false
Categories=System;Settings;PackageManager;
X-GNOME-Autostart-enabled=true
X-KDE-autostart-phase=2
CHAM_TRAY_AUTO_EOF

# One-time per-user KDE Plasma panel migration for existing ImagineOS installs:
# Removes Myrlyn & Bazaar shortcuts from the Panel & favorites (keeping both installed) and pins Chameleon Installer
mkdir -p "${OVERLAY_DIR}/usr/bin"
cat <<'PANEL_MIG_BIN_EOF' > "${OVERLAY_DIR}/usr/bin/imagineos-migrate-panel-chameleon"
#!/usr/bin/env python3
"""One-time per-user KDE Plasma Panel migration: replace Myrlyn & Bazaar panel shortcuts with Chameleon Installer."""
import os
import sys
import time
from pathlib import Path

STAMP = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "imagineos" / "panel-chameleon-migrated-v1"


def main() -> int:
    if STAMP.is_file() and "--force" not in sys.argv:
        return 0
    # Wait briefly for plasmashell D-Bus to settle at login
    if "--no-wait" not in sys.argv:
        time.sleep(3)
    for cand in ("/usr/lib/chameleon-installer",):
        if os.path.isdir(cand) and cand not in sys.path:
            sys.path.insert(0, cand)
    try:
        from chameleon.default_manager import swap_myrlyn_bazaar_shortcuts_to_chameleon
        swap_myrlyn_bazaar_shortcuts_to_chameleon(reload_plasma=True)
    except Exception:
        pass
    try:
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.write_text("migrated\n", encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PANEL_MIG_BIN_EOF
chmod 0755 "${OVERLAY_DIR}/usr/bin/imagineos-migrate-panel-chameleon"

cat <<'PANEL_MIG_AUTO_EOF' > "${OVERLAY_DIR}/etc/xdg/autostart/imagineos-panel-chameleon-migrate.desktop"
[Desktop Entry]
Type=Application
Version=1.0
Name=ImagineOS Panel Chameleon Migration
Comment=One-time migration replacing Myrlyn and Bazaar Plasma panel shortcuts with Chameleon Installer
Exec=/usr/bin/imagineos-migrate-panel-chameleon
OnlyShowIn=KDE;
NoDisplay=true
Terminal=false
X-KDE-autostart-phase=2
PANEL_MIG_AUTO_EOF

# Stage ImagineOS Sound Configurator (Experimental) into ISO overlay & post-install archive
if [[ -f "${SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}/tools/sound-configurator/imagineos_sound_config.py" ]]; then
    _SC_DIR="${SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}/tools/sound-configurator"
    install -Dm 0644 "${_SC_DIR}/imagineos_sound_config.py" "${OVERLAY_DIR}/usr/lib/imagineos-sound-config/imagineos_sound_config.py"
    install -Dm 0755 "${_SC_DIR}/imagineos-sound-config" "${OVERLAY_DIR}/usr/bin/imagineos-sound-config"
    install -Dm 0644 "${_SC_DIR}/imagineos-sound-config.desktop" "${OVERLAY_DIR}/usr/share/applications/imagineos-sound-config.desktop"
    python3 "${_SC_DIR}/imagineos_sound_config.py" --export-presets "${OVERLAY_DIR}/usr/share/imagineos/sound-profiles" >/dev/null
fi

# Repack branding-overlay.tar.gz so installed systems get the custom ImagineOS Plymouth boot logo
tar --owner=0 --group=0 \
    --exclude='./etc/calamares' \
    --exclude='./usr/bin/imagineos-installer' \
    --exclude='./usr/sbin/imagineos-calamares-launch' \
    --exclude='./usr/share/applications/imagineos-installer.desktop' \
    --exclude='./usr/share/polkit-1/actions/org.imagineos.calamares.policy' \
    --exclude='./usr/share/polkit-1/rules.d/48-imagineos-calamares-live.rules' \
    -czf "${DVD_DIR}/branding-overlay.tar.gz" -C "${OVERLAY_DIR}" .

cp "${OVERLAY_DIR}/usr/lib/os-release" "${PLY_INITRD}/os-release"

# Recolor Plymouth text.so hardcoded openSUSE green (#40ff00 / #106000 / #2e3436) to ImagineOS palette
if [[ -f /usr/lib64/plymouth/text.so ]]; then
    python3 - /usr/lib64/plymouth/text.so "${PLY_INITRD}/text.so" "${BG_COLOR}" "${BOOT_PURPLE_COLOR:-#cba6f7}" "#585b70" <<'PYPATCH'
import sys, struct
src, dst, bg_hex, fg_hex, dim_hex = sys.argv[1:6]
def mov_edx(hex_c):
    val = int(hex_c.lstrip('#'), 16)
    return b'\xba' + struct.pack('<I', val)
data = open(src, 'rb').read()
replacements = [
    (mov_edx('#2e3436'), mov_edx(bg_hex)),
    (mov_edx('#40ff00'), mov_edx(fg_hex)),
    (mov_edx('#106000'), mov_edx(dim_hex)),
]
matched = 0
for old_b, new_b in replacements:
    if old_b in data:
        data = data.replace(old_b, new_b, 1)
        matched += 1
if matched == 3:
    open(dst, 'wb').write(data)
    print(f"[*] Recolored Plymouth text.so ({bg_hex} / {fg_hex} / {dim_hex})")
else:
    print(f"[!] Warning: text.so matched {matched}/3 color immediates; skipping patch")
PYPATCH
    chmod 755 "${PLY_INITRD}/text.so" 2>/dev/null || true
fi

echo ""
echo "[+] Branding generation complete!"
echo "    Shared KIWI overlay:      ${OVERLAY_DIR}"
echo "    DVD inst-sys overlay:     ${INSTSYS_DIR}"
echo "    DVD post-install archive: ${DVD_DIR}/branding-overlay.tar.gz"
