#!/bin/bash
set -e

echo "🎨 OpenSUSE Custom Distro Branding Wizard"
read -p "Enter Distribution Name (e.g., NovaOS): " DISTRO_NAME
read -p "Enter Tagline/Slogan: " DISTRO_TAGLINE
read -p "Enter Default Desktop Theme Color (hex, e.g., #3daee9): " THEME_COLOR
read -p "Enter Custom Logo Path (optional, leave empty for default): " LOGO_PATH

# KIWI branding directory structure
BRAND_DIR="image/branding/${DISTRO_NAME,,}"
mkdir -p "$BRAND_DIR"

# 1. OS Release Info
cat > image/config.xml <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<image schemaversion="8.2" name="${DISTRO_NAME,,}">
    <description type="system">
        <producer>Custom Build</producer>
        <repository type="rpm-md">
            <source path="obs://openSUSE:Factory:Standard"/>
        </repository>
        <!-- Add additional repos later via kiwi config -->
    </description>
    <packages>
        <packagerepo name="openSUSE-Update"/>
        <package name="pattern kde kde_plasma" />
        <package name="gnome-session gnome-shell" />
        <package name="xfce4-session xfce4-panel" />
        <package name="vivaldi-stable" />
        <package name="onlyoffice-desktopeditors" />
        <package name="librewolf" />
        <package name="steam" />
        <package name="wine" />
        <package name="lutris" />
        <package name="heroic" />
        <package name="gamemode" />
        <package name="mangohud" />
        <package name="flatpak" />
        <package name="appimagekit" />
        <package name="cockpit" />
        <package name="yast2-branding-openSUSE" />
        <package name="plymouth-branding-openSUSE" />
        <!-- Remove unwanted -->
        <packagerepo name="openSUSE-Update"/>
    </packages>
</image>
EOF

# 2. Generate branding files
cat > "$BRAND_DIR/branding.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<productbuilder>
    <branding>
        <name>${DISTRO_NAME}</name>
        <tagline>${DISTRO_TAGLINE}</tagline>
        <theme>
            <color primary="${THEME_COLOR}"/>
        </theme>
EOF
[ -n "$LOGO_PATH" ] && echo "        <logo>$LOGO_PATH</logo>" >> "$BRAND_DIR/branding.xml"
echo "</branding></productbuilder>" >> "$BRAND_DIR/branding.xml"

# 3. Update /etc/os-release template for post-build
cat > image/os-release <<EOF
NAME="${DISTRO_NAME}"
VERSION="2024"
ID=${DISTRO_NAME,,}
PRETTY_NAME="${DISTRO_NAME} 2024"
ANSI_COLOR="0;${THEME_COLOR:1}"
CPE_NAME="cpe:/o:${DISTRO_NAME,,}:${DISTRO_NAME,,}:stable"
HOME_URL="https://example.com"
BUG_REPORT_URL="https://github.com/your-repo/issues"
EOF

echo "✅ Branding config generated. Run 'kiwi-ng system prepare' next."
