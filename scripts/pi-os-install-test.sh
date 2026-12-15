#!/usr/bin/env bash
# Install-test UNSIGNED Linux-arm64 packages inside an official Raspberry Pi OS
# userland. Runs on a native aarch64 GitHub runner: the pinned Raspberry Pi OS
# Lite image is checked by SHA-256 and two throwaway copies are loop-mounted.
# scripts/pi-os-checks.sh runs inside each with systemd-nspawn: one copy tests
# the DEB, the other, without the DEB's dependencies, tests the AppImage.
#
# The guest runs in a private user namespace (its root is an unprivileged host
# UID) and its own PID namespace, so code from the image and the Raspberry Pi
# and Debian apt mirrors cannot read or signal the runner's processes. It still
# shares the host kernel and network, so the release workflow tests and publishes
# artifacts only by the immutable IDs their packaging jobs reported.
#
# This proves the packages install, resolve their dependencies, decode H.264 and
# AAC, and start with Raspberry Pi OS's own apt sources and libraries. It does
# not use a Pi kernel, Pi GPU, Wayland session or real display, and it is not
# Pi hardware evidence.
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
loops=()
mounts=()
userns_sysctl=/proc/sys/kernel/apparmor_restrict_unprivileged_userns
userns_previous=''

cleanup() {
  local status=$? i busy=''
  set +e
  for (( i=${#mounts[@]}-1; i>=0; i-- )); do
    if mountpoint -q "${mounts[i]}"; then
      sudo umount "${mounts[i]}" || sudo umount --lazy "${mounts[i]}"
    fi
    if mountpoint -q "${mounts[i]}"; then busy=1; echo "::error::${mounts[i]} is still mounted" >&2; fi
  done
  for loop in "${loops[@]}"; do
    if ! sudo losetup --detach "$loop"; then
      echo "::error::could not detach $loop" >&2
      status=1
    fi
  done
  if [[ -n "$userns_previous" ]] \
    && ! sudo sysctl -q -w "kernel.apparmor_restrict_unprivileged_userns=$userns_previous"; then
    echo "::error::could not restore apparmor_restrict_unprivileged_userns=$userns_previous" >&2
    status=1
  fi
  # Never recurse into a guest filesystem that failed to unmount.
  if [[ -n "$busy" ]]; then
    status=1
  elif ! sudo rm -rf --one-file-system "$work"; then
    echo "::error::could not remove $work" >&2
    status=1
  fi
  exit "$status"
}
trap cleanup EXIT

echo '::group::Host tools'
sudo apt-get update
sudo apt-get install -y --no-install-recommends systemd-container xz-utils e2fsprogs fdisk ffmpeg
echo '::endgroup::'

echo "::group::Download and verify Raspberry Pi OS ($release)"
curl --fail --location --proto '=https' --tlsv1.2 --retry 3 --silent --show-error \
  --output "$work/image.img.xz" "$image_url"
echo "$image_sha256  $work/image.img.xz" | sha256sum --check --strict
xz --decompress "$work/image.img.xz"
echo '::endgroup::'

# A two-second H.264/AAC MP4, the codecs Twitch streams use, decoded in the guest.
ffmpeg -hide_banner -loglevel error -f lavfi -i testsrc=size=320x240:rate=30 \
  -f lavfi -i sine=frequency=440:sample_rate=48000 -t 2 \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$work/sample.mp4"

# Make a writable root from a fresh copy of the verified image. The Lite root
# filesystem is sized for first boot, which normally expands it, so grow it.
prepare_root() {
  local name=$1 image="$work/$1.img" root="$work/$1" loop rc=0
  cp --sparse=always "$work/image.img" "$image"
  truncate --size=+4G "$image"
  echo ', +' | sfdisk --quiet --no-reread --no-tell-kernel -N 2 "$image"
  loop=$(sudo losetup --find --show --partscan "$image")
  loops+=("$loop")
  sudo e2fsck -pf "${loop}p2" || rc=$?
  (( rc <= 1 )) || { echo "::error::e2fsck exited with $rc" >&2; return 1; }
  sudo resize2fs "${loop}p2"
  mkdir -p "$root"
  sudo mount "${loop}p2" "$root"
  mounts+=("$root")
  # Only the packages under test, the sample and the checks are shared.
  sudo install -d -m 0755 "$root/mnt/pkg"
  sudo install -m 0644 "$deb" "$root/mnt/pkg/app.deb"
  sudo install -m 0755 "$appimage" "$root/mnt/pkg/app.AppImage"
  sudo install -m 0644 "$work/sample.mp4" "$root/mnt/pkg/sample.mp4"
  sudo install -m 0755 "$here/pi-os-checks.sh" "$root/mnt/pkg/pi-os-checks.sh"
}

run_guest() {
  local root="$work/$1"; shift
  sudo systemd-nspawn --quiet --directory="$root" \
    --private-users=pick --private-users-ownership=auto \
    --resolv-conf=replace-host \
    --setenv=DEBIAN_FRONTEND=noninteractive --setenv=LC_ALL=C.UTF-8 \
    /bin/bash /mnt/pkg/pi-os-checks.sh "$@"
}

# Ubuntu 24.04 restricts unprivileged user namespaces; Raspberry Pi OS does
# not. Match the target so WebKitGTK's own bubblewrap sandbox can start, and
# restore the runner's setting afterwards.
if [[ -e "$userns_sysctl" ]]; then
  userns_previous=$(cat "$userns_sysctl")
  sudo sysctl -q -w kernel.apparmor_restrict_unprivileged_userns=0
fi

prepare_root deb-root
run_guest deb-root deb
prepare_root appimage-root
run_guest appimage-root appimage
echo "Raspberry Pi OS ($release) install test passed for the DEB and the AppImage."
