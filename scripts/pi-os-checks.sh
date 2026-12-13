#!/usr/bin/env bash
# Runs as root inside the Raspberry Pi OS container that
# scripts/pi-os-install-test.sh starts. Packages are read from /mnt/pkg.
set -euo pipefail

pkg=/mnt/pkg
launcher=/usr/bin/mpd-tabber
tester=pi-tester

fail() { echo "::error::$*" >&2; exit 1; }

# Inside the private X server: start the app, require a mapped window and a
# running WebKit web process, and require the app to stay up afterwards.
if [[ "${1:-}" == --session ]]; then
  shift
  log="$HOME/app.log"
  "$@" >"$log" 2>&1 &
  pid=$!
  show_log() { echo "--- application output (last 60 lines) ---"; tail -n 60 "$log" || true; }
  window=''
  for _ in $(seq 90); do
    if ! kill -0 "$pid" 2>/dev/null; then
      rc=0; wait "$pid" || rc=$?
      show_log
      fail "application exited with status $rc before showing a window"
    fi
    windows=$(xwininfo -root -tree 2>/dev/null || true)
    if grep -q 'MPD Viewer' <<<"$windows"; then window=1; break; fi
    sleep 1
  done
  [[ -n "$window" ]] || { show_log; fail 'no MPD Viewer window within 90 seconds'; }
  sleep 10
  kill -0 "$pid" 2>/dev/null || { show_log; fail 'application exited after showing its window'; }
  pgrep -u "$(id -u)" -f WebKitWebProcess >/dev/null || { show_log; fail 'no WebKitWebProcess is running'; }
  windows=$(xwininfo -root -tree)
  grep 'MPD Viewer' <<<"$windows"
  kill -TERM "$pid"
  wait "$pid" || true
  show_log
  exit 0
fi

smoke() {
  local label=$1; shift
  echo "::group::Launch smoke test: $label"
  local uid; uid=$(id -u "$tester")
  install -d -m 0700 -o "$tester" -g "$tester" "/run/user/$uid"
  runuser -u "$tester" -- env -i HOME="/home/$tester" USER="$tester" LOGNAME="$tester" \
    PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 XDG_RUNTIME_DIR="/run/user/$uid" \
    APPIMAGE_EXTRACT_AND_RUN=1 \
    dbus-run-session -- xvfb-run --auto-servernum \
      --server-args='-screen 0 1280x800x24 -nolisten tcp' \
      bash "$pkg/pi-os-checks.sh" --session "$@"
  echo '::endgroup::'
}

. /etc/os-release
arch=$(dpkg --print-architecture)
echo "Userland: $PRETTY_NAME ($arch)"
[[ "$arch" == arm64 ]] || fail "expected an arm64 userland, found $arch"
grep -rqs 'archive.raspberrypi' /etc/apt/sources.list /etc/apt/sources.list.d \
  || fail 'Raspberry Pi apt source is not configured; this is not a Raspberry Pi OS image'

# Package scripts must not try to start services in the container.
printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 0755 /usr/sbin/policy-rc.d

name=$(dpkg-deb --field "$pkg/app.deb" Package)
echo "::group::apt-get install the DEB ($name) with default Recommends"
apt-get update
apt-get install -y "$pkg/app.deb"
echo '::endgroup::'
dpkg-query --show "$name"
[[ -x "$launcher" ]] || fail "$launcher was not installed"
missing=$(ldd "$launcher" | grep 'not found' || true)
[[ -z "$missing" ]] || fail "unresolved libraries: $missing"
grep -ls "Exec=mpd-tabber" /usr/share/applications/*.desktop || fail 'no desktop entry launches mpd-tabber'
echo 'Installed runtime versions:'
dpkg-query --show --showformat='  ${Package} ${Version}\n' \
  libwebkit2gtk-4.1-0 libgtk-3-0t64 libgtk-3-0 libgstreamer1.0-0 \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav 2>/dev/null || true

# Test tooling is installed only after the dependency checks above, so it
# cannot satisfy a dependency that the DEB itself failed to bring in.
echo '::group::Install test tooling'
apt-get install -y --no-install-recommends gstreamer1.0-tools xvfb xauth x11-utils dbus procps
echo '::endgroup::'

# Twitch streams are H.264 video with AAC audio, decoded by host GStreamer.
require_decoder() {
  local kind=$1; shift
  local element
  for element in "$@"; do
    if gst-inspect-1.0 --exists "$element"; then echo "$kind decoder: $element"; return 0; fi
  done
  fail "no $kind decoder is installed (looked for: $*)"
}
require_decoder H.264 avdec_h264 openh264dec v4l2slh264dec v4l2h264dec
require_decoder AAC avdec_aac fdkaacdec faad

useradd --create-home --shell /bin/bash "$tester"
smoke DEB "$launcher"

echo "::group::Remove the DEB ($name)"
apt-get remove -y "$name"
echo '::endgroup::'
[[ ! -e "$launcher" ]] || fail "$launcher remains after removing $name"

smoke AppImage "$pkg/app.AppImage"
echo "Raspberry Pi OS ($VERSION_CODENAME) install test passed."
