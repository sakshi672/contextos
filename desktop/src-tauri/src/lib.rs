//! Context OS desktop shell (Tauri 2, Windows first).
//!
//! Security boundary: the webview only receives narrow, typed command results. The access
//! token lives in the OS credential store (Windows Credential Manager via `keyring`) and is
//! read only here, in Rust, to make API requests. There is no background capture, clipboard
//! monitoring, keylogging, or screen recording: every capture is an explicit user action.

mod api;
mod settings;

use std::sync::Mutex;

use serde::Serialize;
use serde_json::Value;
use tauri::menu::{CheckMenuItem, Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager, PhysicalPosition, State, WebviewWindow, WindowEvent};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt};
use tauri_plugin_clipboard_manager::ClipboardExt;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};
use tauri_plugin_opener::OpenerExt;

use settings::{Settings, ShortcutAction};

pub struct AppState {
    settings: Mutex<Settings>,
    /// Registered shortcuts and what they do; only successfully registered ones are listed.
    shortcuts: Mutex<Vec<(Shortcut, ShortcutAction, String)>>,
    /// Human-readable registration problems, shown in the palette and settings.
    shortcut_errors: Mutex<Vec<String>>,
    client: api::Client,
}

#[derive(Serialize)]
struct Status {
    paired: bool,
    connected: bool,
    email: Option<String>,
    device_name: Option<String>,
    base_url: String,
    private_mode: bool,
    autostart: bool,
    shortcuts: Vec<(String, String)>,
    shortcut_errors: Vec<String>,
    excluded_apps: Vec<String>,
    problem: Option<String>,
}

fn palette(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("palette")
}

/// Show the palette centred on the monitor that contains the mouse cursor, in the given mode.
fn show_palette(app: &AppHandle, mode: &str) {
    let Some(window) = palette(app) else { return };
    if let Ok(cursor) = window.cursor_position() {
        if let Ok(Some(monitor)) = app.monitor_from_point(cursor.x, cursor.y) {
            if let Ok(size) = window.outer_size() {
                let area = monitor.size();
                let origin = monitor.position();
                let x = origin.x + (area.width as i32 - size.width as i32) / 2;
                let y = origin.y + (area.height as i32 - size.height as i32) / 3;
                let _ = window.set_position(PhysicalPosition::new(x, y));
            }
        }
    }
    let _ = window.show();
    let _ = window.unminimize();
    let _ = window.set_focus();
    // `mode` is one of a fixed set of identifiers, never user input.
    let _ = window.eval(&format!("window.__contextosSetMode && window.__contextosSetMode('{mode}')"));
}

fn mode_for(action: ShortcutAction) -> &'static str {
    match action {
        ShortcutAction::Palette | ShortcutAction::Recall => "recall",
        ShortcutAction::Remember => "remember",
        ShortcutAction::Compile => "compile",
        ShortcutAction::Resume => "resume",
    }
}

/// Register every configured shortcut, recording failures instead of replacing anything silently.
fn register_all(app: &AppHandle, state: &AppState) {
    let configured = state.settings.lock().unwrap().shortcuts.clone();
    let mut registered = Vec::new();
    let mut errors = Vec::new();
    for (action, accelerator) in configured {
        match accelerator.parse::<Shortcut>() {
            Ok(shortcut) => match app.global_shortcut().register(shortcut) {
                Ok(()) => registered.push((shortcut, action, accelerator)),
                Err(_) => errors.push(format!("{accelerator} is already used by another app, so it is not active. Choose a different shortcut in Settings.")),
            },
            Err(err) => errors.push(format!("{accelerator} is not a valid shortcut ({err}).")),
        }
    }
    *state.shortcuts.lock().unwrap() = registered;
    *state.shortcut_errors.lock().unwrap() = errors;
}

fn current_status(state: &AppState, connected: bool, problem: Option<String>, autostart: bool) -> Status {
    let settings = state.settings.lock().unwrap();
    Status {
        paired: settings.account_email.is_some() && api::has_token(&settings.base_url),
        connected,
        email: settings.account_email.clone(),
        device_name: settings.device_name.clone(),
        base_url: settings.base_url.clone(),
        private_mode: settings.private_mode,
        autostart,
        shortcuts: state.shortcuts.lock().unwrap().iter().map(|(_, action, accel)| (format!("{action:?}"), accel.clone())).collect(),
        shortcut_errors: state.shortcut_errors.lock().unwrap().clone(),
        excluded_apps: settings.excluded_apps.clone(),
        problem,
    }
}

// Commands (the only surface the webview can call) -------------------------------------------

#[tauri::command]
async fn status(app: AppHandle, state: State<'_, AppState>) -> Result<Status, String> {
    let base = state.settings.lock().unwrap().base_url.clone();
    let (connected, problem) = match state.client.get(&base, "/v1/token/session").await {
        Ok(_) => (true, None),
        Err(err) => (false, Some(err)),
    };
    let autostart = app.autolaunch().is_enabled().unwrap_or(false);
    Ok(current_status(&state, connected, problem, autostart))
}

#[tauri::command]
async fn pair(app: AppHandle, state: State<'_, AppState>, base_url: String, code: String, device_name: String) -> Result<Status, String> {
    let base = settings::validate_base_url(&base_url)?;
    let paired = state.client.pair(&base, code.trim(), device_name.trim()).await?;
    {
        let mut settings = state.settings.lock().unwrap();
        settings.base_url = base;
        settings.account_email = Some(paired.email);
        settings.device_name = Some(paired.device_name);
        settings.save(&app)?;
    }
    status(app, state).await
}

#[tauri::command]
async fn unpair(app: AppHandle, state: State<'_, AppState>) -> Result<Status, String> {
    let base = state.settings.lock().unwrap().base_url.clone();
    // Revoke on the server when reachable; always forget the credential locally.
    let _ = state.client.post(&base, "/v1/token/revoke", &Value::Null).await;
    api::forget_token(&base)?;
    {
        let mut settings = state.settings.lock().unwrap();
        settings.account_email = None;
        settings.device_name = None;
        settings.save(&app)?;
    }
    status(app, state).await
}

#[tauri::command]
async fn search(state: State<'_, AppState>, query: String) -> Result<Value, String> {
    let base = state.settings.lock().unwrap().base_url.clone();
    let path = format!("/v1/token/search?limit=12&q={}", url::form_urlencoded::byte_serialize(query.as_bytes()).collect::<String>());
    state.client.get(&base, &path).await
}

#[tauri::command]
async fn get_memory(state: State<'_, AppState>, id: String) -> Result<Value, String> {
    let id = uuid_like(&id)?;
    let base = state.settings.lock().unwrap().base_url.clone();
    state.client.get(&base, &format!("/v1/token/memories/{id}/preview")).await
}

#[tauri::command]
async fn capture_text(state: State<'_, AppState>, text: String, title: Option<String>, note: Option<String>) -> Result<Value, String> {
    let base = {
        let settings = state.settings.lock().unwrap();
        if settings.private_mode {
            return Err("Private mode is on: capture is paused.".into());
        }
        settings.base_url.clone()
    };
    // Source app and window are not read automatically in this version.
    let body = serde_json::json!({ "text": text, "title": title, "note": note.unwrap_or_default() });
    state.client.post(&base, "/v1/token/captures/text", &body).await
}

#[tauri::command]
async fn compile(state: State<'_, AppState>, objective: String, mode: String) -> Result<Value, String> {
    if !["quick", "balanced", "deep"].contains(&mode.as_str()) {
        return Err("Unknown compile mode".into());
    }
    let base = state.settings.lock().unwrap().base_url.clone();
    let body = serde_json::json!({ "objective": objective, "mode": mode, "destination": "generic_ai" });
    state.client.post(&base, "/v1/token/context/compile", &body).await
}

#[tauri::command]
async fn resume(state: State<'_, AppState>) -> Result<Value, String> {
    let base = state.settings.lock().unwrap().base_url.clone();
    state.client.get(&base, "/v1/token/sessions/resume").await
}

/// Save a work-session checkpoint the user typed in the palette (refused in private mode).
#[tauri::command]
async fn checkpoint(state: State<'_, AppState>, objective: String, reason: String, completed: Vec<String>,
                    next_steps: Vec<String>, open_questions: Vec<String>) -> Result<Value, String> {
    let base = {
        let settings = state.settings.lock().unwrap();
        if settings.private_mode {
            return Err("Private mode is on: capture is paused.".into());
        }
        settings.base_url.clone()
    };
    let body = serde_json::json!({ "objective": objective, "checkpoint_reason": reason, "completed": completed,
                                   "next_steps": next_steps, "open_questions": open_questions, "end_session": true });
    state.client.post(&base, "/v1/token/sessions", &body).await
}

#[tauri::command]
fn copy_to_clipboard(app: AppHandle, text: String) -> Result<(), String> {
    app.clipboard().write_text(text).map_err(|err| err.to_string())
}

#[tauri::command]
fn open_url(app: AppHandle, url: String) -> Result<(), String> {
    let parsed = url::Url::parse(&url).map_err(|_| "Not a valid URL".to_string())?;
    if !matches!(parsed.scheme(), "http" | "https") {
        return Err("Only http and https links can be opened".into());
    }
    app.opener().open_url(parsed.as_str(), None::<&str>).map_err(|err| err.to_string())
}

#[tauri::command]
fn hide_palette(app: AppHandle) {
    if let Some(window) = palette(&app) {
        let _ = window.hide();
    }
}

#[tauri::command]
fn set_private_mode(app: AppHandle, state: State<'_, AppState>, enabled: bool) -> Result<bool, String> {
    let mut settings = state.settings.lock().unwrap();
    settings.private_mode = enabled;
    settings.save(&app)?;
    Ok(enabled)
}

#[tauri::command]
fn set_autostart(app: AppHandle, enabled: bool) -> Result<bool, String> {
    let manager = app.autolaunch();
    let result = if enabled { manager.enable() } else { manager.disable() };
    result.map_err(|err| err.to_string())?;
    manager.is_enabled().map_err(|err| err.to_string())
}

#[tauri::command]
fn set_excluded_apps(app: AppHandle, state: State<'_, AppState>, apps: Vec<String>) -> Result<Vec<String>, String> {
    let mut settings = state.settings.lock().unwrap();
    settings.excluded_apps = apps.into_iter().map(|value| value.trim().to_string()).filter(|value| !value.is_empty()).take(100).collect();
    settings.save(&app)?;
    Ok(settings.excluded_apps.clone())
}

/// Change one shortcut. The new one is registered first; if that fails, the working one is kept.
#[tauri::command]
fn set_shortcut(app: AppHandle, state: State<'_, AppState>, action: ShortcutAction, accelerator: String) -> Result<Status, String> {
    let new: Shortcut = accelerator.parse().map_err(|err| format!("{accelerator} is not a valid shortcut ({err})"))?;
    if state.shortcuts.lock().unwrap().iter().any(|(existing, other, _)| existing.id() == new.id() && *other != action) {
        return Err(format!("{accelerator} is already used by another Context OS action"));
    }
    app.global_shortcut().register(new).map_err(|_| format!("{accelerator} is already used by another app; the previous shortcut is still active."))?;
    {
        let mut registered = state.shortcuts.lock().unwrap();
        if let Some(position) = registered.iter().position(|(_, other, _)| *other == action) {
            let (old, _, _) = registered.remove(position);
            if old.id() != new.id() {
                let _ = app.global_shortcut().unregister(old);
            }
        }
        registered.push((new, action, accelerator.clone()));
    }
    {
        let mut settings = state.settings.lock().unwrap();
        settings.shortcuts.retain(|(other, _)| *other != action);
        settings.shortcuts.push((action, accelerator));
        settings.save(&app)?;
    }
    let autostart = app.autolaunch().is_enabled().unwrap_or(false);
    Ok(current_status(&state, false, None, autostart))
}

fn uuid_like(value: &str) -> Result<String, String> {
    let ok = value.len() == 36 && value.chars().all(|c| c.is_ascii_hexdigit() || c == '-');
    if ok { Ok(value.to_string()) } else { Err("Invalid memory id".into()) }
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, None))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    if event.state() != ShortcutState::Pressed {
                        return;
                    }
                    let action = app.state::<AppState>().shortcuts.lock().unwrap().iter()
                        .find(|(registered, _, _)| registered.id() == shortcut.id()).map(|(_, action, _)| *action);
                    if let Some(action) = action {
                        show_palette(app, mode_for(action));
                    }
                })
                .build(),
        )
        .setup(|app| {
            let handle = app.handle().clone();
            let settings = Settings::load(&handle);
            app.manage(AppState {
                settings: Mutex::new(settings),
                shortcuts: Mutex::new(Vec::new()),
                shortcut_errors: Mutex::new(Vec::new()),
                client: api::Client::new(),
            });
            register_all(&handle, &app.state::<AppState>());

            let open = MenuItem::with_id(app, "open", "Open Context OS", true, None::<&str>)?;
            let paused = app.state::<AppState>().settings.lock().unwrap().private_mode;
            let pause = CheckMenuItem::with_id(app, "pause", "Pause capture (private mode)", true, paused, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &pause, &quit])?;
            let pause_item = pause.clone();
            let mut tray = TrayIconBuilder::with_id("main").tooltip("Context OS").menu(&menu).on_menu_event(move |app, event| {
                match event.id.as_ref() {
                    "open" => show_palette(app, "recall"),
                    "pause" => {
                        let state = app.state::<AppState>();
                        let mut settings = state.settings.lock().unwrap();
                        settings.private_mode = !settings.private_mode;
                        let _ = pause_item.set_checked(settings.private_mode);
                        let _ = settings.save(app);
                    }
                    "quit" => app.exit(0),
                    _ => {}
                }
            });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the palette hides it to the tray; only Quit exits.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .invoke_handler(tauri::generate_handler![
            status, pair, unpair, search, get_memory, capture_text, compile, resume, checkpoint, copy_to_clipboard, open_url,
            hide_palette, set_private_mode, set_autostart, set_excluded_apps, set_shortcut
        ])
        .run(tauri::generate_context!())
        .expect("error while running Context OS desktop");
}
