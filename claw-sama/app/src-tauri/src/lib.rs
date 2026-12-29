use std::sync::atomic::{AtomicBool, Ordering};
use tauri::{
    Emitter, Manager,
    menu::{Menu, MenuItem, PredefinedMenuItem},
};

#[cfg(target_os = "macos")]
mod speech_macos;

static MONITORING: AtomicBool = AtomicBool::new(false);

#[derive(Clone, serde::Serialize)]
struct CursorPosition {
    x: i32,
    y: i32,
    window_x: i32,
    window_y: i32,
    window_w: u32,
    window_h: u32,
}

#[tauri::command]
async fn pick_vrm_file() -> Result<Option<String>, String> {
    let file = rfd::AsyncFileDialog::new()
        .add_filter("VRM Model", &["vrm"])
        .pick_file()
        .await;
    Ok(file.map(|f| f.path().to_string_lossy().to_string()))
}

#[tauri::command]
async fn pick_dance_file() -> Result<Option<String>, String> {
    let file = rfd::AsyncFileDialog::new()
        .add_filter("VMD Motion", &["vmd"])
        .pick_file()
        .await;
    Ok(file.map(|f| f.path().to_string_lossy().to_string()))
}

#[tauri::command]
async fn pick_music_file() -> Result<Option<String>, String> {
    let file = rfd::AsyncFileDialog::new()
        .add_filter("Music", &["mp3", "wav", "ogg"])
        .pick_file()
        .await;
    Ok(file.map(|f| f.path().to_string_lossy().to_string()))
}

#[tauri::command]
async fn start_cursor_monitor(window: tauri::Window) -> Result<(), String> {
    if MONITORING.load(Ordering::Relaxed) {
        return Ok(());
    }
    MONITORING.store(true, Ordering::Relaxed);

    tauri::async_runtime::spawn(async move {
        use tokio::time::{sleep, Duration};

        while MONITORING.load(Ordering::Relaxed) {
            sleep(Duration::from_millis(32)).await;

            #[cfg(target_os = "windows")]
            {
                use windows::Win32::Foundation::{POINT, RECT};
                use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, GetWindowRect};

                unsafe {
                    let mut cursor = POINT::default();
                    if GetCursorPos(&mut cursor).is_err() {
                        continue;
                    }

                    let hwnd = window.hwnd().unwrap();
                    let mut rect = RECT::default();
                    if GetWindowRect(hwnd, &mut rect).is_err() {
                        continue;
                    }

                    // Convert physical pixels → logical (CSS) pixels to match
                    // elementFromPoint / hit-test expectations (same as macOS path).
                    let scale = window.scale_factor().unwrap_or(1.0);

                    let _ = window.emit(
                        "cursor-position",
                        CursorPosition {
                            x: (cursor.x as f64 / scale) as i32,
                            y: (cursor.y as f64 / scale) as i32,
                            window_x: (rect.left as f64 / scale) as i32,
                            window_y: (rect.top as f64 / scale) as i32,
                            window_w: ((rect.right - rect.left) as f64 / scale) as u32,
                            window_h: ((rect.bottom - rect.top) as f64 / scale) as u32,
                        },
                    );
                }
            }

            #[cfg(target_os = "macos")]
            {
                use core_graphics::event::CGEvent;
                use core_graphics::event_source::{CGEventSource, CGEventSourceStateID};

                let Ok(source) = CGEventSource::new(CGEventSourceStateID::CombinedSessionState) else {
                    continue;
                };
                let Ok(event) = CGEvent::new(source) else {
                    continue;
                };
                // CGEvent location is in Quartz logical points (origin top-left)
                let loc = event.location();

                // Tauri outer_position() already returns top-left origin (tao flips
                // Cocoa's bottom-left Y internally), but in physical pixels.
                // Divide by scale_factor to get logical points matching CGEvent.
                let scale = window.scale_factor().unwrap_or(1.0);
                let pos = window.outer_position().unwrap_or_default();
                let size = window.outer_size().unwrap_or_default();

                let _ = window.emit(
                    "cursor-position",
                    CursorPosition {
                        x: loc.x as i32,
                        y: loc.y as i32,
                        window_x: (pos.x as f64 / scale) as i32,
                        window_y: (pos.y as f64 / scale) as i32,
                        window_w: (size.width as f64 / scale) as u32,
                        window_h: (size.height as f64 / scale) as u32,
                    },
                );
            }
        }
    });

    Ok(())
}

#[tauri::command]
async fn stop_cursor_monitor() -> Result<(), String> {
    MONITORING.store(false, Ordering::Relaxed);
    Ok(())
}

#[tauri::command]
async fn start_speech_recognition(app: tauri::AppHandle) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        speech_macos::start(app)
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = app;
        Err("Native speech recognition is only supported on macOS".into())
    }
}

#[tauri::command]
async fn stop_speech_recognition() -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        speech_macos::stop()?;
    }
    Ok(())
}


/// The system tray is owned solely by the backend launcher
/// (ClawSamaCompanion by SoUL ver 1.0); the UI no longer creates its
/// own tray icon. This command stays registered as a no-op so older
/// frontend calls keep working.
#[tauri::command]
fn set_tray_language(show_hide: String, settings: String, quit: String) -> Result<(), String> {
    let _ = (show_hide, settings, quit);
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            // When a second instance is launched, show and focus the existing window
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![
            pick_vrm_file,
            pick_dance_file,
            pick_music_file,
            start_cursor_monitor,
            stop_cursor_monitor,
            start_speech_recognition,
            stop_speech_recognition,
            set_tray_language,
        ])
        .setup(|app| {
            // macOS: activate as foreground app (needed when running as raw binary outside .app bundle)
            #[cfg(target_os = "macos")]
            {
                use objc2_app_kit::NSApplication;
                use objc2_app_kit::NSApplicationActivationPolicy;
                use objc2::MainThreadMarker;
                let mtm = MainThreadMarker::new().expect("must be on main thread");
                let ns_app = NSApplication::sharedApplication(mtm);
                ns_app.setActivationPolicy(NSApplicationActivationPolicy::Accessory);
                ns_app.activate();
            }

            let window = app.get_webview_window("main").unwrap();

            // Position window at bottom-right of screen
            {
                use tauri::PhysicalPosition;
                if let Some(monitor) = window.current_monitor().unwrap_or(None) {
                    let screen = monitor.size();
                    let win = window
                        .outer_size()
                        .unwrap_or(tauri::PhysicalSize::new(450, 600));
                    let x = screen.width.saturating_sub(win.width) as i32;
                    let y = screen.height.saturating_sub(win.height) as i32;
                    let _ = window.set_position(PhysicalPosition::new(x, y));
                }
            }

            // No UI tray: single tray lives in ClawSamaCompanion launcher.

            // macOS application menu (top-left menu bar)
            #[cfg(target_os = "macos")]
            {
                use tauri::menu::{MenuBuilder, SubmenuBuilder};

                let app_menu = SubmenuBuilder::new(app, "ClawSamaCompanion by SoUL ver 1.0")
                    .item(&MenuItem::with_id(app, "app_toggle", "표시/숨기기", true, Some("CmdOrCtrl+Shift+H"))?)
                    .item(&MenuItem::with_id(app, "app_settings", "설정", true, Some("CmdOrCtrl+,"))?)
                    .separator()
                    .quit()
                    .build()?;

                let edit_menu = SubmenuBuilder::new(app, "Edit")
                    .undo()
                    .redo()
                    .separator()
                    .cut()
                    .copy()
                    .paste()
                    .select_all()
                    .build()?;

                let menu = MenuBuilder::new(app).item(&app_menu).item(&edit_menu).build()?;
                app.set_menu(menu)?;

                let win = window.clone();
                app.on_menu_event(move |_app, event| {
                    match event.id().as_ref() {
                        "app_toggle" => {
                            if win.is_visible().unwrap_or(false) {
                                let _ = win.hide();
                            } else {
                                let _ = win.show();
                                let _ = win.set_focus();
                            }
                        }
                        "app_settings" => {
                            let _ = win.show();
                            let _ = win.set_focus();
                            let _ = win.emit("open-settings", ());
                        }
                        _ => {}
                    }
                });
            }

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
