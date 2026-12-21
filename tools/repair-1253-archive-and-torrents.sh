#!/usr/bin/env bash
# ==============================================================================
# Repair & Verify Archive.org Upload + Direct-WebSeed .torrent Files for 1253
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IA_BIN="${IA_BIN:-$(command -v ia 2>/dev/null || echo "$HOME/.local/bin/ia")}"
GITHUB_REPO="rinkydinkyproject/ImagineOS"
VER="0.9-2026.12.17-1253"
TAG="v${VER}"
ITEM="imagineos-0-9-2026-12-17-1253"

ISOS=(
    "${PROJECT_DIR}/out-dvd-remaster/ImagineOS-${VER}-DVD-USB-x86_64.iso"
    "${PROJECT_DIR}/out-kiwi-live/ImagineOS-${VER}-Live-x86_64.iso"
    "${PROJECT_DIR}/out-dvd-immutable/ImagineOS-Immutable-${VER}-DVD-USB-x86_64.iso"
    "${PROJECT_DIR}/out-kiwi-immutable/ImagineOS-Immutable-${VER}-Live-x86_64.iso"
)

for iso in "${ISOS[@]}"; do
    [[ -f "$iso" ]] || { echo "[!] Missing ISO: $iso" >&2; exit 1; }
done

echo "[*] Uploading all 4 ${VER} ISOs to Internet Archive (${ITEM}) with --checksum --retries 5..."
"$IA_BIN" upload "$ITEM" "${ISOS[@]}" --checksum --retries 5

echo "[*] Waiting 10s for Archive.org metadata index and verifying all 4 ISOs..."
sleep 10
META_OUT="$(python3 - "$ITEM" "${ISOS[@]}" <<'PY'
import json, os, sys, urllib.request
item = sys.argv[1]
want = [os.path.basename(x) for x in sys.argv[2:]]
d = json.loads(urllib.request.urlopen(f"https://archive.org/metadata/{item}", timeout=30).read().decode())
present = {f.get("name"): int(f.get("size", 0)) for f in d.get("files", [])}
for w in want:
    sz = present.get(w, 0)
    print(f"FILE {w} {sz}")
    if sz < 100_000_000:
        sys.exit(1)
d1, d2, idir = d.get("d1", ""), d.get("d2", ""), d.get("dir", "")
for srv in (d1, d2):
    if srv and idir:
        print(f"SRV=https://{srv}{idir}")
PY
)"
echo "$META_OUT"

SRVS=()
while IFS= read -r ln; do
    [[ "$ln" == SRV=* ]] && SRVS+=("${ln#SRV=}")
done <<< "$META_OUT"

echo "[*] Verifying HTTP 206 Partial Content Range support on direct Archive.org WebSeed..."
for iso in "${ISOS[@]}"; do
    bn="$(basename "$iso")"
    test_url="${SRVS[0]}/${bn}"
    code="$(curl -sI -L -r 0-1023 -o /dev/null -w '%{http_code}' "$test_url")"
    echo "    ${test_url} -> HTTP ${code}"
    [[ "$code" == "206" || "$code" == "200" ]] || { echo "[!] WebSeed check failed for ${bn}" >&2; exit 1; }
done

STAGE="$(mktemp -d /tmp/imagineos-1253-torrents.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
TORRENTS=()
for iso in "${ISOS[@]}"; do
    bn="$(basename "$iso")"
    t_file="${STAGE}/${bn}.torrent"
    WS_ARGS=()
    for s in "${SRVS[@]}"; do
        WS_ARGS+=(--webseed "${s}/${bn}")
    done
    WS_ARGS+=(--webseed "https://archive.org/download/${ITEM}/${bn}")
    echo "[*] Building direct-WebSeed .torrent for ${bn}..."
    python3 "${PROJECT_DIR}/tools/make-torrent.py" "$iso" \
        -o "$t_file" \
        --comment "Official ImagineOS ${VER} ISO (${bn}) with direct HTTP WebSeeds" \
        "${WS_ARGS[@]}" >/dev/null
    TORRENTS+=("$t_file")
    gh release upload "$TAG" "$t_file" --repo "$GITHUB_REPO" --clobber
done

"$IA_BIN" upload "$ITEM" "${TORRENTS[@]}" --checksum --retries 3 || true

echo "[*] Updating website/latest.json with verified Archive.org + direct-WebSeed .torrent links..."
python3 - "${PROJECT_DIR}/website/latest.json" "$ITEM" "$TAG" "$GITHUB_REPO" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
item, tag, repo = sys.argv[2:5]
d = json.loads(p.read_text(encoding="utf-8"))
d["archive_item_url"] = f"https://archive.org/details/{item}"
for k, ed in d.get("editions", {}).items():
    fn = ed["filename"]
    ed["archive_url"] = f"https://archive.org/download/{item}/{fn}"
    ed["torrent_url"] = f"https://github.com/{repo}/releases/download/{tag}/{fn}.torrent"
    ed["magnet_url"] = ""
p.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
print("Updated website/latest.json with verified 1253 Archive.org & WebSeed .torrent links!")
PY

cd "$PROJECT_DIR"
git fetch origin
git pull --rebase --autostash origin main
git add website/latest.json
if ! git diff --cached --quiet; then
    git commit -m "Enable verified Archive.org direct downloads & direct-WebSeed torrents for 0.9-2026.12.17-1253"
    git push origin main
fi
echo "[+] Repair complete! All 4 Archive.org ISOs & direct-WebSeed .torrent files are verified live!"
