use serde::Serialize;
use tauri::{AppHandle, Manager, Monitor, WebviewWindow};

#[derive(Serialize)]
pub struct MonitorOption {
    id: String,
    label: String,
}

pub(crate) fn id(monitor: &Monitor) -> String {
    let name = monitor.name().map_or("", String::as_str);
    if cfg!(windows) && !name.is_empty() {
        return name.to_owned();
    }

    // Some platforms return identical names for multiple displays. Use the
    // desktop position to distinguish them without relying on enumeration order.
    let position = monitor.position();
    #[cfg(target_os = "macos")]
    {
        // Tao scales each display's origin independently, so equal physical
        // coordinates can represent different logical origins at different scales.
        format!("{}:{}:{}:{name}", position.x, position.y, monitor.scale_factor())
    }
    #[cfg(not(target_os = "macos"))]
    format!("{}:{}:{name}", position.x, position.y)
}

pub fn options(window: &tauri::Window) -> Vec<MonitorOption> {
    let mut monitors = window.available_monitors().unwrap_or_default();
    monitors.sort_by_key(|monitor| (monitor.position().x, monitor.position().y));
    monitors.iter().enumerate().map(|(index, monitor)| {
        let name = monitor.name().map_or("", String::as_str);
        let display = if let Some(number) = name.strip_prefix(r"\\.\DISPLAY")
            .and_then(|suffix| suffix.parse::<u32>().ok()) {
            format!("Display {number}")
        } else if name.is_empty() {
            format!("Display {}", index + 1)
        } else {
            format!("Display {} ({name})", index + 1)
        };
        let size = monitor.size();
        MonitorOption {
            id: id(monitor),
            label: format!("{display} · {} × {}", size.width, size.height),
        }
    }).collect()
}

fn find(window: &WebviewWindow, requested: &str) -> Option<Monitor> {
    window.available_monitors().ok()?.into_iter().find(|monitor| id(monitor) == requested)
}

// Tauri converts native monitor handles on the calling thread. Keep those
// platform calls on the UI thread when the controller requests a display.
fn with_manager<T: Send + 'static>(app: &AppHandle, cancel: Option<&std::sync::Arc<std::sync::atomic::AtomicU8>>, query: impl FnOnce(WebviewWindow) -> Option<T> + Send + 'static) -> Result<Option<T>, String> {
    let (send, receive) = std::sync::mpsc::channel();
    let handle = app.clone();
    #[cfg(feature = "e2e-tests")]
    let delay = cancel.is_some() && crate::e2e::fault("delay_standalone_monitor");
    #[cfg(not(feature = "e2e-tests"))]
    let delay = false;
    let callback = move || {
        let _ = send.send(handle.get_webview_window("main").and_then(query));
        #[cfg(feature = "e2e-tests")]
        if delay { let _ = std::fs::write(crate::e2e::root().join("standalone-monitor-callback-completed"), b"fixture"); }
    };
    if delay {
        #[cfg(feature = "e2e-tests")]
        std::fs::write(crate::e2e::root().join("standalone-monitor-delayed"), b"fixture").map_err(|e| e.to_string())?;
        let dispatcher = app.clone();
        std::thread::spawn(move || {
            #[cfg(feature = "e2e-tests")]
            {
                let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
                while !crate::e2e::root().join("standalone-monitor-release").exists() && std::time::Instant::now() < deadline {
                    std::thread::sleep(std::time::Duration::from_millis(20));
                }
            }
            let _ = dispatcher.run_on_main_thread(callback);
        });
    } else {
        app.run_on_main_thread(callback).map_err(|e| e.to_string())?;
    }
    wait_observation(receive, cancel, std::time::Duration::from_secs(2))
}

fn wait_observation<T>(receive: std::sync::mpsc::Receiver<Option<T>>, cancel: Option<&std::sync::Arc<std::sync::atomic::AtomicU8>>, timeout: std::time::Duration) -> Result<Option<T>, String> {
    let deadline = std::time::Instant::now() + timeout;
    loop {
        if cancel.is_some_and(|c| c.load(std::sync::atomic::Ordering::SeqCst) != 0) { return Err("Monitor observation cancelled".into()); }
        let remaining = deadline.saturating_duration_since(std::time::Instant::now());
        if remaining.is_zero() { return Err("Monitor observation timed out".into()); }
        match receive.recv_timeout(remaining.min(std::time::Duration::from_millis(50))) {
            Ok(value) => return Ok(value),
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => continue,
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => return Err("Monitor observation disconnected".into()),
        }
    }
}

#[cfg(test)]
mod observation_tests {
    use super::*;
    use std::sync::{Arc, atomic::{AtomicU8, Ordering}, mpsc};
    use std::time::{Duration, Instant};

    #[test]
    fn cancellation_and_timeout_reject_unfinished_observations() {
        let (_send, receive) = mpsc::channel::<Option<()>>();
        let cancel = Arc::new(AtomicU8::new(1));
        let start = Instant::now();
        assert!(wait_observation(receive, Some(&cancel), Duration::from_secs(2)).unwrap_err().contains("cancelled"));
        assert!(start.elapsed() < Duration::from_secs(1));
        cancel.store(0, Ordering::SeqCst);
        let (_send, receive) = mpsc::channel::<Option<()>>();
        assert!(wait_observation(receive, Some(&cancel), Duration::from_millis(10)).unwrap_err().contains("timed out"));
    }
}

pub fn is_available(app: &AppHandle, requested: String) -> bool {
    with_manager(app, None, move |window| find(&window, &requested)).ok().flatten().is_some()
}

pub fn target_cancellable(app: &AppHandle, preferred: Option<String>, cancel: Option<&std::sync::Arc<std::sync::atomic::AtomicU8>>) -> Result<Option<Monitor>, String> {
    with_manager(app, cancel, move |window| {
        preferred.and_then(|id| find(&window, &id))
            .or_else(|| window.current_monitor().ok().flatten())
    })
}
