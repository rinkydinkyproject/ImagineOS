#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${PROJECT_DIR}/distro.conf"

SOURCE_ISO="${1:-}"
if [[ -z "$SOURCE_ISO" ]]; then
    SOURCE_ISO="$(ls -1t "${PROJECT_DIR}"/openSUSE-Slowroll-DVD-*.iso 2>/dev/null | head -n 1 || true)"
fi

if [[ -z "$SOURCE_ISO" || ! -f "$SOURCE_ISO" ]]; then
    echo "[!] Source Slowroll DVD ISO not found." >&2
    exit 1
fi

LOCAL_REPO_DIR="${PROJECT_DIR}/cache/$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo local-repo-immutable || echo local-repo)"
PKG_CACHE="${PROJECT_DIR}/cache/dvd-pkg-cache"
mkdir -p "$LOCAL_REPO_DIR" "$PKG_CACHE"

# Ensure LibreWolf RPM is pre-fetched via fast parallel download before zypper touches rpm.librewolf.net
"${PROJECT_DIR}/fetch-extras.sh"

DVD_MNT="$(mktemp -d)"
SOLVE_ROOT="$(mktemp -d)"
VERIFY_ROOT="$(mktemp -d)"

cleanup() {
    sudo umount "$DVD_MNT" 2>/dev/null || true
    sudo rm -rf "$DVD_MNT" "$SOLVE_ROOT" "$VERIFY_ROOT"
}
trap cleanup EXIT

echo "[*] Mounting source Slowroll DVD ISO read-only..."
sudo mount -o loop,ro "$SOURCE_ISO" "$DVD_MNT"

# Seed zypper cache from existing KIWI cache & local cache so downloads are near-instant
echo "[*] Seeding local zypper cache from cached RPMs..."
for repo in slowroll-oss slowroll-non-oss slowroll-update games-tools librewolf; do
    if [[ -d "/var/cache/kiwi/packages/${repo}" ]]; then
        sudo mkdir -p "${PKG_CACHE}/${repo}"
        sudo cp -ru "/var/cache/kiwi/packages/${repo}/." "${PKG_CACHE}/${repo}/" 2>/dev/null || true
    fi
done
if ls "${PROJECT_DIR}/cache/rpms"/librewolf-*.rpm >/dev/null 2>&1; then
    sudo mkdir -p "${PKG_CACHE}/librewolf/pool"
    sudo cp -u "${PROJECT_DIR}/cache/rpms"/librewolf-*.rpm "${PKG_CACHE}/librewolf/pool/"
fi

# Configure isolated solver root with DVD at highest priority (50) and online repos at 90-99
echo "[*] Resolving missing packages & transitive dependencies against Slowroll DVD..."
ZYP="sudo zypper --root ${SOLVE_ROOT} --non-interactive --gpg-auto-import-keys --pkg-cache-dir ${PKG_CACHE}"

$ZYP ar --priority 99 --no-gpgcheck "dir://${DVD_MNT}" dvd-local
$ZYP ar --priority 99 "https://download.opensuse.org/slowroll/repo/oss/" slowroll-oss
$ZYP ar --priority 99 "https://download.opensuse.org/slowroll/repo/non-oss/" slowroll-non-oss
$ZYP ar --priority 80 "https://download.opensuse.org/update/slowroll/repo/oss/" slowroll-update
# Packman Essentials intentionally excluded from ISO payload (offered on-demand via first-boot Media Codecs prompt)
$ZYP ar --priority 105 "https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/" games-tools
$ZYP ar --priority 75 --no-gpgcheck "https://rinkydinkyproject.github.io/imagineos-repo/" imagineos
$ZYP ar --priority 105 --no-gpgcheck "https://rpm.librewolf.net/" librewolf
$ZYP refresh

$ZYP addlock 'MicroOS-release*' 'patterns-microos-*' || true
if [[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]]; then
    $ZYP addlock 'snapper-zypp-plugin' || true
fi

# Build full install list matching AutoYaST software selection
INSTALL_ARGS=(
    "openSUSE-release"
    "pattern:base"
    "pattern:enhanced_base"
    "pattern:selinux"
    "selinux-policy-targeted"
    "pattern:kde"
    "imagineos-updater"
    "imagineos-chameleon"
    "imagineos-boot-optimizer"
    "imagineos-repos"
    "imagineos-tools"
    "imagineos-branding-themes"
)
for pat in "${DISTRO_PATTERNS[@]}"; do
    INSTALL_ARGS+=("pattern:${pat}")
done
for pkg in "${DISTRO_PACKAGES[@]}"; do
    INSTALL_ARGS+=("${pkg}")
done

# Generic Self-Healing Upstream Mid-Sync Guard (temporary solver root ONLY — installed OS is NEVER pinned!)
# Probes zypper --dry-run up to 3 passes; if ANY upstream repo temporarily ships a package whose
# dependency hasn't synced yet ("nothing provides ... needed by the to be installed <pkg>-<ver>-<rel>"),
# excludes ONLY that exact broken <pkg> = <ver>-<rel> build candidate so zypper cleanly falls back to
# the working version in repo-oss / prior snapshot. Automatically pulls the new build once synced!
for _pass in 1 2 3; do
    PROBE_OUT="$($ZYP --non-interactive in --dry-run "${INSTALL_ARGS[@]}" 2>&1 || true)"
    BROKEN_LOCKS="$(python3 - "$PROBE_OUT" <<'PYPROBE'
import re, sys
txt = sys.argv[1]
seen = []
for m in re.finditer(r"nothing provides [^\n]+ needed by the to be installed ([^\s]+)", txt):
    nevra = m.group(1).strip().rstrip(".,;:")
    # Strip trailing .arch (e.g., .x86_64, .i586, .noarch)
    base = re.sub(r"\.(x86_64|i[356]86|noarch|aarch64)$", "", nevra)
    parts = base.rsplit("-", 2)
    if len(parts) == 3:
        name, ver, rel = parts
        lock = f"{name} = {ver}-{rel}"
        if lock not in seen:
            seen.append(lock)
for l in seen:
    print(l)
PYPROBE
)"
    if [[ -z "$BROKEN_LOCKS" ]]; then
        break
    fi
    echo "[Self-Heal] Upstream mid-sync detected (pass ${_pass}); skipping broken build-time candidate(s) only (installed OS remains unpinned):"
    while IFS= read -r lk; do
        [[ -n "$lk" ]] || continue
        echo "            -> $lk"
        $ZYP al "$lk" >/dev/null 2>&1 || true
    done <<< "$BROKEN_LOCKS"
done

# Use --download-only so zypper computes exact closure and fetches any missing RPMs
# First, get exact list of packages zypper wants to install from NON-DVD repos
SOLVE_XML="$(mktemp)"
$ZYP --xmlout install --dry-run --no-recommends --auto-agree-with-licenses "${INSTALL_ARGS[@]}" > "$SOLVE_XML" || true

# Download all needed packages (DVD packages are local, non-DVD packages land in PKG_CACHE)
$ZYP install --download-only --no-recommends --auto-agree-with-licenses "${INSTALL_ARGS[@]}"

# Collect ONLY the exact RPMs chosen from non-DVD repos (not the whole KIWI cache!)
echo "[*] Populating ${LOCAL_REPO_DIR} with exact non-DVD RPMs..."
sudo rm -rf "${LOCAL_REPO_DIR:?}"/*
python3 - "$SOLVE_XML" "$PKG_CACHE" "$LOCAL_REPO_DIR" <<'PYEOF'
import sys, os, glob, shutil, xml.etree.ElementTree as ET

xml_path, cache_dir, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
tree = ET.parse(xml_path)
root = tree.getroot()

needed = []
for sol in root.findall(".//to-install/solvable"):
    if sol.attrib.get("type") != "package":
        continue
    repo = sol.attrib.get("repository", "")
    if repo == "dvd-local" or sol.attrib["name"].startswith(("MicroOS-release", "openSUSE-release")):
        continue
    name = sol.attrib["name"]
    edition = sol.attrib["edition"]
    arch = sol.attrib["arch"]
    needed.append((repo, name, edition, arch))

# Index all RPMs in cache_dir by basename
rpm_index = {}
for dirpath, _, files in os.walk(cache_dir):
    for f in files:
        if f.endswith(".rpm"):
            rpm_index[f] = os.path.join(dirpath, f)

copied = 0
missing = []
for repo, name, edition, arch in needed:
    # Standard RPM filename: name-edition.arch.rpm (also handle librewolf's -rpm.rpm naming)
    candidates = [
        f"{name}-{edition}.{arch}.rpm",
        f"{name}-{edition}-linux-{arch}-rpm.rpm",
    ]
    found = None
    for c in candidates:
        if c in rpm_index:
            found = rpm_index[c]
            break
    if not found:
        # Fallback prefix match
        prefix = f"{name}-{edition}"
        for fname, fpath in rpm_index.items():
            if fname.startswith(prefix) and arch in fname:
                found = fpath
                break
    if found:
        shutil.copy2(found, os.path.join(out_dir, os.path.basename(found)))
        copied += 1
    else:
        missing.append((repo, name, edition, arch))

print(f"[+] Copied {copied} non-DVD RPMs into {out_dir}")
if missing:
    print(f"[!] WARNING: {len(missing)} RPMs not matched in cache:")
    for m in missing[:20]:
        print("   ", m)
    sys.exit(1)
PYEOF
rm -f "$SOLVE_XML"

sudo chown -R "$(id -un):$(id -gn)" "$LOCAL_REPO_DIR"
createrepo_c --quiet "$LOCAL_REPO_DIR"

# Mathematical offline verification: solve EVERYTHING using ONLY [DVD + local-repo] with ZERO internet!
echo "[*] Verifying 100% offline package resolution (DVD + local-repo only)..."
ZYP_V="sudo zypper --root ${VERIFY_ROOT} --non-interactive --no-gpg-checks"
$ZYP_V ar --priority 99 --no-gpgcheck "dir://${DVD_MNT}" dvd-only
$ZYP_V ar --priority 60 --no-gpgcheck "dir://${LOCAL_REPO_DIR}" imagineos-local
$ZYP_V refresh
$ZYP_V install --dry-run --no-recommends --auto-agree-with-licenses "${INSTALL_ARGS[@]}" >/dev/null

echo "[+] OFFLINE VERIFICATION PASSED! Every package & dependency resolves with ZERO network!"
echo "    Local repo size: $(du -sh "$LOCAL_REPO_DIR" | awk '{print $1}') ($(ls -1 "$LOCAL_REPO_DIR"/*.rpm | wc -l) RPMs)"
