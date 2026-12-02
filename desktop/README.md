# Context OS desktop (Windows first, Tauri 2)

A tray utility with a keyboard-first palette: **Recall** (search and preview), **Remember** (save a note or text you paste yourself), **Resume** (where you left off, plus a quick checkpoint form), **Compile** (build a context packet, review it, then copy it as Markdown), and **Settings**. It never captures in the background, monitors the clipboard, logs keys, or records the screen. Every capture is something you type or paste and confirm.

> **Status (3 December 2026):** built and run on Windows 11 with Rust 1.100.1 (stable MSVC), Visual Studio 2022 Build Tools 17.14 (MSVC 14.44, Windows SDK 10.0.26100), WebView2 158, and the project-local Tauri CLI 2.13.0. The Rust shell compiled without errors or warnings on its first build. `tauri build` produced `Context OS_0.1.0_x64_en-US.msi` (4.7 MiB) and `Context OS_0.1.0_x64-setup.exe` (3.2 MiB); neither was installed.
>
> **Checked automatically on the running app** (palette driven through WebView2 DevTools, `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=…`; window and keys through Win32 calls):
> - `Ctrl+Shift+Space` shows and focuses the palette; `Esc` hides it; closing the window hides it while the process keeps running.
> - Pairing with a code from the web app works, and the credential appears in Credential Manager.
> - The palette DOM and storage never contain the token, and the webview made no requests to the API.
> - Recall search and preview, Remember save, and private mode blocking capture all work.
> - Compile works; copy stays disabled until the review box is ticked, and the copied Markdown has numbered sources.
> - Resume and a palette checkpoint work.
> - Autostart adds and removes its `HKCU\…\Run` entry.
> - `open_url` refuses `file:` and `javascript:` links.
> - Unpair revokes the token and removes the credential.
> - With another process holding `Ctrl+Shift+Space`, the app shows a conflict message and keeps its other shortcuts; reassigning a shortcut to a taken combination keeps the old one.
>
> **Still needs a person at the screen:** clicking the tray menu items (Open, Pause capture, Quit), multi-monitor placement, display scaling at 125–200%, and whether focus returns to the previous app after `Esc`. In `tauri dev`, the first window load can occasionally race the Vite dev server and show a blank palette; reloading fixes it. Release builds embed the UI, so this does not apply there.

## How it fits together

- `desktop/src/` is the palette UI, a separate Vite entry. It reuses the dashboard's theme tokens (`src/theme-tokens.css`, `src/views.css`, `src/theme.ts`). It calls only these typed Rust commands: `pair`, `unpair`, `status`, `search`, `get_memory`, `capture_text`, `compile`, `resume`, `checkpoint`, `copy_to_clipboard`, `open_url` (http/https only), `hide_palette`, `set_private_mode`, `set_autostart`, `set_excluded_apps`, `set_shortcut`. It uses Tauri's IPC directly, so there is no `@tauri-apps/api` dependency.
- `desktop/src-tauri/` is the Rust shell:
  - **Tray menu:** Open, Pause capture (private mode), Quit. Closing the palette hides it; Quit exits.
  - **Global shortcuts** (official `tauri-plugin-global-shortcut`): `Ctrl+Shift+Space` palette, `Ctrl+Shift+S` Remember, `Ctrl+Shift+R` Recall, `Ctrl+Shift+I` Compile, and `Ctrl+Shift+J` Resume. A failed registration is shown in the palette status bar. Changing a shortcut registers the new one first and keeps the working one if that fails.
  - **Palette window:** frameless and always on top, centred on the monitor under the cursor. `Esc` hides it, and Windows normally returns focus to the previous window.
  - **Start at sign-in:** off by default (official `tauri-plugin-autostart`).
  - **Credential:** after pairing, the access token is stored in **Windows Credential Manager** (service "Context OS desktop", one entry per server URL) through the `keyring` crate. Only Rust reads it, to call the API with `reqwest`; the webview never receives it.
  - **Server address:** must be `https://`, except `http://127.0.0.1` or `localhost` for development.
  - **Local settings:** settings, private mode, shortcuts, and the app exclusion list live in `settings.json` in the app config folder. The exclusion list is stored now and will be applied when active-context capture exists.
- **Server side** (already built and tested):
  - `POST /v1/desktop/pairings` (web session) creates a one-use code valid for 10 minutes.
  - `POST /v1/desktop/pair` exchanges the code and a device name for a desktop token: scopes read, capture, and compile; 90 days.
  - Palette routes: `GET /v1/token/search`, `GET /v1/token/memories/{id}/preview`, `POST /v1/token/captures/text`, `POST /v1/token/context/compile`, `GET /v1/token/sessions/resume`, `POST /v1/token/sessions` (checkpoint), and `POST /v1/token/revoke` (used by Unpair).
  - Desktop devices appear, and can be revoked, under Settings → Access tokens in the web app.

## Prerequisites (one time, on Windows)

1. **Rust** via [rustup](https://rustup.rs/), using the stable MSVC toolchain: `rustup default stable-x86_64-pc-windows-msvc`.
2. **Visual Studio 2022 Build Tools** with the **"Desktop development with C++"** workload (MSVC v143 and a Windows 10/11 SDK).
3. **Microsoft Edge WebView2 Runtime.** It is already installed on this machine (version 158).
4. **Node.js 20+.** This machine has 22.14.
5. **Tauri CLI**: already a project dev dependency (`@tauri-apps/cli` 2.x), so `npm install` provides it. `tauri build` downloads WiX and NSIS into its own cache the first time it bundles.

## Build and run

From the repository root:

```
npm install
npm run desktop:build              # palette UI only (works without Rust)
cd desktop
npx tauri dev        # palette dev server + debug app
npx tauri build      # release exe + MSI + NSIS installer in src-tauri/target/release/bundle
```

You can also run the Tauri commands from `desktop/src-tauri` with `cargo tauri dev` after installing the CLI. `dev` starts the palette dev server on port 5174. For a local server, run the API (`python -m backend.contextos.local_db serve`, port 8766), then pair using a code from the web app (Settings → Access tokens → Pair desktop app).

## Manual verification checklist (Windows)

Tick these in `IMPLEMENTATION_CHECKLIST.md` only after doing them on a real build.

- [ ] **Tray:** the icon appears. Open shows the palette. "Pause capture" toggles private mode, and Remember is then refused. Quit exits the process.
- [ ] **Close:** closing or pressing Esc hides the palette and the process keeps running. Focus returns to the previously active window.
- [ ] **Shortcuts:** each default opens the right mode. While another app holds `Ctrl+Shift+Space`, a visible error appears and nothing else is registered silently. Changing a shortcut to a taken combination keeps the old one working.
- [ ] **Multi-monitor:** the palette opens centred on the monitor under the cursor, including monitors at negative coordinates.
- [ ] **DPI:** the layout is correct at 100%, 150%, and 200% scaling and when moved between monitors with different scaling.
- [ ] **Credential store:** after pairing, Windows Credential Manager → Windows Credentials shows "Context OS desktop" for the server URL. The token never appears in DevTools (window, localStorage, network). After Unpair, the entry is gone.
- [ ] **Pairing:** a code works once. An expired code is refused with a clear message, and the device name appears in the web app's token list.
- [ ] **Revoke:** revoking the device in the web app makes the status bar show "Not connected" and blocks search, capture, and compile.
- [ ] **Recall:** arrow keys and Enter work. The preview shows text, related memories, and trust labels (superseded or unconfirmed). Open source only opens http(s) links.
- [ ] **Remember:** Ctrl+Enter saves, and the memory appears in the web app with "Captured from desktop app …".
- [ ] **Resume and Checkpoint:** `Ctrl+Shift+J` shows the latest session with cited items. Links open only on click. A checkpoint saved in the palette appears in the web app's Work sessions, and private mode blocks it.
- [ ] **Compile:** the packet shows; Copy stays disabled until you tick the review box and while possible secrets are present. The pasted Markdown has numbered sources.
- [ ] **Autostart:** off by default. When turned on, the app starts at sign-in; when turned off, it no longer does.
- [ ] **Themes:** Light, Dark, and Match system follow the setting.
- [ ] **Network:** a non-https remote server address is refused, and API calls show up only from the Rust process.
