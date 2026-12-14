use crate::backend::{
    discover_backend, read_gateway_token, resolve_data_dir, spawn_backend, ManagedBackend,
};
use crate::client::RpcClient;
use serde_json::{json, Value};
use std::env;
use std::fs;
use std::io::{self, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

pub const DEFAULT_HOST: &str = "127.0.0.1";
pub const DEFAULT_PORT: u16 = 19876;

#[cfg(windows)]
extern "system" {
    fn GetStdHandle(n_std_handle: u32) -> isize;
    fn GetConsoleMode(h_console_handle: isize, lp_mode: *mut u32) -> i32;
}

pub fn stdin_is_tty() -> bool {
    #[cfg(windows)]
    unsafe {
        const STD_INPUT_HANDLE: u32 = (-10i32) as u32;
        let h = GetStdHandle(STD_INPUT_HANDLE);
        if h == 0 || h == -1 {
            return false;
        }
        let mut mode: u32 = 0;
        GetConsoleMode(h, &mut mode) != 0
    }
    #[cfg(not(windows))]
    {
        false
    }
}

pub fn clean_windows_verbatim(path: PathBuf) -> PathBuf {
    let s = path.to_string_lossy();
    if let Some(stripped) = s.strip_prefix(r"\\?\") {
        PathBuf::from(stripped)
    } else {
        path
    }
}

pub fn canonical_project_path(raw: Option<&str>, no_cwd: bool) -> Option<String> {
    if no_cwd {
        return None;
    }
    let path = match raw {
        Some(p) if !p.trim().is_empty() => PathBuf::from(p),
        _ => env::current_dir().ok()?,
    };
    let normalized = fs::canonicalize(&path).unwrap_or(path);
    Some(clean_windows_verbatim(normalized).display().to_string())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PermissionMode {
    Ask,
    Auto,
    ReadOnly,
    Deny,
    Wait,
}

impl PermissionMode {
    pub fn parse(raw: &str) -> Result<Self, String> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "ask" => Ok(Self::Ask),
            "auto" => Ok(Self::Auto),
            "read-only" | "readonly" | "safe" => Ok(Self::ReadOnly),
            "deny" => Ok(Self::Deny),
            "wait" => Ok(Self::Wait),
            other => Err(format!(
                "Invalid permission mode '{other}' (expected ask|auto|read-only|deny|wait)"
            )),
        }
    }
}

#[derive(Debug, Clone)]
pub struct CommonOpts {
    pub host: String,
    pub port: u16,
    pub backend_path: Option<String>,
    pub no_start: bool,
    pub keep_alive: bool,
    pub json: bool,
}

impl Default for CommonOpts {
    fn default() -> Self {
        let host = env::var("PEBBLE_HOST")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| DEFAULT_HOST.to_string());
        let port = env::var("PEBBLE_PORT")
            .ok()
            .and_then(|s| s.trim().parse::<u16>().ok())
            .unwrap_or(DEFAULT_PORT);
        Self {
            host,
            port,
            backend_path: None,
            no_start: false,
            keep_alive: false,
            json: false,
        }
    }
}

pub fn connect_gateway_with_holder(
    common: &CommonOpts,
    holder: &mut Option<ManagedBackend>,
) -> Result<(RpcClient, bool), (u8, String)> {
    let data_dir = resolve_data_dir()
        .ok_or_else(|| (3u8, "Could not resolve PEBBLE_HOME / USERPROFILE directory".to_string()))?;

    // Try direct WebSocket connection first so we attach cleanly to any live
    // desktop GUI or daemon without probing and dropping a raw TCP socket.
    if let Ok(token) = read_gateway_token(&data_dir) {
        if let Ok(mut client) =
            RpcClient::connect(&common.host, common.port, &token, Duration::from_secs(2))
        {
            let _ = client.next_event(Duration::from_millis(120));
            return Ok((client, holder.is_some()));
        }
    }

    if common.no_start {
        return Err((
            3,
            format!(
                "Pebble gateway is not listening on {}:{} (--no-start set)",
                common.host, common.port
            ),
        ));
    }

    // Clear stale holder before re-spawning if a previous headless child died.
    *holder = None;

    let target = discover_backend(common.backend_path.as_deref()).ok_or_else(|| {
        (
            3,
            "Pebble gateway is not running and backend binary/script was not found. Pass --backend <path> or start Pebble Agent desktop app."
                .to_string(),
        )
    })?;

    let managed = spawn_backend(
        &target,
        &data_dir,
        &common.host,
        common.port,
        common.keep_alive,
    )
    .map_err(|e| (3u8, e.to_string()))?;
    *holder = Some(managed);

    let token = read_gateway_token(&data_dir).map_err(|e| {
        (
            3u8,
            format!(
                "Failed to read gateway token in {}: {e}",
                data_dir.display()
            ),
        )
    })?;

    let mut client = RpcClient::connect(&common.host, common.port, &token, Duration::from_secs(10))
        .map_err(|e| {
            (
                3u8,
                format!(
                    "Failed to connect to ws://{}:{}: {e}",
                    common.host, common.port
                ),
            )
        })?;

    let _ = client.next_event(Duration::from_millis(120));
    Ok((client, true))
}

pub struct TaskRequest {
    pub prompt: String,
    pub session_id: Option<String>,
    pub fallback_session_id: Option<String>,
    pub project_path: Option<String>,
    pub agent: Option<String>,
    pub model: Option<String>,
    pub permission_mode: PermissionMode,
    pub timeout_secs: Option<u64>,
    pub allow_interactive_tty: bool,
}

pub struct TaskResult {
    pub ok: bool,
    pub session_id: String,
    pub project_path: Option<String>,
    pub text: String,
    pub reasoning: Option<String>,
    pub tool_calls: Vec<Value>,
    pub usage: Option<Value>,
    pub interrupted: bool,
    pub timed_out: bool,
    pub error: Option<String>,
    pub duration_ms: u64,
}

impl TaskResult {
    pub fn to_summary_json(&self) -> Value {
        json!({
            "type": "final",
            "ok": self.ok,
            "session_id": self.session_id,
            "project_path": self.project_path,
            "text": self.text,
            "reasoning": self.reasoning,
            "tool_calls": self.tool_calls,
            "usage": self.usage,
            "interrupted": self.interrupted,
            "timed_out": self.timed_out,
            "error": self.error,
            "duration_ms": self.duration_ms,
        })
    }
}

pub trait TaskSink {
    fn on_session(&mut self, _session_id: &str, _project_path: Option<&str>) {}
    fn on_event(&mut self, _event_type: &str, _payload: &Value) {}
    fn on_thinking_delta(&mut self, _chunk: &str) {}
    fn on_message_delta(&mut self, _chunk: &str) {}
    fn on_tool_start(&mut self, _name: &str) {}
    fn on_tool_complete(&mut self, _name: &str, _status: &str, _duration_s: f64) {}
    fn on_notice(&mut self, _msg: &str) {}
    fn on_idle_tick(&mut self) {}
}

pub fn execute_prompt(
    client: &mut RpcClient,
    req: &TaskRequest,
    interrupted_flag: Option<&AtomicBool>,
    sink: &mut dyn TaskSink,
) -> Result<TaskResult, (u8, String)> {
    if interrupted_flag
        .map(|f| f.load(Ordering::SeqCst))
        .unwrap_or(false)
    {
        return Err((130, "Task interrupted before start".to_string()));
    }

    if let Some(agent_name) = &req.agent {
        let res = client
            .request(
                "agent.switch",
                json!({ "name": agent_name }),
                Duration::from_secs(10),
            )
            .map_err(|e| (1u8, format!("agent.switch failed: {e}")))?;
        if res.get("ok").and_then(|v| v.as_bool()) == Some(false) {
            let err = res
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("unknown error");
            return Err((1, format!("Failed to switch agent to '{agent_name}': {err}")));
        }
    }

    if let Some(model_name) = &req.model {
        let res = client
            .request(
                "model.switch",
                json!({ "model": model_name }),
                Duration::from_secs(10),
            )
            .map_err(|e| (1u8, format!("model.switch failed: {e}")))?;
        if res.get("ok").and_then(|v| v.as_bool()) == Some(false) {
            let err = res
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("unknown error");
            return Err((1, format!("Failed to switch model to '{model_name}': {err}")));
        }
    }

    let sid = match &req.session_id {
        Some(existing) => {
            client
                .request(
                    "session.resume",
                    json!({ "session_id": existing }),
                    Duration::from_secs(15),
                )
                .map_err(|e| (1u8, format!("session.resume failed: {e}")))?;
            existing.clone()
        }
        None => {
            let mut reused: Option<String> = None;
            if let Some(prev) = &req.fallback_session_id {
                if let Ok(res) = client.request(
                    "session.resume",
                    json!({ "session_id": prev }),
                    Duration::from_secs(15),
                ) {
                    if res.get("running").and_then(|v| v.as_bool()) != Some(true) {
                        reused = Some(prev.clone());
                    }
                }
            }
            match reused {
                Some(existing) => existing,
                None => {
                    let params = match &req.project_path {
                        Some(p) => json!({ "project_path": p }),
                        None => json!({}),
                    };
                    let created = client
                        .request("session.create", params, Duration::from_secs(15))
                        .map_err(|e| (1u8, format!("session.create failed: {e}")))?;
                    created
                        .get("session_id")
                        .and_then(|v| v.as_str())
                        .map(ToString::to_string)
                        .ok_or((1u8, "session.create returned no session_id".to_string()))?
                }
            }
        }
    };

    sink.on_session(&sid, req.project_path.as_deref());

    if interrupted_flag
        .map(|f| f.load(Ordering::SeqCst))
        .unwrap_or(false)
    {
        return Ok(TaskResult {
            ok: false,
            session_id: sid,
            project_path: req.project_path.clone(),
            text: String::new(),
            reasoning: None,
            tool_calls: Vec::new(),
            usage: None,
            interrupted: true,
            timed_out: false,
            error: Some("Task interrupted".to_string()),
            duration_ms: 0,
        });
    }

    let mut submit_params = json!({
        "session_id": sid,
        "text": req.prompt,
    });
    if let Some(p) = &req.project_path {
        submit_params["project_path"] = Value::String(p.clone());
    }

    let ack = client
        .request("prompt.submit", submit_params, Duration::from_secs(15))
        .map_err(|e| (1u8, format!("prompt.submit failed: {e}")))?;
    if ack.get("ok").and_then(|v| v.as_bool()) == Some(false) {
        let err = ack
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("Prompt rejected by gateway");
        return Err((1, err.to_string()));
    }

    let started = Instant::now();
    let deadline = req
        .timeout_secs
        .map(|s| started + Duration::from_secs(s));

    let mut delta_text = String::new();
    let mut delta_reasoning = String::new();
    let mut tool_calls_collected: Vec<Value> = Vec::new();
    let mut last_usage: Option<Value> = None;
    let mut final_text: Option<String> = None;
    let mut final_reasoning: Option<String> = None;
    let mut final_error: Option<String> = None;
    let mut interrupted = false;
    let mut interrupt_sent = false;
    let mut interrupt_deadline: Option<Instant> = None;
    let mut timed_out = false;

    loop {
        if interrupted_flag
            .map(|f| f.load(Ordering::SeqCst))
            .unwrap_or(false)
            && !interrupt_sent
        {
            interrupt_sent = true;
            interrupted = true;
            interrupt_deadline = Some(Instant::now() + Duration::from_secs(3));
            sink.on_notice("Interrupt requested, stopping turn...");
            let _ = client.send_request("session.interrupt", json!({ "session_id": sid }));
        }

        if let Some(dl) = deadline {
            if Instant::now() >= dl && !interrupt_sent {
                interrupt_sent = true;
                timed_out = true;
                interrupted = true;
                interrupt_deadline = Some(Instant::now() + Duration::from_secs(3));
                final_error = Some(format!(
                    "Timed out after {}s",
                    req.timeout_secs.unwrap_or(0)
                ));
                let _ = client.send_request("session.interrupt", json!({ "session_id": sid }));
            }
        }

        if let Some(idl) = interrupt_deadline {
            if Instant::now() >= idl {
                break;
            }
        }

        let ev = match client.next_event(Duration::from_millis(120)) {
            Ok(Some(ev)) => ev,
            Ok(None) => {
                sink.on_idle_tick();
                continue;
            }
            Err(e) => {
                final_error = Some(e.to_string());
                break;
            }
        };

        if let Some(ev_sid) = ev.payload.get("session_id").and_then(|v| v.as_str()) {
            if !ev_sid.is_empty() && ev_sid != sid {
                continue;
            }
        }

        sink.on_event(&ev.event_type, &ev.payload);

        match ev.event_type.as_str() {
            "thinking.delta" => {
                let chunk = ev.payload.get("text").and_then(|v| v.as_str()).unwrap_or("");
                delta_reasoning.push_str(chunk);
                if !chunk.is_empty() {
                    sink.on_thinking_delta(chunk);
                }
            }
            "message.delta" => {
                let chunk = ev.payload.get("text").and_then(|v| v.as_str()).unwrap_or("");
                delta_text.push_str(chunk);
                if !chunk.is_empty() {
                    sink.on_message_delta(chunk);
                }
            }
            "tool.start" => {
                let name = ev.payload.get("name").and_then(|v| v.as_str()).unwrap_or("tool");
                sink.on_tool_start(name);
            }
            "tool.complete" => {
                tool_calls_collected.push(ev.payload.clone());
                let name = ev.payload.get("name").and_then(|v| v.as_str()).unwrap_or("tool");
                let status = ev
                    .payload
                    .get("status")
                    .and_then(|v| v.as_str())
                    .unwrap_or("completed");
                let dur = ev
                    .payload
                    .get("duration_s")
                    .and_then(|v| v.as_f64())
                    .unwrap_or(0.0);
                sink.on_tool_complete(name, status, dur);
            }
            "message.usage" => {
                last_usage = Some(ev.payload.clone());
            }
            "permission.request" => {
                handle_permission_request(
                    client,
                    &ev.payload,
                    req.permission_mode,
                    req.allow_interactive_tty,
                    sink,
                )?;
            }
            "clarify.request" => {
                handle_clarify_request(
                    client,
                    &ev.payload,
                    req.permission_mode,
                    req.allow_interactive_tty,
                    sink,
                )?;
            }
            "message.complete" => {
                if let Some(txt) = ev.payload.get("text").and_then(|v| v.as_str()) {
                    final_text = Some(txt.to_string());
                }
                if let Some(rs) = ev.payload.get("reasoning").and_then(|v| v.as_str()) {
                    if !rs.is_empty() {
                        final_reasoning = Some(rs.to_string());
                    }
                }
                if ev.payload.get("interrupted").and_then(|v| v.as_bool()) == Some(true) {
                    interrupted = true;
                }
                if let Some(tc_raw) = ev.payload.get("tool_calls").and_then(|v| v.as_str()) {
                    if let Ok(Value::Array(arr)) = serde_json::from_str::<Value>(tc_raw) {
                        if !arr.is_empty() {
                            tool_calls_collected = arr;
                        }
                    }
                }
                break;
            }
            "error" => {
                let err_msg = ev
                    .payload
                    .get("message")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Agent execution error")
                    .to_string();
                if let Some(c) = ev.payload.get("content").and_then(|v| v.as_str()) {
                    if !c.is_empty() {
                        final_text = Some(c.to_string());
                    }
                }
                if ev.payload.get("interrupted").and_then(|v| v.as_bool()) == Some(true) {
                    interrupted = true;
                }
                final_error = Some(err_msg);
                break;
            }
            "prompt.rejected" => {
                let reason = ev
                    .payload
                    .get("reason")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Prompt rejected");
                final_error = Some(reason.to_string());
                break;
            }
            _ => {}
        }
    }

    let text_out = final_text.unwrap_or(delta_text);
    let reasoning_out = final_reasoning.unwrap_or(delta_reasoning);
    let ok = final_error.is_none() && !interrupted;

    Ok(TaskResult {
        ok,
        session_id: sid,
        project_path: req.project_path.clone(),
        text: text_out,
        reasoning: if reasoning_out.is_empty() {
            None
        } else {
            Some(reasoning_out)
        },
        tool_calls: tool_calls_collected,
        usage: last_usage,
        interrupted,
        timed_out,
        error: final_error,
        duration_ms: started.elapsed().as_millis() as u64,
    })
}

fn handle_permission_request(
    client: &mut RpcClient,
    payload: &Value,
    mode: PermissionMode,
    allow_interactive_tty: bool,
    sink: &mut dyn TaskSink,
) -> Result<(), (u8, String)> {
    let request_id = payload
        .get("request_id")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if request_id.is_empty() {
        return Ok(());
    }
    let ptype = payload
        .get("permission_type")
        .and_then(|v| v.as_str())
        .unwrap_or("unknown");
    let target = payload.get("target").and_then(|v| v.as_str()).unwrap_or("");
    let reason = payload.get("reason").and_then(|v| v.as_str()).unwrap_or("");

    let decision: Option<(bool, i64)> = match mode {
        PermissionMode::Wait => {
            sink.on_notice(&format!(
                "[permission:wait] {ptype} on {target:?} (waiting for GUI/client approval)"
            ));
            None
        }
        PermissionMode::Auto => {
            sink.on_notice(&format!("[permission:auto-allow] {ptype} {target}"));
            Some((true, -1))
        }
        PermissionMode::ReadOnly => {
            let allow = matches!(ptype, "file:read" | "network:fetch" | "clipboard:read");
            let tag = if allow { "allow" } else { "deny" };
            sink.on_notice(&format!("[permission:read-only->{tag}] {ptype} {target}"));
            Some((allow, 0))
        }
        PermissionMode::Deny => {
            sink.on_notice(&format!("[permission:deny] {ptype} {target}"));
            Some((false, 0))
        }
        PermissionMode::Ask => {
            if allow_interactive_tty && stdin_is_tty() {
                eprintln!("\n[permission required]");
                eprintln!("  type:   {ptype}");
                eprintln!("  target: {target}");
                if !reason.is_empty() {
                    eprintln!("  reason: {reason}");
                }
                eprint!("Allow? [y]es / [s]ession / [N]o: ");
                let _ = io::stderr().flush();
                let mut line = String::new();
                if io::stdin().read_line(&mut line).is_ok() {
                    let ans = line.trim().to_ascii_lowercase();
                    if ans == "s" || ans == "session" {
                        Some((true, -1))
                    } else if ans == "y" || ans == "yes" {
                        Some((true, 0))
                    } else {
                        Some((false, 0))
                    }
                } else {
                    Some((false, 0))
                }
            } else {
                sink.on_notice(&format!("[permission:non-tty-deny] {ptype} {target}"));
                Some((false, 0))
            }
        }
    };

    if let Some((approved, remember_minutes)) = decision {
        client
            .request(
                "permission.decide",
                json!({
                    "request_id": request_id,
                    "approved": approved,
                    "remember_minutes": remember_minutes,
                }),
                Duration::from_secs(10),
            )
            .map_err(|e| (1u8, format!("permission.decide failed: {e}")))?;
    }
    Ok(())
}

fn handle_clarify_request(
    client: &mut RpcClient,
    payload: &Value,
    mode: PermissionMode,
    allow_interactive_tty: bool,
    sink: &mut dyn TaskSink,
) -> Result<(), (u8, String)> {
    let request_id = payload
        .get("request_id")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let question = payload
        .get("question")
        .and_then(|v| v.as_str())
        .unwrap_or("Clarification requested");

    if mode == PermissionMode::Wait {
        sink.on_notice(&format!("[clarify:wait] {question}"));
        return Ok(());
    }

    let answer = if mode == PermissionMode::Ask && allow_interactive_tty && stdin_is_tty() {
        eprintln!("\n[agent question] {question}");
        if let Some(Value::Array(choices)) = payload.get("choices") {
            for (idx, c) in choices.iter().enumerate() {
                if let Some(label) = c.as_str() {
                    eprintln!("  {}. {label}", idx + 1);
                }
            }
        }
        eprint!("Your answer: ");
        let _ = io::stderr().flush();
        let mut line = String::new();
        let _ = io::stdin().read_line(&mut line);
        let trimmed = line.trim().to_string();
        if trimmed.is_empty() {
            "Proceed with your best judgment.".to_string()
        } else {
            trimmed
        }
    } else {
        sink.on_notice(&format!("[clarify:auto] {question}"));
        "Non-interactive CLI/MCP mode: proceed using your best judgment based on the prompt and available context.".to_string()
    };

    client
        .request(
            "clarify.respond",
            json!({
                "request_id": request_id,
                "answer": answer,
            }),
            Duration::from_secs(10),
        )
        .map_err(|e| (1u8, format!("clarify.respond failed: {e}")))?;

    Ok(())
}

pub fn query_status(client: &mut RpcClient, common: &CommonOpts) -> Result<Value, String> {
    let setup = client
        .request("setup.status", json!({}), Duration::from_secs(10))
        .map_err(|e| e.to_string())?;
    let agents = client
        .request("agent.list", json!({}), Duration::from_secs(10))
        .map_err(|e| e.to_string())?;
    let model_opts = client
        .request("model.options", json!({}), Duration::from_secs(10))
        .unwrap_or(Value::Null);

    let active_agent = agents
        .get("agents")
        .and_then(|v| v.as_array())
        .and_then(|arr| arr.iter().find(|a| a.get("current").and_then(|b| b.as_bool()) == Some(true)))
        .and_then(|a| a.get("name"))
        .and_then(|v| v.as_str())
        .unwrap_or("unknown");

    let active_model = model_opts
        .get("model")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("unknown");
    let active_provider = model_opts
        .get("provider")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("none");

    Ok(json!({
        "endpoint": format!("ws://{}:{}", common.host, common.port),
        "provider_configured": setup.get("provider_configured").and_then(|v| v.as_bool()).unwrap_or(false),
        "active_agent": active_agent,
        "active_model": active_model,
        "active_provider": active_provider,
    }))
}

pub fn query_models_redacted(client: &mut RpcClient) -> Result<Value, String> {
    let res = client
        .request("model.options", json!({}), Duration::from_secs(10))
        .map_err(|e| e.to_string())?;
    let active = res.get("model").and_then(|v| v.as_str()).unwrap_or("");
    let active_provider = res.get("provider").and_then(|v| v.as_str()).unwrap_or("");

    let mut providers_summary: Vec<Value> = Vec::new();
    if let Some(providers) = res.get("providers").and_then(|v| v.as_array()) {
        for p in providers {
            providers_summary.push(json!({
                "name": p.get("name").and_then(|v| v.as_str()).unwrap_or(""),
                "ready": p.get("ready").and_then(|v| v.as_bool()).unwrap_or(false),
                "is_current": p.get("is_current").and_then(|v| v.as_bool()).unwrap_or(false),
                "models": p.get("models").cloned().unwrap_or_else(|| json!([])),
            }));
        }
    }

    Ok(json!({
        "active_model": active,
        "active_provider": active_provider,
        "providers": providers_summary,
    }))
}
