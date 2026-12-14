use serde::Serialize;
use std::collections::{HashMap, VecDeque};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{
    webview::PageLoadEvent, AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, Webview,
    WebviewBuilder, WebviewUrl,
};
use tokio::sync::{oneshot, Notify};

const DEFAULT_HOME_URL: &str = "https://www.google.com/?hl=en";
const MAX_TAB_LOGS: usize = 150;
const MAX_PENDING_NET_REQS: usize = 400;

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

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserLogEntry {
    pub seq: u64,
    pub timestamp_ms: u64,
    pub kind: String,
    pub level: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub url: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<u16>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub method: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub resource_type: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub line: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub column: Option<u64>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserLogsResult {
    pub tab_id: String,
    pub url: String,
    pub total_buffered: usize,
    pub returned_count: usize,
    pub error_count: usize,
    pub warning_count: usize,
    pub network_error_count: usize,
    pub entries: Vec<BrowserLogEntry>,
}

struct PendingNetReq {
    method: String,
    url: String,
    resource_type: String,
}

#[derive(Default)]
struct TabTelemetry {
    next_seq: u64,
    last_read_seq: u64,
    entries: VecDeque<BrowserLogEntry>,
    pending_reqs: HashMap<String, PendingNetReq>,
    pending_order: VecDeque<String>,
}

pub struct BrowserManager {
    next_tab_seq: AtomicU64,
    tabs: Mutex<Vec<BrowserTabInfo>>,
    active_tab_id: Mutex<Option<String>>,
    load_syncs: Mutex<HashMap<String, Arc<TabLoadSync>>>,
    telemetry: Mutex<HashMap<String, TabTelemetry>>,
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
            telemetry: Mutex::new(HashMap::new()),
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
    attach_tab_telemetry(app, &tab_id, &child);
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
    if let Ok(mut tel) = mgr.telemetry.lock() {
        tel.remove(&tab_id);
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
    mark_tab_logs_baseline(&app, &tid);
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
    mark_tab_logs_baseline(&app, &tid);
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
    mark_tab_logs_baseline(&app, &tid);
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
    mark_tab_logs_baseline(&app, &tid);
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

#[tauri::command]
pub async fn browser_get_logs(
    app: AppHandle,
    tab_id: Option<String>,
    only_new: Option<bool>,
    include_warnings: Option<bool>,
    clear: Option<bool>,
    limit: Option<usize>,
) -> Result<BrowserLogsResult, String> {
    let (tid, _wv) = resolve_target_tab(&app, tab_id.as_deref(), None)?;
    let mgr = app.state::<BrowserManager>();
    let state = snapshot_state(&app);
    let info = to_browser_info(&tid, state);

    let only_new = only_new.unwrap_or(false);
    let include_warnings = include_warnings.unwrap_or(true);
    let clear = clear.unwrap_or(false);
    let max_items = limit.unwrap_or(60).clamp(1, MAX_TAB_LOGS);

    let mut guard = mgr.telemetry.lock().map_err(|e| e.to_string())?;
    let tel = guard.entry(tid.clone()).or_default();
    let total_buffered = tel.entries.len();

    let mut filtered: Vec<BrowserLogEntry> = tel
        .entries
        .iter()
        .filter(|e| !only_new || e.seq > tel.last_read_seq)
        .filter(|e| include_warnings || e.level != "warning")
        .cloned()
        .collect();

    if filtered.len() > max_items {
        let drop_n = filtered.len() - max_items;
        filtered.drain(..drop_n);
    }

    if only_new {
        // Advance baseline across all seen events (including filtered warnings) so
        // subsequent passive snapshots only report newly generated errors.
        if let Some(last) = tel.entries.back() {
            if last.seq > tel.last_read_seq {
                tel.last_read_seq = last.seq;
            }
        }
    }

    if clear {
        tel.entries.clear();
        tel.last_read_seq = tel.next_seq;
    }

    let mut error_count = 0usize;
    let mut warning_count = 0usize;
    let mut network_error_count = 0usize;
    for entry in &filtered {
        if entry.kind == "network" {
            network_error_count += 1;
            error_count += 1;
        } else if entry.level == "warning" {
            warning_count += 1;
        } else {
            error_count += 1;
        }
    }

    Ok(BrowserLogsResult {
        tab_id: tid,
        url: info.url,
        total_buffered,
        returned_count: filtered.len(),
        error_count,
        warning_count,
        network_error_count,
        entries: filtered,
    })
}

fn now_epoch_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

fn truncate_telemetry_str(raw: &str, max_chars: usize) -> String {
    let trimmed = raw.trim();
    if trimmed.chars().count() <= max_chars {
        return trimmed.to_string();
    }
    let prefix: String = trimmed.chars().take(max_chars).collect();
    format!("{}...", prefix)
}

fn sanitize_telemetry_url(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    if trimmed.starts_with("data:") {
        let head: String = trimmed.chars().take(80).collect();
        return Some(format!("{head}..."));
    }
    Some(truncate_telemetry_str(trimmed, 300))
}

fn mark_tab_logs_baseline(app: &AppHandle, tab_id: &str) {
    if let Some(mgr) = app.try_state::<BrowserManager>() {
        if let Ok(mut guard) = mgr.telemetry.lock() {
            let tel = guard.entry(tab_id.to_string()).or_default();
            if let Some(last) = tel.entries.back() {
                if last.seq > tel.last_read_seq {
                    tel.last_read_seq = last.seq;
                }
            } else {
                tel.last_read_seq = tel.next_seq;
            }
        }
    }
}

fn push_tab_log(app: &AppHandle, tab_id: &str, mut entry: BrowserLogEntry) {
    let Some(mgr) = app.try_state::<BrowserManager>() else {
        return;
    };
    let Ok(mut guard) = mgr.telemetry.lock() else {
        return;
    };
    let tel = guard.entry(tab_id.to_string()).or_default();

    // Suppress duplicate network/JS entries emitted by both Log.entryAdded and Network/Runtime domains.
    if entry.kind == "log_dedup_network" {
        let dup = tel.entries.iter().rev().take(8).any(|prev| {
            prev.kind == "network"
                && prev.url == entry.url
                && entry.timestamp_ms.saturating_sub(prev.timestamp_ms) <= 1500
        });
        if dup {
            return;
        }
        entry.kind = "network".to_string();
    } else if entry.kind == "log_dedup_js" {
        let dup = tel.entries.iter().rev().take(8).any(|prev| {
            prev.kind == "exception"
                && prev.url == entry.url
                && entry.timestamp_ms.saturating_sub(prev.timestamp_ms) <= 1500
        });
        if dup {
            return;
        }
        entry.kind = "exception".to_string();
    }

    tel.next_seq += 1;
    entry.seq = tel.next_seq;
    tel.entries.push_back(entry);
    while tel.entries.len() > MAX_TAB_LOGS {
        tel.entries.pop_front();
    }
}

fn format_cdp_remote_arg(arg: &serde_json::Value) -> String {
    if let Some(v) = arg.get("value") {
        if let Some(s) = v.as_str() {
            return s.to_string();
        }
        if !v.is_null() {
            return v.to_string();
        }
        return "null".to_string();
    }
    if let Some(desc) = arg.get("description").and_then(|v| v.as_str()) {
        return desc.to_string();
    }
    if let Some(unser) = arg.get("unserializableValue").and_then(|v| v.as_str()) {
        return unser.to_string();
    }
    arg.get("type")
        .and_then(|v| v.as_str())
        .unwrap_or("unknown")
        .to_string()
}

fn handle_cdp_event(app: &AppHandle, tab_id: &str, event_name: &str, json_str: &str) {
    let Ok(val) = serde_json::from_str::<serde_json::Value>(json_str) else {
        return;
    };
    let ts = now_epoch_ms();

    match event_name {
        "Runtime.consoleAPICalled" => {
            let call_type = val.get("type").and_then(|v| v.as_str()).unwrap_or("");
            let level = match call_type {
                "error" | "assert" => "error",
                "warning" => "warning",
                _ => return,
            };
            let args_text = val
                .get("args")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .map(format_cdp_remote_arg)
                        .collect::<Vec<_>>()
                        .join(" ")
                })
                .unwrap_or_default();
            let message = if call_type == "assert" && args_text.is_empty() {
                "console.assert failed".to_string()
            } else {
                truncate_telemetry_str(&args_text, 600)
            };
            if message.is_empty() {
                return;
            }
            let frame = val
                .get("stackTrace")
                .and_then(|s| s.get("callFrames"))
                .and_then(|f| f.as_array())
                .and_then(|arr| arr.first());
            let url = frame
                .and_then(|f| f.get("url"))
                .and_then(|v| v.as_str())
                .and_then(sanitize_telemetry_url);
            let line = frame
                .and_then(|f| f.get("lineNumber"))
                .and_then(|v| v.as_u64())
                .map(|n| n + 1);
            let column = frame
                .and_then(|f| f.get("columnNumber"))
                .and_then(|v| v.as_u64())
                .map(|n| n + 1);

            push_tab_log(
                app,
                tab_id,
                BrowserLogEntry {
                    seq: 0,
                    timestamp_ms: ts,
                    kind: "console".to_string(),
                    level: level.to_string(),
                    message,
                    url,
                    status: None,
                    method: None,
                    resource_type: None,
                    line,
                    column,
                },
            );
        }
        "Runtime.exceptionThrown" => {
            let Some(details) = val.get("exceptionDetails") else {
                return;
            };
            let text = details.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let exc_desc = details
                .get("exception")
                .and_then(|e| e.get("description").or_else(|| e.get("value")))
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let combined = if !exc_desc.is_empty() && !text.is_empty() && !exc_desc.contains(text) {
                format!("{text}: {exc_desc}")
            } else if !exc_desc.is_empty() {
                exc_desc.to_string()
            } else {
                text.to_string()
            };
            let message = truncate_telemetry_str(&combined, 700);
            if message.is_empty() {
                return;
            }
            let url = details
                .get("url")
                .and_then(|v| v.as_str())
                .and_then(sanitize_telemetry_url);
            let line = details
                .get("lineNumber")
                .and_then(|v| v.as_u64())
                .map(|n| n + 1);
            let column = details
                .get("columnNumber")
                .and_then(|v| v.as_u64())
                .map(|n| n + 1);

            push_tab_log(
                app,
                tab_id,
                BrowserLogEntry {
                    seq: 0,
                    timestamp_ms: ts,
                    kind: "exception".to_string(),
                    level: "error".to_string(),
                    message,
                    url,
                    status: None,
                    method: None,
                    resource_type: None,
                    line,
                    column,
                },
            );
        }
        "Log.entryAdded" => {
            let Some(entry) = val.get("entry") else {
                return;
            };
            let level = entry.get("level").and_then(|v| v.as_str()).unwrap_or("");
            if level != "error" && level != "warning" {
                return;
            }
            let source = entry.get("source").and_then(|v| v.as_str()).unwrap_or("");
            if source == "console-api" {
                return;
            }
            let text = entry.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let message = truncate_telemetry_str(text, 600);
            if message.is_empty() {
                return;
            }
            let url = entry
                .get("url")
                .and_then(|v| v.as_str())
                .and_then(sanitize_telemetry_url);
            let line = entry
                .get("lineNumber")
                .and_then(|v| v.as_u64())
                .map(|n| n + 1);
            let kind = match source {
                "network" => "log_dedup_network",
                "javascript" => "log_dedup_js",
                _ => "console",
            };

            push_tab_log(
                app,
                tab_id,
                BrowserLogEntry {
                    seq: 0,
                    timestamp_ms: ts,
                    kind: kind.to_string(),
                    level: level.to_string(),
                    message,
                    url,
                    status: None,
                    method: None,
                    resource_type: None,
                    line,
                    column: None,
                },
            );
        }
        "Network.requestWillBeSent" => {
            let Some(req_id) = val.get("requestId").and_then(|v| v.as_str()) else {
                return;
            };
            let method = val
                .get("request")
                .and_then(|r| r.get("method"))
                .and_then(|v| v.as_str())
                .unwrap_or("GET")
                .to_string();
            let req_url = val
                .get("request")
                .and_then(|r| r.get("url"))
                .and_then(|v| v.as_str())
                .and_then(sanitize_telemetry_url)
                .unwrap_or_default();
            let res_type = val
                .get("type")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();

            if let Some(mgr) = app.try_state::<BrowserManager>() {
                if let Ok(mut guard) = mgr.telemetry.lock() {
                    let tel = guard.entry(tab_id.to_string()).or_default();
                    let key = req_id.to_string();
                    if !tel.pending_reqs.contains_key(&key) {
                        tel.pending_order.push_back(key.clone());
                    }
                    tel.pending_reqs.insert(
                        key,
                        PendingNetReq {
                            method,
                            url: req_url,
                            resource_type: res_type,
                        },
                    );
                    while tel.pending_order.len() > MAX_PENDING_NET_REQS {
                        if let Some(old) = tel.pending_order.pop_front() {
                            tel.pending_reqs.remove(&old);
                        }
                    }
                }
            }
        }
        "Network.responseReceived" => {
            let req_id = val.get("requestId").and_then(|v| v.as_str()).unwrap_or("");
            let req_meta = if !req_id.is_empty() {
                app.try_state::<BrowserManager>().and_then(|mgr| {
                    mgr.telemetry
                        .lock()
                        .ok()
                        .and_then(|mut g| g.get_mut(tab_id).and_then(|t| t.pending_reqs.remove(req_id)))
                })
            } else {
                None
            };

            let Some(resp) = val.get("response") else {
                return;
            };
            let status = resp.get("status").and_then(|v| v.as_u64()).unwrap_or(0);
            if status < 400 || status > 599 {
                return;
            }
            let status_text = resp.get("statusText").and_then(|v| v.as_str()).unwrap_or("");
            let url = resp
                .get("url")
                .and_then(|v| v.as_str())
                .and_then(sanitize_telemetry_url)
                .or_else(|| req_meta.as_ref().map(|m| m.url.clone()).filter(|s| !s.is_empty()));
            let method = req_meta.as_ref().map(|m| m.method.clone());
            let res_type = val
                .get("type")
                .and_then(|v| v.as_str())
                .map(ToString::to_string)
                .or_else(|| req_meta.as_ref().map(|m| m.resource_type.clone()))
                .filter(|s| !s.is_empty());

            let summary = if status_text.is_empty() {
                format!("HTTP {status}")
            } else {
                format!("HTTP {status} {status_text}")
            };

            push_tab_log(
                app,
                tab_id,
                BrowserLogEntry {
                    seq: 0,
                    timestamp_ms: ts,
                    kind: "network".to_string(),
                    level: "http_error".to_string(),
                    message: summary,
                    url,
                    status: Some(status as u16),
                    method,
                    resource_type: res_type,
                    line: None,
                    column: None,
                },
            );
        }
        "Network.loadingFailed" => {
            let req_id = val.get("requestId").and_then(|v| v.as_str()).unwrap_or("");
            let req_meta = if !req_id.is_empty() {
                app.try_state::<BrowserManager>().and_then(|mgr| {
                    mgr.telemetry
                        .lock()
                        .ok()
                        .and_then(|mut g| g.get_mut(tab_id).and_then(|t| t.pending_reqs.remove(req_id)))
                })
            } else {
                None
            };

            if val.get("canceled").and_then(|v| v.as_bool()) == Some(true) {
                return;
            }
            let err_text = val
                .get("errorText")
                .and_then(|v| v.as_str())
                .unwrap_or("Request failed");
            let url = req_meta
                .as_ref()
                .map(|m| m.url.clone())
                .filter(|s| !s.is_empty());
            let method = req_meta.as_ref().map(|m| m.method.clone());
            let res_type = val
                .get("type")
                .and_then(|v| v.as_str())
                .map(ToString::to_string)
                .or_else(|| req_meta.as_ref().map(|m| m.resource_type.clone()))
                .filter(|s| !s.is_empty());

            push_tab_log(
                app,
                tab_id,
                BrowserLogEntry {
                    seq: 0,
                    timestamp_ms: ts,
                    kind: "network".to_string(),
                    level: "failed".to_string(),
                    message: truncate_telemetry_str(err_text, 300),
                    url,
                    status: None,
                    method,
                    resource_type: res_type,
                    line: None,
                    column: None,
                },
            );
        }
        _ => {}
    }
}

#[cfg(windows)]
fn attach_tab_telemetry(app: &AppHandle, tab_id: &str, wv: &Webview) {
    let app_handle = app.clone();
    let tid = tab_id.to_string();
    let _ = wv.with_webview(move |platform| unsafe {
        let Ok(core) = platform.controller().CoreWebView2() else {
            return;
        };

        let events = [
            "Runtime.consoleAPICalled",
            "Runtime.exceptionThrown",
            "Log.entryAdded",
            "Network.requestWillBeSent",
            "Network.responseReceived",
            "Network.loadingFailed",
        ];

        for ev_name in events {
            let wide: Vec<u16> = ev_name.encode_utf16().chain(std::iter::once(0)).collect();
            if let Ok(receiver) = core.GetDevToolsProtocolEventReceiver(windows_core::PCWSTR(wide.as_ptr())) {
                let app_cb = app_handle.clone();
                let tid_cb = tid.clone();
                let ev_owned = ev_name.to_string();
                let handler = webview2_com::DevToolsProtocolEventReceivedEventHandler::create(
                    Box::new(move |_sender, args| {
                        if let Some(a) = args {
                            let mut pw = windows_core::PWSTR::null();
                            if a.ParameterObjectAsJson(&mut pw).is_ok() && !pw.is_null() {
                                let json_str = webview2_com::take_pwstr(pw);
                                handle_cdp_event(&app_cb, &tid_cb, &ev_owned, &json_str);
                            }
                        }
                        Ok(())
                    }),
                );
                let mut token: i64 = 0;
                let _ = receiver.add_DevToolsProtocolEventReceived(&handler, &mut token);
            }
        }

        let empty_params: Vec<u16> = "{}".encode_utf16().chain(std::iter::once(0)).collect();
        for domain_enable in ["Runtime.enable", "Log.enable", "Network.enable"] {
            let m_wide: Vec<u16> = domain_enable
                .encode_utf16()
                .chain(std::iter::once(0))
                .collect();
            let noop = webview2_com::CallDevToolsProtocolMethodCompletedHandler::create(Box::new(
                |_, _| Ok(()),
            ));
            let _ = core.CallDevToolsProtocolMethod(
                windows_core::PCWSTR(m_wide.as_ptr()),
                windows_core::PCWSTR(empty_params.as_ptr()),
                &noop,
            );
        }
    });
}

#[cfg(not(windows))]
fn attach_tab_telemetry(_app: &AppHandle, _tab_id: &str, _wv: &Webview) {}
