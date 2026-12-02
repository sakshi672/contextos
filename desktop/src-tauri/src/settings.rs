//! Local, non-secret settings stored as JSON in the app config directory.

use std::fs;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ShortcutAction {
    Palette,
    Remember,
    Recall,
    Compile,
    Resume,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub base_url: String,
    pub account_email: Option<String>,
    pub device_name: Option<String>,
    /// Pauses every capture action (also toggled from the tray).
    pub private_mode: bool,
    /// Apps whose windows must never be used as capture context (applied once active context exists).
    pub excluded_apps: Vec<String>,
    pub shortcuts: Vec<(ShortcutAction, String)>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            base_url: "http://127.0.0.1:8766".into(),
            account_email: None,
            device_name: None,
            private_mode: false,
            excluded_apps: Vec::new(),
            shortcuts: vec![
                (ShortcutAction::Palette, "Ctrl+Shift+Space".into()),
                (ShortcutAction::Remember, "Ctrl+Shift+S".into()),
                (ShortcutAction::Recall, "Ctrl+Shift+R".into()),
                (ShortcutAction::Compile, "Ctrl+Shift+I".into()),
                (ShortcutAction::Resume, "Ctrl+Shift+J".into()),
            ],
        }
    }
}

impl Settings {
    fn path(app: &AppHandle) -> Option<std::path::PathBuf> {
        app.path().app_config_dir().ok().map(|dir| dir.join("settings.json"))
    }

    pub fn load(app: &AppHandle) -> Self {
        let mut settings: Self = Self::path(app)
            .and_then(|path| fs::read_to_string(path).ok())
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default();
        // Settings saved by an older version get defaults for actions added since.
        for (action, accelerator) in Self::default().shortcuts {
            if !settings.shortcuts.iter().any(|(existing, _)| *existing == action) {
                settings.shortcuts.push((action, accelerator));
            }
        }
        settings
    }

    pub fn save(&self, app: &AppHandle) -> Result<(), String> {
        let path = Self::path(app).ok_or("No settings directory")?;
        if let Some(dir) = path.parent() {
            fs::create_dir_all(dir).map_err(|err| err.to_string())?;
        }
        fs::write(path, serde_json::to_string_pretty(self).map_err(|err| err.to_string())?).map_err(|err| err.to_string())
    }
}

/// HTTPS is required except for a local development server on this machine.
pub fn validate_base_url(value: &str) -> Result<String, String> {
    let parsed = url::Url::parse(value.trim()).map_err(|_| "Enter the Context OS server address, for example https://contextos.example.com".to_string())?;
    let local = matches!(parsed.host_str(), Some("127.0.0.1") | Some("localhost") | Some("[::1]"));
    match parsed.scheme() {
        "https" => {}
        "http" if local => {}
        _ => return Err("Use https:// (plain http is allowed only for 127.0.0.1 during development)".into()),
    }
    if parsed.username() != "" || parsed.password().is_some() {
        return Err("The server address must not contain credentials".into());
    }
    Ok(parsed.as_str().trim_end_matches('/').to_string())
}
