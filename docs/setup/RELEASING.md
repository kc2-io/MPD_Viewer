# Tagged releases

> Current alpha scope: [ALPHA-RELEASE-PLAN.md](ALPHA-RELEASE-PLAN.md). The owner approved a manual-test multiplatform alpha: signed Windows, explicitly unsigned/unnotarized macOS, and explicitly unsigned Linux packages. Full signing requirements still apply to beta, release-candidate and stable releases.

## Gate status

The live repository has valid releases through the multiplatform manual-test
alpha.8, published September 27, 2026. Alpha.5 is a lightweight tag on
alpha.4-versioned source with an empty
manually created release, so it is not repaired or counted as release evidence.
Do not assume the next version or current live gate state from this document;
verify them with `just state` before release work.

## Version and tag contract

Keep `Cargo.toml` workspace version, `src-tauri/tauri.conf.json` version, and the tag (minus `v`) identical. Review/commit corresponding workspace-package version entries in Cargo.lock using Cargo, not ad-hoc text edits. Supported tags:

```text
v0.1.0-rc.1
v0.1.0-beta.2
v0.1.0-alpha.N
v0.1.0
```

Use an annotated tag identifying a reviewed commit on main. Build metadata and alternate prefixes are rejected by this first implementation. Tags never move; failed releases are investigated rather than repaired by force-moving a tag.

`RELEASES_ENABLED=true` permits configured releases; stable versions also require
`STABLE_RELEASES_ENABLED=true`. At the September 27 verification, prereleases
were enabled and stable releases remained disabled; both values are mutable and
must be checked live. The gate requires a committed nonempty Cargo.lock, a
numeric pinned Rust version and full commit-SHA Action references. Repository
identity and visibility must match `.github/release-policy.json`:
`kc2-io/MPD_Viewer`, public. Missing or mismatched policy data stops the release;
live identity and visibility are checked again before draft creation and
immediately before publication.

## Release sequence

Once the [desktop E2E rollout](DESKTOP-E2E.md) is accepted, run `Desktop E2E`
with extended cases on all four platforms against the exact candidate commit
before tagging. Record its run URL and commit alongside existing native/signing
evidence. Fixture GUI success does not replace live Twitch checks or signing
verification; E2E binaries are unsigned test tools and never release inputs.

1. Obtain explicit authorization for the candidate version and signing/artifact
   scope. Verify current repository, environment, and provider gates without
   changing reference repositories.
2. Prepare and merge a reviewed version PR, then run the extended four-platform
   Desktop E2E matrix against the exact merge commit.
3. On clean local `main` identical to `origin/main`, choose exactly one command.
   To create the tag locally without publishing it:

```text
just tag-release v0.1.0-alpha.N
```

To create and immediately push the tag in one step after separately confirming
the target commit and explicit push authorization:

```text
just tag-release-push v0.1.0-alpha.N
```

Do not run `just tag-release-push` after `just tag-release`; the helper rejects
an existing tag rather than moving it. The helper never edits versions, moves
tags, creates a repository, or enables release flags.

4. GitHub validates the approved repository identity and visibility, tag form/version/annotation, main ancestry and pins. Source checks and all five native builds (Linux arm64 on a native Arm runner) run without signing secrets.
5. Approve the narrowly scoped environments when supported/configured. Windows signs/verifies. In full scope macOS signs/notarizes/staples both architectures; in the manual-test alpha scope it bundles explicitly unsigned/unnotarized apps without Apple credentials. Linux creates checksum-covered native packages for x64 and arm64.
6. Publication requires the complete matrix. It checks the exact file set, creates a draft, uploads all assets, downloads and hashes them, rechecks remote identity/visibility/tag, then publishes the verified draft. A failed verification leaves the draft unpublished. It does not overwrite an existing release, even an existing draft.
7. Download release assets from the public release; verify hashes, Windows publisher/timestamp, expected macOS Gatekeeper behavior for the declared trust state, Linux package installation and actual playback/lifecycle on representative machines. Record real outcomes separately from CI compilation.

## Expected release assets

For example `v0.1.0-rc.1`:

| File suffix/name | Contents / verification |
|---|---|
| `-Windows-x64.zip` | Timestamped Authenticode-signed executable, license, instructions; requires WebView2; ZIP distribution, no installer |
| `-macOS-arm64.dmg` / `-macOS-arm64-UNSIGNED.zip` | Full scope: signed/notarized/stapled Apple Silicon DMG. Manual-test alpha: unsigned, unnotarized app ZIP. |
| `-macOS-x64.dmg` / `-macOS-x64-UNSIGNED.zip` | Full scope: signed/notarized/stapled Intel DMG. Manual-test alpha: unsigned, unnotarized app ZIP. |
| `-Linux-x64.deb` / `-Linux-x64-UNSIGNED.deb` | Debian-family package; checksum, not native signed. Manual-test alpha uses the explicit `UNSIGNED` name. |
| `-Linux-x64.AppImage` / `-Linux-x64-UNSIGNED.AppImage` | Linux AppImage; checksum, not native signed. Manual-test alpha uses the explicit `UNSIGNED` name. |
| `-Linux-arm64.deb` / `-Linux-arm64-UNSIGNED.deb` | Debian-family aarch64 package intended for 64-bit Raspberry Pi OS and similar. Publication requires it to pass the Raspberry Pi OS Lite trixie and bookworm install and launch jobs described below; not yet verified on Pi hardware. Checksum, not native signed. Built on `ubuntu-22.04-arm`, so it needs glibc 2.35 or newer. |
| `-Linux-arm64.AppImage` / `-Linux-arm64-UNSIGNED.AppImage` | aarch64 Linux AppImage that bundles its GTK/WebKit libraries; still needs host glibc 2.35+ and FUSE 2 (or `--appimage-extract-and-run`). Checksum, not native signed. 32-bit (armhf) systems are not supported. |
| `-source.zip` | Exact tagged source archive |
| `-player-sources.zip` | Both bundled wrapper and supplied hosted HTML, origin config and protocol addendum; not a deploy action |
| `BUILD-METADATA.json` | Repository, tag, commit, run identity, Cargo.lock hash and binary/source hashes |
| `SHA256SUMS.txt` | Hashes of final distributed artifacts and metadata |

The first nine names begin `MPD_Viewer-v<version>`. The example version is illustrative. Source archives are generated from the same tagged Git tree; no untracked local audit files or signing keys are included.

Linux packaging refuses to stage or release a DEB/AppImage unless the tested
binary, the DEB `Architecture` field and `usr/bin` executables, and the AppImage
runtime all match the named platform. Neither Linux AppImage bundles GStreamer
(`bundleMediaFramework` is off, as for x64), so video playback relies on host
plugins such as `gstreamer1.0-plugins-good`, `gstreamer1.0-plugins-bad` and
`gstreamer1.0-libav`.

Before publishing, the `Raspberry Pi OS install` jobs download pinned
Raspberry Pi OS Lite arm64 images (trixie and bookworm, checked by SHA-256) on
a native Arm runner and enter fresh copies of each root filesystem with
`systemd-nspawn`. The guest has a private user namespace (its root is an
unprivileged host UID) and its own PID namespace, but shares the runner's
kernel and network.

- DEB copy: `apt-get install` the final Linux-arm64 DEB with default
  Recommends, then require no unresolved libraries and a desktop entry.
- AppImage copy: install only GTK 3 and the GStreamer plugins, and require
  that WebKitGTK is absent, so WebKit must come from the AppImage.
- In both copies, test tooling (Xvfb, D-Bus, X11 utilities, GStreamer tools)
  is added after the package checks and listed in the log. The guest's system
  `gst-launch-1.0` must decode an H.264/AAC sample as an unprivileged user.
  Separately, the app must show a viewable MPD Viewer window under Xvfb with
  a WebKit web process from that launch, and the app, window and web process
  must all stay up for ten more seconds. The DEB must then uninstall cleanly.
- The AppImage's bundled WebKit may run its web process without the
  bubblewrap sandbox, so its launch check is not evidence of a sandboxed
  launch.

Publication of the `full` and `multiplatform-alpha` scopes requires both jobs
to succeed; `windows-alpha` requires them to be skipped. This is userland
evidence only: there is no Pi kernel (including the Pi 5 16K-page kernel), GPU,
hardware decoding, Wayland session or Twitch sign-in. CI runs the same jobs on
the `Linux-arm64` PR artifact whenever the full suite runs. To move to newer
images, edit the dated URL and its published `.img.xz.sha256` value in
`scripts/pi-os-install-test.sh`.

In the release workflow every packaging job, one per platform, reports the
immutable ID of the artifact it uploaded; in CI, `Native (Linux-arm64)` reports
its artifact ID. The Pi OS jobs test, and the release publish job downloads,
artifacts only by those IDs, never by name, so an artifact deleted and
re-uploaded later in the run can be neither tested nor published. Publish
requires exactly the IDs its scope needs, and each Raspberry Pi OS leg must
report that it tested the same Linux-arm64 artifact ID that publish downloads;
the aggregate matrix result alone is not trusted. Publish downloads each
artifact into its own directory and refuses a file name delivered twice.

## CI artifacts are not releases

PR artifacts use `MPD_Viewer-<platform>-pr<N>-UNSIGNED`; main artifacts use the commit instead of pr<N>. They are seven-day diagnostic binary ZIPs, not a signed macOS app, Linux installer, or release. The `Linux-arm64` artifact also carries `UNSIGNED` DEB and AppImage packages bundled from the same tested binary for manual Raspberry Pi testing; they are not release assets. Internal native transfers are retained one day; the release pipeline uses only artifacts from its own run. GitHub release assets remain attached to the public release. Source and diagnostic artifacts are now publicly accessible.

## Recovery

Do not rerun by overwriting a release, deleting safety checks or moving tags. Inspect a failed draft and provider logs without exposing credentials. Fix source/configuration in a reviewed commit and normally create the next prerelease number. Existing drafts are left for an explicit maintainer decision; helpers never delete releases automatically.

## Current limits

Unsigned PR builds remain expected. The release pipeline has published verified
manual-test alphas through alpha.8, including a timestamped signed Windows ZIP
and explicitly unsigned macOS/Linux packages. That evidence does not establish
Apple signing/notarization, stable-release readiness, live Twitch acceptance, or
future provider access. No auto-updater, GitHub Pages, parent-host deployment,
billing change, Linux native signature, or Windows installer is configured.
Never call hosted/native protocol behavior fixed merely because an artifact is
signed or published.
