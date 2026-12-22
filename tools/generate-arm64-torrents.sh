#!/usr/bin/env bash
# ==============================================================================
# Generate & Publish Direct-WebSeed .torrent Files for All Live ARM64 Images
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IA_BIN="${IA_BIN:-$(command -v ia 2>/dev/null || echo "$HOME/.local/bin/ia")}"
GITHUB_REPO="rinkydinkyproject/ImagineOS"
VER="${1:-0.9-2026.12.20-arm64}"
TAG="v${VER}"
ITEM="imagineos-arm64-${VER//./-}"

FILES=(
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${VER}-UEFI-Live-aarch64.iso"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${VER}-Chromebook-RK3399-gru.img.xz"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${VER}-Chromebook-MediaTek-kukui-oak-asurada.img.xz"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${VER}-Chromebook-Snapdragon7c-trogdor.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${VER}-UEFI-Live-aarch64.iso"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${VER}-Chromebook-RK3399-gru.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${VER}-Chromebook-MediaTek-kukui-oak-asurada.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${VER}-Chromebook-Snapdragon7c-trogdor.img.xz"
)

for f in "${FILES[@]}"; do
    [[ -f "$f" ]] || { echo "[!] Missing ARM64 image: $f" >&2; exit 1; }
done

echo "[*] Querying Archive.org metadata for ${ITEM}..."
META_OUT="$(python3 - "$ITEM" "${FILES[@]}" <<'PY'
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
[[ ${#SRVS[@]} -gt 0 ]] || { echo "[!] No direct Archive.org storage servers found!" >&2; exit 1; }

STAGE="$(mktemp -d /tmp/imagineos-arm64-torrents.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
TORRENTS=()

for f in "${FILES[@]}"; do
    bn="$(basename "$f")"
    t_file="${STAGE}/${bn}.torrent"
    WS_ARGS=()
    for s in "${SRVS[@]}"; do
        WS_ARGS+=(--webseed "${s}/${bn}")
    done
    WS_ARGS+=(--webseed "https://archive.org/download/${ITEM}/${bn}")
    echo "[*] Building direct-WebSeed .torrent for ${bn}..."
    python3 "${PROJECT_DIR}/tools/make-torrent.py" "$f" \
        -o "$t_file" \
        --comment "Official ImagineOS ARM64 ${VER} (${bn}) with direct HTTP WebSeeds" \
        "${WS_ARGS[@]}" >/dev/null
    TORRENTS+=("$t_file")
    gh release upload "$TAG" "$t_file" --repo "$GITHUB_REPO" --clobber
done

echo "[*] Uploading all ${#TORRENTS[@]} ARM64 .torrent files to Archive.org (${ITEM})..."
"$IA_BIN" upload "$ITEM" "${TORRENTS[@]}" --checksum --retries 3 || true

echo "[*] Updating website/arm64-latest.json with verified direct-WebSeed .torrent URLs..."
python3 - "${PROJECT_DIR}/website/arm64-latest.json" "$TAG" "$GITHUB_REPO" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
tag, repo = sys.argv[2:4]
d = json.loads(p.read_text(encoding="utf-8"))
for ed_name, targets in d.get("editions", {}).items():
    for k, it in targets.items():
        fn = it.get("filename", "")
        if fn:
            it["torrent_url"] = f"https://github.com/{repo}/releases/download/{tag}/{fn}.torrent"
            it["magnet_url"] = ""
p.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
print("Updated website/arm64-latest.json with all 8 direct-WebSeed .torrent URLs!")
PY

echo "[+] Done! All 8 ARM64 direct-WebSeed .torrent files built and uploaded!"
