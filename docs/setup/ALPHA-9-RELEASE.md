# MPD Viewer v0.1.0-alpha.9

The owner requested a new release cut from `main`. It retains the approved
multiplatform manual-test alpha trust model: signed and timestamped Windows x64,
explicitly unsigned and unnotarized macOS arm64/x64 app ZIPs, and explicitly
unsigned Linux x64 DEB and AppImage packages with SHA-256 checksums.

The candidate is based on `origin/main` at
`d51af2cbb8d6270a45dbc2f19e526bf120487eff`, after alpha.8. Since alpha.8 it adds an optional native Grid layout
as an alternative to the default Standalone windows (#42), import of followed
Twitch channels into the priority list (#56), a setting to open new stream
windows on a selected display (#55), a timer fix that restarts an expired turn
when no eligible alternative favorite exists (#38), bounded retry for transient
Windows WebView profile cleanup in the E2E harness (#41), and refreshed locked
application and GitHub Actions dependencies.

Followed-channel import adds the read-only `user:read:follows` OAuth scope.
Existing monitoring connections must reconnect once; the release notes say so.
Live Twitch acceptance of Reconnect-then-import and Grid playback with live
Twitch pages were not observed before this candidate; the notes list them as
unobserved.

The `tauri` crate moved to 2.12.1 (#48), so #64 pinned the release workflow's
packaging CLI to `tauri-cli` 2.12.6 (previously 2.11.4). Before merge, the real
Linux bundle and collection steps were run with 2.12.6 on WSL Ubuntu 24.04 x64
against this candidate and produced both expected alpha.9 Linux assets. macOS
`.app` bundling under 2.12.6 is first exercised by the tag run; a failure there
leaves the release unpublished.

This preparation changes the workspace and Tauri versions to alpha.9, updates
only Cargo-generated local workspace versions in the lockfile, and updates the
generated release notes. It preserves the app identifier, preferences/profile
identity, public Twitch client ID, parent host, release scope and signing
policy. It does not deploy the website or alter Twitch registration.

Before tagging, the protected version PR checks and an extended four-platform
Desktop E2E run must pass on the exact merged commit. The tagged workflow must
build all four native targets, sign and verify Windows, bundle clearly marked
unsigned macOS apps and Linux packages, and publish only the exact verified set
after environment approval. The published asset hashes and Windows trust state
must be verified separately from later manual runtime testing.
