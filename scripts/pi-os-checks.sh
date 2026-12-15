#!/usr/bin/env bash
# Runs as (namespaced) root inside a fresh Raspberry Pi OS container started by
# scripts/pi-os-install-test.sh. Packages and the sample are read from /mnt/pkg.
#   deb       install the DEB with apt, check it, decode, launch, remove it
#   appimage  without WebKitGTK installed, decode and launch the AppImage
set -euo pipefail

pkg=/mnt/pkg
launcher=/usr/bin/mpd-tabber
tester=pi-tester

fail() { echo "::error::$*" >&2; exit 1; }

# Inside the private X server, as the test user: start the app in its own
# process group, then require a viewable MPD Viewer window and a WebKit web
# process descended from this launch, both still present ten seconds later.
if [[ "${1:-}" == --session ]]; then
  shift
  log="$HOME/app.log"
  # Job control gives the background launch its own process group (PGID = PID).
  set -m
  "$@" >"$log" 2>&1 &
  pid=$!
  set +m
  show_log() { echo '--- application output (last 60 lines) ---'; tail -n 60 "$log" || true; }
  window_id() { xwininfo -root -tree 2>/dev/null | awk '/"MPD Viewer/ { print $1; exit }'; }
  viewable() { xwininfo -id "$1" 2>/dev/null | grep -q 'Map State: IsViewable'; }
  descendants() {
    local child
    for child in $(pgrep -P "$1" || true); do echo "$child"; descendants "$child"; done
  }
  # Print "<state> <start time>" from /proc/<pid>/stat (fields 3 and 22). The
  # command name may contain spaces, so split after its closing parenthesis.
  proc_identity() {
    local stat fields
    stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
    read -r -a fields <<<"${stat##*) }"
    echo "${fields[0]} ${fields[19]}"
  }
  # True while the process exists and is not a zombie or dead.
  running() {
    local identity; identity=$(proc_identity "$1") || return 1
    [[ "${identity%% *}" != [ZXx] ]]
  }
  # Print "<pid> <start time>" for the WebKit web process worker descended from
  # this launch. Match the worker's own executable name, not a command line:
  # WebKit's bubblewrap launcher carries the worker path as an argument.
  web_process() {
    local p exe identity
    for p in $(descendants "$pid"); do
      exe=$(readlink "/proc/$p/exe" 2>/dev/null) || continue
      [[ "${exe##*/}" == WebKitWebProcess ]] || continue
      # State and start time come from one /proc read.
      identity=$(proc_identity "$p") || continue
      [[ "${identity%% *}" != [ZXx] ]] || continue
      echo "$p ${identity#* }"
      return 0
    done
    return 1
  }
  stop_app() {
    kill -TERM -- "-$pid" 2>/dev/null || true
    for _ in $(seq 15); do pgrep -g "$pid" >/dev/null || return 0; sleep 1; done
    kill -KILL -- "-$pid" 2>/dev/null || true
  }
  trap stop_app EXIT
  window=''
  for _ in $(seq 90); do
    if ! running "$pid"; then
      rc=0; wait "$pid" || rc=$?
      show_log
      fail "application exited with status $rc before showing a window"
    fi
    window=$(window_id)
    if [[ -n "$window" ]] && viewable "$window"; then break; fi
    window=''
    sleep 1
  done
  [[ -n "$window" ]] || { show_log; fail 'no viewable MPD Viewer window within 90 seconds'; }
  web=''
  for _ in $(seq 30); do
    web=$(web_process) && break
    sleep 1
  done
  [[ -n "$web" ]] || { show_log; fail 'no WebKitWebProcess worker descends from this launch'; }
  web_pid=${web%% *}
  web_start=${web#* }
  echo "Window $window is viewable; WebKit worker $web_pid (start $web_start) belongs to launch $pid."
  # The same app, window and web process must all survive ten more seconds.
  sleep 10
  running "$pid" || { show_log; fail 'application exited after showing its window'; }
  viewable "$window" || { show_log; fail "window $window is no longer viewable"; }
  [[ " $(descendants "$pid" | tr '\n' ' ') " == *" $web_pid "* ]] \
    || { show_log; fail "WebKit worker $web_pid no longer descends from launch $pid"; }
  # After the ancestry check, one /proc read supplies both state and start time.
  identity=$(proc_identity "$web_pid") || { show_log; fail "WebKit worker $web_pid exited"; }
  [[ "${identity%% *}" != [ZXx] ]] || { show_log; fail "WebKit worker $web_pid exited (state ${identity%% *})"; }
  [[ "${identity#* }" == "$web_start" ]] || { show_log; fail "PID $web_pid is no longer the same WebKit worker"; }
  xwininfo -id "$window" | grep -E 'xwininfo:|Map State'
  stop_app
  trap - EXIT
  show_log
  exit 0
fi

as_tester() {
  local uid; uid=$(id -u "$tester")
  runuser -u "$tester" -- env -i HOME="/home/$tester" USER="$tester" LOGNAME="$tester" \
    PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 XDG_RUNTIME_DIR="/run/user/$uid" \
    APPIMAGE_EXTRACT_AND_RUN=1 "$@"
}

new_tester() {
  if id "$tester" >/dev/null 2>&1; then
    pkill -KILL -u "$tester" || true
    userdel --remove "$tester"
  fi
  useradd --create-home --shell /bin/bash "$tester"
  local uid; uid=$(id -u "$tester")
  rm -rf "/run/user/$uid"
  install -d -m 0700 -o "$tester" -g "$tester" "/run/user/$uid"
}

smoke() {
  local label=$1; shift
  echo "::group::Launch smoke test: $label"
  new_tester
  local rc=0
  as_tester dbus-run-session -- xvfb-run --auto-servernum \
    --server-args='-screen 0 1280x800x24 -nolisten tcp' \
    bash "$pkg/pi-os-checks.sh" --session "$@" || rc=$?
  # WebKit's sandbox can start its own session; sweep the test user either way.
  pkill -KILL -u "$tester" || true
  echo '::endgroup::'
  (( rc == 0 )) || fail "$label launch smoke test failed"
}

# Decode the sample's H.264 video and AAC audio with whatever decoders
# GStreamer selects, as the unprivileged user with a fresh plugin registry.
decode() {
  local kind=$1 pad=$2 caps=$3
  new_tester
  as_tester gst-launch-1.0 -q filesrc location="$pkg/sample.mp4" ! qtdemux name=d \
    "d.$pad" ! queue ! decodebin ! "$caps" ! fakesink \
    || fail "GStreamer could not decode $kind"
  echo "Decoded $kind with the installed GStreamer plugins."
}

installed() { dpkg-query --show --showformat='${Package}\n' | sort; }

# Harness tooling is installed after the package checks, and what it adds is
# printed so it is visible when it overlaps with the application's needs.
install_harness() {
  local before; before=$(installed)
  echo '::group::Install test tooling'
  apt-get install -y --no-install-recommends gstreamer1.0-tools xvfb xauth x11-utils dbus procps
  echo '::endgroup::'
  echo 'Packages added by the test tooling:'
  comm -13 <(echo "$before") <(installed) | sed 's/^/  /'
}

webkit_installed() { dpkg-query --show --showformat='${Status}' libwebkit2gtk-4.1-0 2>/dev/null | grep -q 'install ok installed'; }

# Match the main launcher only, ignoring TryExec and desktop actions.
desktop_launches_viewer() {
  local command
  command=$(awk '
    /^\[/ { main = ($0 == "[Desktop Entry]") }
    main && /^Exec[[:blank:]]*=/ {
      sub(/^Exec[[:blank:]]*=[[:blank:]]*/, "")
      print $1
    }
  ' "$1") || return 1
  case "$command" in
    "$launcher"|\""$launcher"\") return 0 ;;
    mpd-tabber|'"mpd-tabber"') [[ $(type -P mpd-tabber) == "$launcher" ]] ;;
    *) return 1 ;;
  esac
}

mode=${1:-}
[[ "$mode" == deb || "$mode" == appimage ]] || fail "usage: pi-os-checks.sh <deb|appimage>"

. /etc/os-release
arch=$(dpkg --print-architecture)
echo "Userland: $PRETTY_NAME ($arch)"
[[ "$arch" == arm64 ]] || fail "expected an arm64 userland, found $arch"
grep -rqs 'archive.raspberrypi' /etc/apt/sources.list /etc/apt/sources.list.d \
  || fail 'Raspberry Pi apt source is not configured; this is not a Raspberry Pi OS image'

# Package scripts must not try to start services in the container.
printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 0755 /usr/sbin/policy-rc.d
apt-get update

if [[ "$mode" == deb ]]; then
  name=$(dpkg-deb --field "$pkg/app.deb" Package)
  echo "::group::apt-get install the DEB ($name) with default Recommends"
  apt-get install -y "$pkg/app.deb"
  echo '::endgroup::'
  dpkg-query --show "$name"
  [[ -x "$launcher" ]] || fail "$launcher was not installed"
  libraries=$(ldd "$launcher") || fail "ldd failed on $launcher"
  missing=$(grep 'not found' <<<"$libraries" || true)
  [[ -z "$missing" ]] || fail "unresolved libraries: $missing"
  files=$(dpkg-query --listfiles "$name")
  desktop=''
  while IFS= read -r file; do
    if [[ "$file" == /usr/share/applications/*.desktop ]] && desktop_launches_viewer "$file"; then
      desktop=$file
      break
    fi
  done <<<"$files"
  [[ -n "$desktop" ]] || fail "no desktop entry from $name launches $launcher"
  echo "Verified desktop entry: $desktop"
  echo 'Installed runtime versions:'
  dpkg-query --show --showformat='  ${Package} ${Version}\n' \
    libwebkit2gtk-4.1-0 libgtk-3-0t64 libgtk-3-0 libgstreamer1.0-0 \
    gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav 2>/dev/null || true

  install_harness
  decode H.264 video_0 video/x-raw
  decode AAC audio_0 audio/x-raw
  smoke DEB "$launcher"

  echo "::group::Remove the DEB ($name)"
  apt-get remove -y "$name"
  echo '::endgroup::'
  [[ ! -e "$launcher" ]] || fail "$launcher remains after removing $name"
  if dpkg-query --show --showformat='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed'; then
    fail "$name is still installed"
  fi
else
  # A Raspberry Pi OS desktop already has GTK 3; GStreamer plugins are the
  # AppImage's documented host prerequisite. WebKitGTK must come from the
  # AppImage itself, so it must not be installed here.
  gtk=libgtk-3-0t64
  apt-cache show "$gtk" >/dev/null 2>&1 || gtk=libgtk-3-0
  echo '::group::Install AppImage host prerequisites'
  apt-get install -y "$gtk" gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-libav
  echo '::endgroup::'
  install_harness
  ! webkit_installed || fail 'libwebkit2gtk-4.1-0 is installed; the AppImage test would not prove it bundles WebKit'
  decode H.264 video_0 video/x-raw
  decode AAC audio_0 audio/x-raw
  smoke AppImage "$pkg/app.AppImage"
fi
echo "Raspberry Pi OS ($VERSION_CODENAME) $mode checks passed."
