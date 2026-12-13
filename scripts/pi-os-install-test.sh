#!/usr/bin/env bash
# Install-test UNSIGNED Linux-arm64 packages inside an official Raspberry Pi OS
# userland. Runs on a native aarch64 GitHub runner: the pinned Raspberry Pi OS
# Lite image is checked by SHA-256, its root partition is loop-mounted, and
# scripts/pi-os-checks.sh runs inside it with systemd-nspawn.
#
# This proves the packages install, resolve their dependencies, and start with
# Raspberry Pi OS's own apt sources and libraries. It does not use a Pi kernel,
# Pi GPU, Wayland session, or real display, and it is not Pi hardware evidence.
#
# Usage: pi-os-install-test.sh <trixie|bookworm> <package.deb> <package.AppImage>
set -euo pipefail

# Bump deliberately: pick a dated image from downloads.raspberrypi.com and copy
# the published .img.xz.sha256 value. Old dated images stay downloadable.
case "${1:-}" in
  trixie)
    image_url='https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-12-11/2026-12-11-raspios-trixie-arm64-lite.img.xz'
    image_sha256='90ecad90745ae6eaaed5d3ae1641496ad076d77a9117a752ed98afbbd6ad92d4'
    ;;
  bookworm)
    image_url='https://downloads.raspberrypi.com/raspios_oldstable_lite_arm64/images/raspios_oldstable_lite_arm64-2026-12-10/2026-12-10-raspios-bookworm-arm64-lite.img.xz'
    image_sha256='dc95a61356c4eb3181b7257bfc62fd223d20265b7ac0c5fd5f56821168317b8a'
    ;;
  *)
    echo 'usage: pi-os-install-test.sh <trixie|bookworm> <package.deb> <package.AppImage>' >&2
    exit 2
    ;;
esac
release=$1
deb=${2:?package.deb required}
appimage=${3:?package.AppImage required}
[[ -f "$deb" && "$deb" == *.deb ]] || { echo "not a .deb file: $deb" >&2; exit 2; }
[[ -f "$appimage" && "$appimage" == *.AppImage ]] || { echo "not an .AppImage file: $appimage" >&2; exit 2; }
[[ "$(uname -m)" == aarch64 ]] || { echo 'requires a native aarch64 host' >&2; exit 2; }

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/pi-os.XXXXXX")
root="$work/root"
loop=''
cleanup() {
  set +e
  for target in "$root/boot/firmware" "$root"; do
    mountpoint -q "$target" && sudo umount "$target"
  done
  [[ -n "$loop" ]] && sudo losetup --detach "$loop"
  sudo rm -rf "$work"
}
trap cleanup EXIT

sudo apt-get update
sudo apt-get install -y --no-install-recommends systemd-container xz-utils e2fsprogs fdisk

echo "::group::Download and verify Raspberry Pi OS ($release)"
curl --fail --location --proto '=https' --tlsv1.2 --retry 3 --silent --show-error \
  --output "$work/image.img.xz" "$image_url"
echo "$image_sha256  $work/image.img.xz" | sha256sum --check --strict
xz --decompress "$work/image.img.xz"
echo '::endgroup::'

# The Lite root filesystem is sized for first boot, which normally expands it.
# Grow the throwaway copy so WebKitGTK and its dependencies fit.
truncate --size=+4G "$work/image.img"
echo ', +' | sfdisk --no-reread --no-tell-kernel -N 2 "$work/image.img"
loop=$(sudo losetup --find --show --partscan "$work/image.img")
sudo e2fsck -pf "${loop}p2"
sudo resize2fs "${loop}p2"
mkdir -p "$root"
sudo mount "${loop}p2" "$root"
sudo mkdir -p "$root/boot/firmware"
sudo mount "${loop}p1" "$root/boot/firmware"

# Only the packages under test and the in-container checks are shared.
sudo install -d -m 0755 "$root/mnt/pkg"
sudo install -m 0644 "$deb" "$root/mnt/pkg/app.deb"
sudo install -m 0755 "$appimage" "$root/mnt/pkg/app.AppImage"
sudo install -m 0755 "$here/pi-os-checks.sh" "$root/mnt/pkg/pi-os-checks.sh"

# Ubuntu 24.04 restricts unprivileged user namespaces; Raspberry Pi OS does
# not. Match the target so WebKitGTK's own bubblewrap sandbox can start.
if [[ -e /proc/sys/kernel/apparmor_restrict_unprivileged_userns ]]; then
  sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
fi

sudo systemd-nspawn --quiet --directory="$root" --resolv-conf=replace-host \
  --setenv=DEBIAN_FRONTEND=noninteractive --setenv=LC_ALL=C.UTF-8 \
  /bin/bash /mnt/pkg/pi-os-checks.sh
