# Local test-driver patch

This directory contains the published `tauri-plugin-wdio-webdriver` 1.4.0
crate under its MIT license. Its Windows dependency declarations are adjusted
to `webview2-com` 0.39 and `windows`/`windows-core` 0.62, with the
`Win32_System_Com_StructuredStorage` feature enabled, to match Tauri's
WebView2 bindings. Three lines of trailing whitespace in the upstream Linux
source were also removed. The plugin remains optional and is used only by the
`e2e-tests` build. Remove this patch when a compatible upstream release can
be adopted and the native GUI fixture matrix passes.
