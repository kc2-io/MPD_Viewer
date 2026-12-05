use serde::Serialize;
use tauri::{AppHandle, Manager, Monitor, WebviewWindow};

#[derive(Serialize)]
pub struct MonitorOption {
    id: String,
    label: String,
}

fn id(monitor: &Monitor) -> String {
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

pub fn options(window: &WebviewWindow) -> Vec<MonitorOption> {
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
fn with_manager<T: Send + 'static>(app: &AppHandle, query: impl FnOnce(WebviewWindow) -> Option<T> + Send + 'static) -> Option<T> {
    let (send, receive) = std::sync::mpsc::channel();
    let handle = app.clone();
    app.run_on_main_thread(move || {
        let _ = send.send(handle.get_webview_window("main").and_then(query));
    }).ok()?;
    receive.recv().ok().flatten()
}

pub fn is_available(app: &AppHandle, requested: String) -> bool {
    with_manager(app, move |window| find(&window, &requested)).is_some()
}

pub fn target(app: &AppHandle, preferred: Option<String>) -> Option<Monitor> {
    with_manager(app, move |window| {
        preferred.and_then(|id| find(&window, &id))
            .or_else(|| window.current_monitor().ok().flatten())
    })
}
