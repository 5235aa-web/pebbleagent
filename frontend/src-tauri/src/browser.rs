use serde::Serialize;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use tauri::{
    webview::PageLoadEvent, AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, Webview,
    WebviewBuilder, WebviewUrl,
};
use tokio::sync::{oneshot, Notify};

const DEFAULT_HOME_URL: &str = "https://www.google.com/?hl=en";

struct TabLoadSync {
    load_gen: AtomicU64,
    load_notify: Notify,
}

impl TabLoadSync {
    fn new() -> Self {
        Self {
            load_gen: AtomicU64::new(0),
            load_notify: Notify::new(),
        }
    }
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserTabInfo {
    pub tab_id: String,
    pub label: String,
    pub url: String,
    pub title: String,
    pub loading: bool,
    pub can_go_back: bool,
    pub can_go_forward: bool,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserStateEvent {
    pub active_tab_id: String,
    pub tabs: Vec<BrowserTabInfo>,
    pub url: String,
    pub title: String,
    pub loading: bool,
    pub can_go_back: bool,
    pub can_go_forward: bool,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserInfo {
    pub tab_id: String,
    pub active_tab_id: String,
    pub tabs: Vec<BrowserTabInfo>,
    pub url: String,
    pub title: String,
    pub can_go_back: bool,
    pub can_go_forward: bool,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserScreenshotResult {
    pub tab_id: String,
    pub url: String,
    pub title: String,
    pub mime: String,
    pub base64: String,
    pub byte_len: usize,
    pub width: u32,
    pub height: u32,
}

pub struct BrowserManager {
    next_tab_seq: AtomicU64,
    tabs: Mutex<Vec<BrowserTabInfo>>,
    active_tab_id: Mutex<Option<String>>,
    load_syncs: Mutex<HashMap<String, Arc<TabLoadSync>>>,
    panel_visible: AtomicBool,
    panel_bounds: Mutex<(f64, f64, f64, f64)>,
}

impl Default for BrowserManager {
    fn default() -> Self {
        Self {
            next_tab_seq: AtomicU64::new(1),
            tabs: Mutex::new(Vec::new()),
            active_tab_id: Mutex::new(None),
            load_syncs: Mutex::new(HashMap::new()),
            panel_visible: AtomicBool::new(false),
            panel_bounds: Mutex::new((0.0, 0.0, 1280.0, 800.0)),
        }
    }
}

fn resolve_profile_dir() -> PathBuf {
    let home = std::env::var("PEBBLE_HOME")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .or_else(|| std::env::var("USERPROFILE").ok())
        .or_else(|| std::env::var("HOME").ok())
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    let dir = home.join(".pebble").join("browser_profile");
    let _ = std::fs::create_dir_all(&dir);
    dir
}

fn percent_encode_query(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for b in input.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char);
            }
            b' ' => out.push('+'),
            _ => out.push_str(&format!("%{:02X}", b)),
        }
    }
    out
}

fn normalize_url(raw: &str) -> Result<tauri::Url, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return tauri::Url::parse(DEFAULT_HOME_URL).map_err(|e| e.to_string());
    }
    let candidate = if trimmed.starts_with("http://")
        || trimmed.starts_with("https://")
        || trimmed == "about:blank"
    {
        trimmed.to_string()
    } else if trimmed.contains('.') && !trimmed.contains(' ') {
        format!("https://{}", trimmed)
    } else {
        // Bare search keywords typed into the address bar go to Google.
        let encoded = percent_encode_query(trimmed);
        format!("https://www.google.com/search?q={}&hl=en", encoded)
    };
    let parsed = tauri::Url::parse(&candidate).map_err(|e| format!("Invalid URL: {}", e))?;
    match parsed.scheme() {
        "http" | "https" | "about" => Ok(parsed),
        other => Err(format!("Unsupported URL scheme: {}", other)),
    }
}

#[cfg(windows)]
fn query_nav_caps(wv: &Webview, fallback_title: &str) -> (String, bool, bool) {
    use std::sync::mpsc;
    let (tx, rx) = mpsc::channel();
    let res = wv.with_webview(move |platform| {
        let mut title = String::new();
        let mut back = false;
        let mut fwd = false;
        unsafe {
            if let Ok(core) = platform.controller().CoreWebView2() {
                let mut pw = windows_core::PWSTR::null();
                if core.DocumentTitle(&mut pw).is_ok() && !pw.is_null() {
                    title = webview2_com::take_pwstr(pw);
                }
                let mut b = windows_core::BOOL(0);
                if core.CanGoBack(&mut b).is_ok() {
                    back = b.as_bool();
                }
                let mut f = windows_core::BOOL(0);
                if core.CanGoForward(&mut f).is_ok() {
                    fwd = f.as_bool();
                }
            }
        }
        let _ = tx.send((title, back, fwd));
    });
    if res.is_ok() {
        if let Ok(tuple) = rx.recv_timeout(std::time::Duration::from_millis(80)) {
            return tuple;
        }
    }
    (fallback_title.to_string(), false, false)
}

#[cfg(not(windows))]
fn query_nav_caps(_wv: &Webview, fallback_title: &str) -> (String, bool, bool) {
    (fallback_title.to_string(), false, false)
}

fn get_tab_sync(mgr: &BrowserManager, tab_id: &str) -> Arc<TabLoadSync> {
    if let Ok(mut map) = mgr.load_syncs.lock() {
        return map
            .entry(tab_id.to_string())
            .or_insert_with(|| Arc::new(TabLoadSync::new()))
            .clone();
    }
    Arc::new(TabLoadSync::new())
}

fn snapshot_state(app: &AppHandle) -> BrowserStateEvent {
    let mgr = app.state::<BrowserManager>();
    let tabs = mgr.tabs.lock().map(|g| g.clone()).unwrap_or_default();
    let active_id = mgr
        .active_tab_id
        .lock()
        .ok()
        .and_then(|g| g.clone())
        .or_else(|| tabs.first().map(|t| t.tab_id.clone()))
        .unwrap_or_default();
    let active_tab = tabs.iter().find(|t| t.tab_id == active_id).or_else(|| tabs.first());
    BrowserStateEvent {
        active_tab_id: active_id,
        url: active_tab.map(|t| t.url.clone()).unwrap_or_default(),
        title: active_tab.map(|t| t.title.clone()).unwrap_or_default(),
        loading: active_tab.map(|t| t.loading).unwrap_or(false),
        can_go_back: active_tab.map(|t| t.can_go_back).unwrap_or(false),
        can_go_forward: active_tab.map(|t| t.can_go_forward).unwrap_or(false),
        tabs,
    }
}

fn to_browser_info(tab_id: &str, state: BrowserStateEvent) -> BrowserInfo {
    let target = state
        .tabs
        .iter()
        .find(|t| t.tab_id == tab_id)
        .cloned()
        .unwrap_or(BrowserTabInfo {
            tab_id: tab_id.to_string(),
            label: String::new(),
            url: state.url.clone(),
            title: state.title.clone(),
            loading: state.loading,
            can_go_back: state.can_go_back,
            can_go_forward: state.can_go_forward,
        });
    BrowserInfo {
        tab_id: target.tab_id,
        active_tab_id: state.active_tab_id,
        tabs: state.tabs,
        url: target.url,
        title: target.title,
        can_go_back: target.can_go_back,
        can_go_forward: target.can_go_forward,
    }
}

fn emit_browser_state(app: &AppHandle) {
    let payload = snapshot_state(app);
    let _ = app.emit_to("main", "browser:state", payload);
}

fn update_tab_from_webview(app: &AppHandle, tab_id: &str, wv: &Webview, loading: Option<bool>) {
    let mgr = app.state::<BrowserManager>();
    let fallback_title = mgr
        .tabs
        .lock()
        .ok()
        .and_then(|g| g.iter().find(|t| t.tab_id == tab_id).map(|t| t.title.clone()))
        .unwrap_or_default();
    let cur_url = wv.url().map(|u| u.to_string()).unwrap_or_default();
    let (title, can_go_back, can_go_forward) = query_nav_caps(wv, &fallback_title);

    if let Ok(mut tabs) = mgr.tabs.lock() {
        if let Some(tab) = tabs.iter_mut().find(|t| t.tab_id == tab_id) {
            if !cur_url.is_empty() {
                tab.url = cur_url;
            }
            if !title.is_empty() {
                tab.title = title;
            }
            if let Some(is_loading) = loading {
                tab.loading = is_loading;
            }
            tab.can_go_back = can_go_back;
            tab.can_go_forward = can_go_forward;
        }
    }
    emit_browser_state(app);
}

fn apply_visibility_and_bounds(app: &AppHandle) -> Result<(), String> {
    let mgr = app.state::<BrowserManager>();
    let visible = mgr.panel_visible.load(Ordering::SeqCst);
    let (x, y, width, height) = mgr
        .panel_bounds
        .lock()
        .map(|g| *g)
        .unwrap_or((0.0, 0.0, 1280.0, 800.0));
    let active_id = mgr
        .active_tab_id
        .lock()
        .ok()
        .and_then(|g| g.clone())
        .unwrap_or_default();
    let tabs = mgr.tabs.lock().map(|g| g.clone()).unwrap_or_default();

    for tab in &tabs {
        if let Some(wv) = app.get_webview(&tab.label) {
            if visible && tab.tab_id == active_id {
                wv.set_bounds(tauri::Rect {
                    position: LogicalPosition::new(x, y).into(),
                    size: LogicalSize::new(width.max(120.0), height.max(120.0)).into(),
                })
                .map_err(|e| e.to_string())?;
                wv.show().map_err(|e| e.to_string())?;
            } else {
                let _ = wv.hide();
            }
        }
    }
    Ok(())
}

fn create_tab(app: &AppHandle, initial_url: Option<&str>, activate: bool) -> Result<(String, Webview), String> {
    let main_window = app
        .get_window("main")
        .ok_or_else(|| "main window not found".to_string())?;
    let mgr = app.state::<BrowserManager>();
    let seq = mgr.next_tab_seq.fetch_add(1, Ordering::SeqCst);
    let tab_id = format!("tab-{}", seq);
    let label = format!("embedded-browser-{}", tab_id);

    let target_url = normalize_url(initial_url.unwrap_or(DEFAULT_HOME_URL))?;
    let initial_url_str = target_url.to_string();
    let profile_dir = resolve_profile_dir();
    let sync = get_tab_sync(&mgr, &tab_id);

    let tab_id_nav = tab_id.clone();
    let app_for_nav = app.clone();
    let tab_id_load = tab_id.clone();
    let app_for_load = app.clone();
    let sync_for_load = sync.clone();
    let app_for_newwin = app.clone();

    let builder = WebviewBuilder::new(&label, WebviewUrl::External(target_url))
        .data_directory(profile_dir)
        .on_navigation(move |url| {
            let allowed = matches!(url.scheme(), "http" | "https" | "about");
            if allowed {
                if let Some(mgr) = app_for_nav.try_state::<BrowserManager>() {
                    if let Ok(mut tabs) = mgr.tabs.lock() {
                        if let Some(t) = tabs.iter_mut().find(|t| t.tab_id == tab_id_nav) {
                            t.url = url.to_string();
                        }
                    }
                }
            }
            allowed
        })
        .on_page_load(move |wv, payload| {
            let is_started = matches!(payload.event(), PageLoadEvent::Started);
            if !is_started {
                sync_for_load.load_gen.fetch_add(1, Ordering::SeqCst);
                sync_for_load.load_notify.notify_waiters();
            }
            update_tab_from_webview(&app_for_load, &tab_id_load, &wv, Some(is_started));
        })
        .on_new_window(move |url, _features| {
            // Open target="_blank" popups in a new embedded tab and focus it.
            if matches!(url.scheme(), "http" | "https") {
                let target = url.to_string();
                let handle = app_for_newwin.clone();
                tauri::async_runtime::spawn(async move {
                    if create_tab(&handle, Some(&target), true).is_ok() {
                        let _ = apply_visibility_and_bounds(&handle);
                        emit_browser_state(&handle);
                    }
                });
            }
            tauri::webview::NewWindowResponse::Deny
        });

    let (x, y, w, h) = mgr
        .panel_bounds
        .lock()
        .map(|g| *g)
        .unwrap_or((0.0, 0.0, 1280.0, 800.0));
    let child = main_window
        .add_child(
            builder,
            LogicalPosition::new(x, y),
            LogicalSize::new(w.max(120.0), h.max(120.0)),
        )
        .map_err(|e| format!("Failed to create embedded browser tab: {}", e))?;

    if let Ok(mut tabs) = mgr.tabs.lock() {
        tabs.push(BrowserTabInfo {
            tab_id: tab_id.clone(),
            label,
            url: initial_url_str,
            title: "New Tab".to_string(),
            loading: true,
            can_go_back: false,
            can_go_forward: false,
        });
    }
    if activate || mgr.active_tab_id.lock().map(|g| g.is_none()).unwrap_or(true) {
        if let Ok(mut active) = mgr.active_tab_id.lock() {
            *active = Some(tab_id.clone());
        }
    }

    let _ = apply_visibility_and_bounds(app);
    emit_browser_state(app);
    Ok((tab_id, child))
}

fn resolve_target_tab(
    app: &AppHandle,
    tab_id: Option<&str>,
    initial_url: Option<&str>,
) -> Result<(String, Webview), String> {
    let mgr = app.state::<BrowserManager>();
    let requested = tab_id.map(|s| s.trim()).filter(|s| !s.is_empty());

    if let Some(tid) = requested {
        let label = mgr
            .tabs
            .lock()
            .ok()
            .and_then(|g| g.iter().find(|t| t.tab_id == tid).map(|t| t.label.clone()))
            .ok_or_else(|| format!("Tab not found: {}", tid))?;
        let wv = app
            .get_webview(&label)
            .ok_or_else(|| format!("Webview missing for tab: {}", tid))?;
        return Ok((tid.to_string(), wv));
    }

    let active_pair = {
        let active_id = mgr.active_tab_id.lock().ok().and_then(|g| g.clone());
        let tabs = mgr.tabs.lock().ok();
        match (active_id, tabs) {
            (Some(aid), Some(list)) => list
                .iter()
                .find(|t| t.tab_id == aid)
                .or_else(|| list.first())
                .map(|t| (t.tab_id.clone(), t.label.clone())),
            (None, Some(list)) => list.first().map(|t| (t.tab_id.clone(), t.label.clone())),
            _ => None,
        }
    };

    if let Some((tid, label)) = active_pair {
        if let Some(wv) = app.get_webview(&label) {
            return Ok((tid, wv));
        }
    }

    create_tab(app, initial_url, true)
}

#[tauri::command]
pub async fn browser_ensure(
    app: AppHandle,
    url: Option<String>,
    tab_id: Option<String>,
) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), url.as_deref())?;
    update_tab_from_webview(&app, &tid, &wv, None);
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_set_bounds(
    app: AppHandle,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
    visible: bool,
) -> Result<(), String> {
    let mgr = app.state::<BrowserManager>();
    mgr.panel_visible.store(visible, Ordering::SeqCst);
    if visible {
        if let Ok(mut bounds) = mgr.panel_bounds.lock() {
            *bounds = (x, y, width.max(120.0), height.max(120.0));
        }
        let _ = resolve_target_tab(&app, None, None)?;
    }
    apply_visibility_and_bounds(&app)
}

#[tauri::command]
pub async fn browser_new_tab(
    app: AppHandle,
    url: Option<String>,
    activate: Option<bool>,
) -> Result<BrowserInfo, String> {
    let should_activate = activate.unwrap_or(true);
    let (tid, wv) = create_tab(&app, url.as_deref(), should_activate)?;
    if url.as_deref().map(|s| !s.trim().is_empty()).unwrap_or(false) {
        let mgr = app.state::<BrowserManager>();
        let sync = get_tab_sync(&mgr, &tid);
        let deadline = tokio::time::Instant::now() + std::time::Duration::from_millis(8_000);
        while sync.load_gen.load(Ordering::SeqCst) == 0 {
            let now = tokio::time::Instant::now();
            if now >= deadline {
                break;
            }
            let _ = tokio::time::timeout(deadline - now, sync.load_notify.notified()).await;
        }
        tokio::time::sleep(std::time::Duration::from_millis(300)).await;
    }
    update_tab_from_webview(&app, &tid, &wv, None);
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_switch_tab(app: AppHandle, tab_id: String) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, Some(&tab_id), None)?;
    let mgr = app.state::<BrowserManager>();
    if let Ok(mut active) = mgr.active_tab_id.lock() {
        *active = Some(tid.clone());
    }
    apply_visibility_and_bounds(&app)?;
    update_tab_from_webview(&app, &tid, &wv, None);
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_close_tab(app: AppHandle, tab_id: String) -> Result<BrowserInfo, String> {
    let mgr = app.state::<BrowserManager>();
    let target_label = {
        let mut tabs = mgr.tabs.lock().map_err(|e| e.to_string())?;
        let idx = tabs
            .iter()
            .position(|t| t.tab_id == tab_id)
            .ok_or_else(|| format!("Tab not found: {}", tab_id))?;
        let removed = tabs.remove(idx);

        let next_active = {
            let cur_active = mgr.active_tab_id.lock().ok().and_then(|g| g.clone());
            if cur_active.as_deref() == Some(tab_id.as_str()) {
                if idx < tabs.len() {
                    Some(tabs[idx].tab_id.clone())
                } else {
                    tabs.last().map(|t| t.tab_id.clone())
                }
            } else {
                cur_active
            }
        };
        if let Ok(mut active) = mgr.active_tab_id.lock() {
            *active = next_active;
        }
        removed.label
    };

    if let Ok(mut map) = mgr.load_syncs.lock() {
        map.remove(&tab_id);
    }
    if let Some(wv) = app.get_webview(&target_label) {
        let _ = wv.close();
    }

    // Ensure at least one tab remains when all tabs are closed.
    let (next_tid, next_wv) = resolve_target_tab(&app, None, None)?;
    apply_visibility_and_bounds(&app)?;
    update_tab_from_webview(&app, &next_tid, &next_wv, None);
    Ok(to_browser_info(&next_tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_list_tabs(app: AppHandle) -> Result<BrowserStateEvent, String> {
    let _ = resolve_target_tab(&app, None, None)?;
    Ok(snapshot_state(&app))
}

#[tauri::command]
pub async fn browser_navigate(
    app: AppHandle,
    url: String,
    wait_ms: Option<u64>,
    tab_id: Option<String>,
) -> Result<BrowserInfo, String> {
    let parsed = normalize_url(&url)?;
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    let mgr = app.state::<BrowserManager>();
    let sync = get_tab_sync(&mgr, &tid);
    let before_gen = sync.load_gen.load(Ordering::SeqCst);

    wv.navigate(parsed)
        .map_err(|e| format!("Navigate failed: {}", e))?;

    let deadline = tokio::time::Instant::now() + std::time::Duration::from_millis(15_000);
    loop {
        if sync.load_gen.load(Ordering::SeqCst) > before_gen {
            break;
        }
        let now = tokio::time::Instant::now();
        if now >= deadline {
            break;
        }
        let _ = tokio::time::timeout(deadline - now, sync.load_notify.notified()).await;
    }

    let settle = wait_ms.unwrap_or(450).min(5_000);
    if settle > 0 {
        tokio::time::sleep(std::time::Duration::from_millis(settle)).await;
    }

    update_tab_from_webview(&app, &tid, &wv, Some(false));
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_eval(
    app: AppHandle,
    script: String,
    tab_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let (_tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    eval_in_webview(&wv, &script).await
}

#[tauri::command]
pub async fn browser_cdp(
    app: AppHandle,
    method: String,
    params: Option<serde_json::Value>,
    tab_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let m = method.trim().to_string();
    if m.is_empty() {
        return Err("CDP method cannot be empty".to_string());
    }
    let (_tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    let params_json = match params {
        Some(v) if !v.is_null() => serde_json::to_string(&v).map_err(|e| e.to_string())?,
        _ => "{}".to_string(),
    };
    call_cdp_in_webview(&wv, &m, &params_json).await
}

fn parse_png_dimensions(bytes: &[u8]) -> (u32, u32) {
    const PNG_SIG: &[u8; 8] = b"\x89PNG\r\n\x1a\n";
    if bytes.len() >= 24 && &bytes[0..8] == PNG_SIG {
        let width = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
        let height = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
        return (width, height);
    }
    (0, 0)
}

#[tauri::command]
pub async fn browser_screenshot(
    app: AppHandle,
    tab_id: Option<String>,
) -> Result<BrowserScreenshotResult, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    let png_bytes = capture_preview_png(&wv).await?;
    let (width, height) = parse_png_dimensions(&png_bytes);
    use base64::Engine;
    let b64 = base64::engine::general_purpose::STANDARD.encode(&png_bytes);
    update_tab_from_webview(&app, &tid, &wv, None);
    let state = snapshot_state(&app);
    let info = to_browser_info(&tid, state);
    Ok(BrowserScreenshotResult {
        tab_id: tid,
        url: info.url,
        title: info.title,
        mime: "image/png".to_string(),
        byte_len: png_bytes.len(),
        base64: b64,
        width,
        height,
    })
}

#[cfg(windows)]
async fn capture_preview_png(wv: &Webview) -> Result<Vec<u8>, String> {
    use windows::Win32::System::Com::StructuredStorage::CreateStreamOnHGlobal;
    use windows::Win32::System::Com::IStream;

    let (tx, rx) = oneshot::channel::<Result<Vec<u8>, String>>();
    wv.with_webview(move |platform| {
        let tx_cell = Arc::new(Mutex::new(Some(tx)));
        let tx_cb = tx_cell.clone();
        unsafe {
            let core = match platform.controller().CoreWebView2() {
                Ok(c) => c,
                Err(e) => {
                    if let Ok(mut guard) = tx_cb.lock() {
                        if let Some(sender) = guard.take() {
                            let _ = sender.send(Err(format!("CoreWebView2 unavailable: {}", e)));
                        }
                    }
                    return;
                }
            };
            let stream: IStream = match CreateStreamOnHGlobal(Default::default(), true) {
                Ok(s) => s,
                Err(e) => {
                    if let Ok(mut guard) = tx_cb.lock() {
                        if let Some(sender) = guard.take() {
                            let _ = sender.send(Err(format!("CreateStreamOnHGlobal failed: {}", e)));
                        }
                    }
                    return;
                }
            };
            let stream_for_read = stream.clone();
            let handler = webview2_com::CapturePreviewCompletedHandler::create(Box::new(move |err| {
                let result = if let Err(e) = err {
                    Err(format!("CapturePreview error: {}", e))
                } else {
                    read_istream_all(&stream_for_read)
                };
                if let Ok(mut guard) = tx_cb.lock() {
                    if let Some(sender) = guard.take() {
                        let _ = sender.send(result);
                    }
                }
                Ok(())
            }));
            if let Err(e) = core.CapturePreview(
                webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG,
                &stream,
                &handler,
            ) {
                if let Ok(mut guard) = tx_cell.lock() {
                    if let Some(sender) = guard.take() {
                        let _ = sender.send(Err(format!("CapturePreview call failed: {}", e)));
                    }
                }
            }
        }
    })
    .map_err(|e| format!("with_webview failed: {}", e))?;

    tokio::time::timeout(std::time::Duration::from_secs(15), rx)
        .await
        .map_err(|_| "CapturePreview timed out".to_string())?
        .map_err(|_| "CapturePreview channel closed".to_string())?
}

#[cfg(windows)]
unsafe fn read_istream_all(stream: &windows::Win32::System::Com::IStream) -> Result<Vec<u8>, String> {
    use windows::Win32::System::Com::{STATFLAG_NONAME, STATSTG, STREAM_SEEK_SET};

    let mut stat = STATSTG::default();
    stream
        .Stat(&mut stat, STATFLAG_NONAME)
        .map_err(|e| format!("IStream::Stat failed: {}", e))?;
    let total = stat.cbSize as usize;
    if total == 0 {
        return Err("CapturePreview returned empty PNG stream".to_string());
    }
    let mut new_pos = 0u64;
    stream
        .Seek(0, STREAM_SEEK_SET, Some(&mut new_pos))
        .map_err(|e| format!("IStream::Seek failed: {}", e))?;

    let mut buf = vec![0u8; total];
    let mut read_total = 0usize;
    while read_total < total {
        let mut chunk_read = 0u32;
        let hr = stream.Read(
            buf[read_total..].as_mut_ptr() as *mut _,
            (total - read_total) as u32,
            Some(&mut chunk_read),
        );
        if hr.is_err() {
            return Err(format!("IStream::Read failed: {:?}", hr));
        }
        if chunk_read == 0 {
            break;
        }
        read_total += chunk_read as usize;
    }
    buf.truncate(read_total);
    Ok(buf)
}

#[cfg(not(windows))]
async fn capture_preview_png(_wv: &Webview) -> Result<Vec<u8>, String> {
    Err("Embedded browser screenshot is currently supported on Windows WebView2".to_string())
}

#[cfg(windows)]
async fn eval_in_webview(wv: &Webview, script: &str) -> Result<serde_json::Value, String> {
    let (tx, rx) = oneshot::channel::<Result<String, String>>();
    let wide: Vec<u16> = script.encode_utf16().chain(std::iter::once(0)).collect();

    wv.with_webview(move |platform| {
        let tx_cell = Arc::new(Mutex::new(Some(tx)));
        let tx_cb = tx_cell.clone();
        unsafe {
            match platform.controller().CoreWebView2() {
                Ok(core) => {
                    let handler = webview2_com::ExecuteScriptCompletedHandler::create(Box::new(
                        move |err_code, result_str| {
                            if let Ok(mut guard) = tx_cb.lock() {
                                if let Some(sender) = guard.take() {
                                    if let Err(e) = err_code {
                                        let _ = sender.send(Err(format!("ExecuteScript error: {}", e)));
                                    } else {
                                        let _ = sender.send(Ok(result_str));
                                    }
                                }
                            }
                            Ok(())
                        },
                    ));
                    if let Err(e) = core.ExecuteScript(windows_core::PCWSTR(wide.as_ptr()), &handler) {
                        if let Ok(mut guard) = tx_cell.lock() {
                            if let Some(sender) = guard.take() {
                                let _ = sender.send(Err(format!("ExecuteScript call failed: {}", e)));
                            }
                        }
                    }
                }
                Err(e) => {
                    if let Ok(mut guard) = tx_cell.lock() {
                        if let Some(sender) = guard.take() {
                            let _ = sender.send(Err(format!("CoreWebView2 unavailable: {}", e)));
                        }
                    }
                }
            }
        }
    })
    .map_err(|e| format!("with_webview failed: {}", e))?;

    let raw = tokio::time::timeout(std::time::Duration::from_secs(15), rx)
        .await
        .map_err(|_| "ExecuteScript timed out".to_string())?
        .map_err(|_| "ExecuteScript channel closed".to_string())??;

    if raw.is_empty() || raw == "null" {
        return Ok(serde_json::Value::Null);
    }
    serde_json::from_str(&raw).or_else(|_| Ok(serde_json::Value::String(raw)))
}

#[cfg(not(windows))]
async fn eval_in_webview(_wv: &Webview, _script: &str) -> Result<serde_json::Value, String> {
    Err("Embedded browser eval is currently supported on Windows WebView2".to_string())
}

#[cfg(windows)]
async fn call_cdp_in_webview(
    wv: &Webview,
    method: &str,
    params_json: &str,
) -> Result<serde_json::Value, String> {
    let (tx, rx) = oneshot::channel::<Result<String, String>>();
    let method_wide: Vec<u16> = method.encode_utf16().chain(std::iter::once(0)).collect();
    let params_wide: Vec<u16> = params_json.encode_utf16().chain(std::iter::once(0)).collect();

    wv.with_webview(move |platform| {
        let tx_cell = Arc::new(Mutex::new(Some(tx)));
        let tx_cb = tx_cell.clone();
        unsafe {
            match platform.controller().CoreWebView2() {
                Ok(core) => {
                    let handler = webview2_com::CallDevToolsProtocolMethodCompletedHandler::create(
                        Box::new(move |err_code, result_str| {
                            if let Ok(mut guard) = tx_cb.lock() {
                                if let Some(sender) = guard.take() {
                                    if let Err(e) = err_code {
                                        let _ = sender.send(Err(format!("CallDevToolsProtocolMethod error: {}", e)));
                                    } else {
                                        let _ = sender.send(Ok(result_str));
                                    }
                                }
                            }
                            Ok(())
                        }),
                    );
                    if let Err(e) = core.CallDevToolsProtocolMethod(
                        windows_core::PCWSTR(method_wide.as_ptr()),
                        windows_core::PCWSTR(params_wide.as_ptr()),
                        &handler,
                    ) {
                        if let Ok(mut guard) = tx_cell.lock() {
                            if let Some(sender) = guard.take() {
                                let _ = sender.send(Err(format!(
                                    "CallDevToolsProtocolMethod call failed: {}",
                                    e
                                )));
                            }
                        }
                    }
                }
                Err(e) => {
                    if let Ok(mut guard) = tx_cell.lock() {
                        if let Some(sender) = guard.take() {
                            let _ = sender.send(Err(format!("CoreWebView2 unavailable: {}", e)));
                        }
                    }
                }
            }
        }
    })
    .map_err(|e| format!("with_webview failed: {}", e))?;

    let raw = tokio::time::timeout(std::time::Duration::from_secs(15), rx)
        .await
        .map_err(|_| "CallDevToolsProtocolMethod timed out".to_string())?
        .map_err(|_| "CallDevToolsProtocolMethod channel closed".to_string())??;

    if raw.is_empty() || raw == "null" {
        return Ok(serde_json::json!({}));
    }
    serde_json::from_str(&raw).or_else(|_| Ok(serde_json::Value::String(raw)))
}

#[cfg(not(windows))]
async fn call_cdp_in_webview(
    _wv: &Webview,
    _method: &str,
    _params_json: &str,
) -> Result<serde_json::Value, String> {
    Err("Embedded browser CDP is currently supported on Windows WebView2".to_string())
}

#[tauri::command]
pub async fn browser_back(app: AppHandle, tab_id: Option<String>) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    #[cfg(windows)]
    {
        let _ = wv.with_webview(|platform| unsafe {
            if let Ok(core) = platform.controller().CoreWebView2() {
                let _ = core.GoBack();
            }
        });
    }
    tokio::time::sleep(std::time::Duration::from_millis(500)).await;
    update_tab_from_webview(&app, &tid, &wv, Some(false));
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_forward(app: AppHandle, tab_id: Option<String>) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    #[cfg(windows)]
    {
        let _ = wv.with_webview(|platform| unsafe {
            if let Ok(core) = platform.controller().CoreWebView2() {
                let _ = core.GoForward();
            }
        });
    }
    tokio::time::sleep(std::time::Duration::from_millis(500)).await;
    update_tab_from_webview(&app, &tid, &wv, Some(false));
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_reload(app: AppHandle, tab_id: Option<String>) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    #[cfg(windows)]
    {
        let _ = wv.with_webview(|platform| unsafe {
            if let Ok(core) = platform.controller().CoreWebView2() {
                let _ = core.Reload();
            }
        });
    }
    tokio::time::sleep(std::time::Duration::from_millis(600)).await;
    update_tab_from_webview(&app, &tid, &wv, Some(false));
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}

#[tauri::command]
pub async fn browser_get_info(app: AppHandle, tab_id: Option<String>) -> Result<BrowserInfo, String> {
    let (tid, wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    update_tab_from_webview(&app, &tid, &wv, None);
    Ok(to_browser_info(&tid, snapshot_state(&app)))
}
