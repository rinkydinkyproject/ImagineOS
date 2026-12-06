#!/usr/bin/env bash
# ImagineOS 1-Line ISO Downloader & Verifier (Linux / macOS)
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.sh | bash
set -euo pipefail

REPO="rinkydinkyproject/ImagineOS"
DEST_DIR="${IMAGINEOS_DEST_DIR:-$HOME/Downloads/ImagineOS}"
mkdir -p "$DEST_DIR"
cd "$DEST_DIR"

echo "=================================================================="
echo "   ImagineOS Automatic ISO Downloader & Verifier                  "
echo "=================================================================="
echo "[*] Checking latest release on github.com/${REPO}..."

REL_JSON="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest")"
TAG="$(python3 -c 'import sys,json; print(json.load(sys.stdin)["tag_name"])' <<< "$REL_JSON")"
echo "[+] Latest release: ${TAG}"
echo ""

mapfile -t EDITIONS < <(python3 -c '
import sys, json
d = json.load(sys.stdin)
isos = sorted({a["name"].split(".part.")[0] for a in d.get("assets", []) if ".iso.part." in a["name"]})
for x in isos:
    print(x)
' <<< "$REL_JSON")

if [[ ${#EDITIONS[@]} -eq 0 ]]; then
    echo "[!] No split ISO parts found in release ${TAG}." >&2
    exit 1
fi

CHOICE=1
if [[ ${#EDITIONS[@]} -gt 1 ]]; then
    echo "Available editions:"
    for i in "${!EDITIONS[@]}"; do
        echo "  $((i + 1))) ${EDITIONS[$i]}"
    done
    read -rp "Select edition [1-${#EDITIONS[@]}] (default 1): " PICK </dev/tty || PICK="1"
    CHOICE="${PICK:-1}"
fi
ISO_NAME="${EDITIONS[$((CHOICE - 1))]}"
echo "[*] Selected: ${ISO_NAME}"
echo "[*] Destination: ${DEST_DIR}"
echo ""

# Download checksums, GPG signature & public key
for meta in SHA256SUMS.txt SHA256SUMS.txt.asc IMAGINEOS-RELEASE-KEY.asc; do
    URL="$(python3 -c 'import sys,json; m=sys.argv[1]; print(next((a["browser_download_url"] for a in json.load(sys.stdin).get("assets",[]) if a["name"]==m), ""))' "$meta" <<< "$REL_JSON")"
    if [[ -n "$URL" ]]; then
        curl -fL --retry 5 -sS -o "$meta" "$URL"
    fi
done

if [[ -f IMAGINEOS-RELEASE-KEY.asc && -f SHA256SUMS.txt.asc ]] && command -v gpg >/dev/null 2>&1; then
    echo "[*] Verifying GPG signature..."
    gpg --import IMAGINEOS-RELEASE-KEY.asc >/dev/null 2>&1 || true
    gpg --verify SHA256SUMS.txt.asc SHA256SUMS.txt
fi

# Download all .part.XX chunks with resume support
mapfile -t PART_LINES < <(python3 -c '
import sys, json
iso = sys.argv[1]
d = json.load(sys.stdin)
parts = sorted([a for a in d.get("assets", []) if a["name"].startswith(iso + ".part.")], key=lambda x: x["name"])
for p in parts:
    print(p["name"] + "|" + p["browser_download_url"])
' "$ISO_NAME" <<< "$REL_JSON")

TOTAL_PARTS="${#PART_LINES[@]}"
IDX=0
for line in "${PART_LINES[@]}"; do
    IDX=$((IDX + 1))
    PNAME="${line%%|*}"
    PURL="${line#*|}"
    echo "[*] Downloading part ${IDX}/${TOTAL_PARTS}: ${PNAME}"
    curl -fL -C - -# --retry 10 --retry-delay 2 -o "$PNAME" "$PURL"
done

echo "[*] Reassembling ${ISO_NAME}..."
cat "${ISO_NAME}.part."* > "$ISO_NAME"

echo "[*] Verifying SHA-256 checksum..."
if command -v sha256sum >/dev/null 2>&1; then
    grep " ${ISO_NAME}\$" SHA256SUMS.txt | sha256sum -c -
elif command -v shasum >/dev/null 2>&1; then
    grep " ${ISO_NAME}\$" SHA256SUMS.txt | shasum -a 256 -c -
fi

rm -f "${ISO_NAME}.part."*
echo ""
echo "[+] SUCCESS! Verified ISO ready at: ${DEST_DIR}/${ISO_NAME}"
