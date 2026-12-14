use crate::backend::{read_gateway_token, resolve_data_dir, ManagedBackend};
use crate::client::RpcClient;
use crate::ops::{
    canonical_project_path, connect_gateway_with_holder, execute_prompt, query_models_redacted,
    query_status, CommonOpts, PermissionMode, TaskRequest, TaskSink,
};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const SUPPORTED_PROTOCOL_VERSIONS: &[&str] = &["2025-06-18", "2025-03-26", "2024-11-05"];
const DEFAULT_PROTOCOL_VERSION: &str = "2024-11-05";

#[derive(Clone)]
pub struct McpConfig {
    pub common: CommonOpts,
    pub default_permission_mode: PermissionMode,
    pub default_timeout_secs: Option<u64>,
}

#[derive(Default)]
struct McpState {
    owned_backend: Option<ManagedBackend>,
    active_session_id: Option<String>,
}

#[derive(Clone)]
struct McpWriter {
    out: Arc<Mutex<io::BufWriter<io::Stdout>>>,
}

impl McpWriter {
    fn new(stdout: io::Stdout) -> Self {
        Self {
            out: Arc::new(Mutex::new(io::BufWriter::new(stdout))),
        }
    }

    fn write_line(&self, val: &Value) -> io::Result<()> {
        let serialized = serde_json::to_string(val)
            .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e.to_string()))?;
        let mut guard = self.out.lock().unwrap_or_else(|e| e.into_inner());
        guard.write_all(serialized.as_bytes())?;
        guard.write_all(b"\n")?;
        guard.flush()
    }

    fn send_progress(&self, token: &Value, progress: u64, message: &str) {
        let note = json!({
            "jsonrpc": "2.0",
            "method": "notifications/progress",
            "params": {
                "progressToken": token,
                "progress": progress,
                "message": message,
            }
        });
        let _ = self.write_line(&note);
    }
}

#[derive(Default)]
struct InFlightRequest {
    cancel_flag: AtomicBool,
    cancelled_by_notification: AtomicBool,
    session_id: Mutex<Option<String>>,
}

struct InFlightGuard {
    map: Arc<Mutex<HashMap<String, Arc<InFlightRequest>>>>,
    key: String,
}

impl Drop for InFlightGuard {
    fn drop(&mut self) {
        let mut guard = self.map.lock().unwrap_or_else(|e| e.into_inner());
        guard.remove(&self.key);
    }
}

struct McpTaskSink {
    writer: McpWriter,
    progress_token: Option<Value>,
    entry: Arc<InFlightRequest>,
    started: Instant,
    last_emit: Option<Instant>,
    progress_seq: u64,
    active_tool: Option<String>,
    thinking_chars: usize,
    answer_chars: usize,
}

impl McpTaskSink {
    fn new(writer: McpWriter, progress_token: Option<Value>, entry: Arc<InFlightRequest>) -> Self {
        Self {
            writer,
            progress_token,
            entry,
            started: Instant::now(),
            last_emit: None,
            progress_seq: 0,
            active_tool: None,
            thinking_chars: 0,
            answer_chars: 0,
        }
    }

    fn emit_progress(&mut self, msg: &str, force: bool) {
        if self.entry.cancelled_by_notification.load(Ordering::SeqCst) {
            return;
        }
        let Some(token) = self.progress_token.as_ref() else {
            return;
        };
        if !force {
            if let Some(last) = self.last_emit {
                if last.elapsed() < Duration::from_secs(2) {
                    return;
                }
            }
        }
        self.progress_seq += 1;
        self.last_emit = Some(Instant::now());
        self.writer.send_progress(token, self.progress_seq, msg);
    }
}

impl TaskSink for McpTaskSink {
    fn on_session(&mut self, session_id: &str, _project_path: Option<&str>) {
        if let Ok(mut sid_guard) = self.entry.session_id.lock() {
            *sid_guard = Some(session_id.to_string());
        }
        self.emit_progress(&format!("Session {session_id} started"), true);
    }

    fn on_thinking_delta(&mut self, chunk: &str) {
        self.thinking_chars += chunk.chars().count();
        let chars = self.thinking_chars;
        self.emit_progress(&format!("Thinking... ({chars} chars)"), false);
    }

    fn on_message_delta(&mut self, chunk: &str) {
        self.answer_chars += chunk.chars().count();
        let chars = self.answer_chars;
        self.emit_progress(&format!("Generating response... ({chars} chars)"), false);
    }

    fn on_tool_start(&mut self, name: &str) {
        self.active_tool = Some(name.to_string());
        self.emit_progress(&format!("Running tool: {name}"), true);
    }

    fn on_tool_complete(&mut self, name: &str, status: &str, duration_s: f64) {
        self.active_tool = None;
        self.emit_progress(&format!("Tool {name} {status} ({duration_s:.1}s)"), true);
    }

    fn on_notice(&mut self, msg: &str) {
        self.emit_progress(msg, true);
    }

    fn on_idle_tick(&mut self) {
        let should_heartbeat = self
            .last_emit
            .map(|t| t.elapsed() >= Duration::from_secs(3))
            .unwrap_or_else(|| self.started.elapsed() >= Duration::from_secs(3));
        if !should_heartbeat {
            return;
        }
        let elapsed = self.started.elapsed().as_secs();
        if let Some(tool) = self.active_tool.clone() {
            self.emit_progress(&format!("Waiting for tool {tool} ({elapsed}s)..."), true);
        } else {
            self.emit_progress(&format!("Working ({elapsed}s)..."), true);
        }
    }
}

pub fn serve_stdio(cfg: McpConfig) -> u8 {
    let stdin = io::stdin();
    let writer = McpWriter::new(io::stdout());
    let cfg = Arc::new(cfg);
    let state = Arc::new(Mutex::new(McpState::default()));
    let in_flight: Arc<Mutex<HashMap<String, Arc<InFlightRequest>>>> =
        Arc::new(Mutex::new(HashMap::new()));
    let mut workers: Vec<thread::JoinHandle<()>> = Vec::new();

    for line_res in stdin.lock().lines() {
        workers.retain(|h| !h.is_finished());

        let line = match line_res {
            Ok(l) => l,
            Err(e) => {
                eprintln!("[pebble-mcp] stdin read error: {e}");
                join_workers(workers);
                return 1;
            }
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }

        let req: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(e) => {
                let err_resp = json!({
                    "jsonrpc": "2.0",
                    "id": Value::Null,
                    "error": { "code": -32700, "message": format!("Parse error: {e}") }
                });
                if writer.write_line(&err_resp).is_err() {
                    join_workers(workers);
                    return 1;
                }
                continue;
            }
        };

        let method = req.get("method").and_then(|v| v.as_str()).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or_else(|| json!({}));

        let Some(id) = req.get("id").cloned() else {
            if method == "notifications/cancelled" {
                handle_cancellation_notification(&params, &cfg, &in_flight);
            }
            continue;
        };

        if method == "tools/call" {
            let cfg_cl = Arc::clone(&cfg);
            let state_cl = Arc::clone(&state);
            let writer_cl = writer.clone();
            let in_flight_cl = Arc::clone(&in_flight);
            let entry = Arc::new(InFlightRequest::default());
            let id_key = canonical_id_key(&id);

            if let Some(ref key) = id_key {
                let mut guard = in_flight.lock().unwrap_or_else(|e| e.into_inner());
                guard.insert(key.clone(), Arc::clone(&entry));
            }

            let handle = thread::spawn(move || {
                let _guard = id_key.map(|key| InFlightGuard {
                    map: in_flight_cl,
                    key,
                });
                let outcome = handle_tools_call(&params, &cfg_cl, &state_cl, &writer_cl, &entry);
                if entry.cancelled_by_notification.load(Ordering::SeqCst) {
                    return;
                }
                let resp = format_jsonrpc_response(id, outcome);
                let _ = writer_cl.write_line(&resp);
            });
            workers.push(handle);
            continue;
        }

        let outcome = handle_fast_request(method, &params);
        let resp = format_jsonrpc_response(id, outcome);
        if writer.write_line(&resp).is_err() {
            join_workers(workers);
            return 1;
        }
    }

    join_workers(workers);
    0
}

fn join_workers(workers: Vec<thread::JoinHandle<()>>) {
    for h in workers {
        let _ = h.join();
    }
}

fn canonical_id_key(id: &Value) -> Option<String> {
    match id {
        Value::String(_) | Value::Number(_) => serde_json::to_string(id).ok(),
        _ => None,
    }
}

fn format_jsonrpc_response(id: Value, outcome: Result<Value, (i32, String)>) -> Value {
    match outcome {
        Ok(result) => json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": result,
        }),
        Err((code, message)) => json!({
            "jsonrpc": "2.0",
            "id": id,
            "error": { "code": code, "message": message },
        }),
    }
}

fn handle_cancellation_notification(
    params: &Value,
    cfg: &McpConfig,
    in_flight: &Arc<Mutex<HashMap<String, Arc<InFlightRequest>>>>,
) {
    let Some(id_key) = params.get("requestId").and_then(canonical_id_key) else {
        return;
    };
    let entry = {
        let guard = in_flight.lock().unwrap_or_else(|e| e.into_inner());
        guard.get(&id_key).cloned()
    };
    let Some(entry) = entry else {
        return;
    };

    entry
        .cancelled_by_notification
        .store(true, Ordering::SeqCst);
    entry.cancel_flag.store(true, Ordering::SeqCst);

    let maybe_sid = entry
        .session_id
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    if let Some(sid) = maybe_sid {
        let common = cfg.common.clone();
        thread::spawn(move || {
            send_session_interrupt_best_effort(&common, &sid);
        });
    }
}

fn send_session_interrupt_best_effort(common: &CommonOpts, sid: &str) {
    let Some(data_dir) = resolve_data_dir() else {
        return;
    };
    let Ok(token) = read_gateway_token(&data_dir) else {
        return;
    };
    let Ok(mut client) = RpcClient::connect(&common.host, common.port, &token, Duration::from_secs(2))
    else {
        return;
    };
    let _ = client.request(
        "session.interrupt",
        json!({ "session_id": sid }),
        Duration::from_secs(3),
    );
    client.close();
}

fn handle_fast_request(method: &str, params: &Value) -> Result<Value, (i32, String)> {
    match method {
        "initialize" => Ok(handle_initialize(params)),
        "ping" => Ok(json!({})),
        "tools/list" => Ok(json!({ "tools": tool_definitions() })),
        "resources/list" => Ok(json!({ "resources": [] })),
        "prompts/list" => Ok(json!({ "prompts": [] })),
        other => Err((-32601, format!("Method not found: {other}"))),
    }
}

fn handle_initialize(params: &Value) -> Value {
    let requested = params
        .get("protocolVersion")
        .and_then(|v| v.as_str())
        .unwrap_or(DEFAULT_PROTOCOL_VERSION);
    let negotiated = if SUPPORTED_PROTOCOL_VERSIONS.contains(&requested) {
        requested
    } else {
        DEFAULT_PROTOCOL_VERSION
    };

    json!({
        "protocolVersion": negotiated,
        "capabilities": {
            "tools": {
                "listChanged": false
            }
        },
        "serverInfo": {
            "name": "pebble-agent",
            "version": env!("CARGO_PKG_VERSION")
        },
        "instructions": "Use these tools to delegate tasks to Pebble Agent (local workspace tools, configured LLM providers, skills, MCP tools, memory, and built-in browser when Pebble desktop app is open). Call pebble_list_agents or pebble_list_models to inspect available specialists/models, then invoke pebble_run_task. By default, pebble_run_task automatically stays in the same active Pebble session across calls; only set new_session=true when a fresh unrelated context is strictly necessary or explicitly requested by the user."
    })
}

fn tool_definitions() -> Value {
    json!([
        {
            "name": "pebble_run_task",
            "description": "Execute a prompt or sub-task using Pebble Agent and return the final response along with session_id, tool_calls, and token usage. Reuses the active Pebble session automatically across calls unless new_session=true or a different session_id is explicitly provided. When Pebble desktop app is open, execution is also visible live in the UI and built-in browser tools are available.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "Clear instructions or prompt for Pebble Agent to execute."
                    },
                    "cwd": {
                        "type": "string",
                        "description": "Project workspace directory path for this task."
                    },
                    "session_id": {
                        "type": "string",
                        "description": "Optional explicit Pebble session ID to target. Omit to continue the active session automatically."
                    },
                    "new_session": {
                        "type": "boolean",
                        "description": "Set to true ONLY when starting a brand-new unrelated session is necessary or explicitly requested by the user."
                    },
                    "agent": {
                        "type": "string",
                        "description": "Optional agent profile name to switch to before running (see pebble_list_agents)."
                    },
                    "model": {
                        "type": "string",
                        "description": "Optional model ID to switch to before running (see pebble_list_models)."
                    },
                    "permission_mode": {
                        "type": "string",
                        "enum": ["read-only", "auto", "deny", "wait"],
                        "description": "How tool permission prompts are handled: read-only (approve reads, deny writes/exec), auto (approve all for this session), deny (deny prompted actions), wait (let open desktop UI decide)."
                    },
                    "timeout_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Maximum execution seconds before interrupting the turn."
                    },
                    "include_reasoning": {
                        "type": "boolean",
                        "description": "Whether to include model reasoning text in the response."
                    }
                },
                "required": ["prompt"]
            }
        },
        {
            "name": "pebble_status",
            "description": "Check Pebble Agent gateway status, provider configuration readiness, active agent, and active model.",
            "inputSchema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "pebble_list_agents",
            "description": "List available Pebble Agent profiles (name, description, and which profile is currently active).",
            "inputSchema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "pebble_list_models",
            "description": "List configured providers and models available in Pebble Agent (API keys redacted), plus the currently active model.",
            "inputSchema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "pebble_list_sessions",
            "description": "List recent Pebble Agent sessions, optionally filtered by project_path.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_path": {
                        "type": "string",
                        "description": "Filter sessions belonging to this workspace path."
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 200,
                        "description": "Maximum number of sessions to return (default 20)."
                    }
                }
            }
        },
        {
            "name": "pebble_get_session",
            "description": "Retrieve full metadata and message transcript for an existing Pebble session_id.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "Pebble session ID to inspect."
                    },
                    "max_messages": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Keep only the most recent N messages in output."
                    }
                },
                "required": ["session_id"]
            }
        },
        {
            "name": "pebble_interrupt_session",
            "description": "Interrupt a currently running Pebble Agent turn for the given session_id (or all running turns if omitted).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "Optional session ID to interrupt."
                    }
                }
            }
        }
    ])
}

fn handle_tools_call(
    params: &Value,
    cfg: &McpConfig,
    state: &Arc<Mutex<McpState>>,
    writer: &McpWriter,
    entry: &Arc<InFlightRequest>,
) -> Result<Value, (i32, String)> {
    let tool_name = params
        .get("name")
        .and_then(|v| v.as_str())
        .ok_or((-32602, "Missing tool name".to_string()))?;
    let args = params.get("arguments").cloned().unwrap_or_else(|| json!({}));
    if !args.is_object() {
        return Err((-32602, "Tool arguments must be an object".to_string()));
    }

    let progress_token = params
        .get("_meta")
        .and_then(|m| m.get("progressToken"))
        .filter(|v| v.is_string() || v.is_number())
        .cloned();

    match tool_name {
        "pebble_run_task" => call_run_task(&args, cfg, state, writer, progress_token, entry),
        "pebble_status" => call_simple(cfg, state, |client| query_status(client, &cfg.common)),
        "pebble_list_agents" => call_simple(cfg, state, |client| {
            client
                .request("agent.list", json!({}), Duration::from_secs(10))
                .map_err(|e| e.to_string())
        }),
        "pebble_list_models" => call_simple(cfg, state, query_models_redacted),
        "pebble_list_sessions" => {
            let project_path = args
                .get("project_path")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(ToString::to_string);
            let limit = args.get("limit").and_then(|v| v.as_u64()).unwrap_or(20);
            call_simple(cfg, state, |client| {
                let mut rpc_params = json!({ "limit": limit });
                if let Some(p) = project_path {
                    rpc_params["project_path"] = Value::String(p);
                }
                client
                    .request("session.list", rpc_params, Duration::from_secs(10))
                    .map_err(|e| e.to_string())
            })
        }
        "pebble_get_session" => {
            let sid = args
                .get("session_id")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .ok_or((-32602, "Missing required argument: session_id".to_string()))?
                .to_string();
            let max_messages = args.get("max_messages").and_then(|v| v.as_u64());
            call_simple(cfg, state, |client| {
                let mut res = client
                    .request("session.resume", json!({ "session_id": sid }), Duration::from_secs(15))
                    .map_err(|e| e.to_string())?;
                if let Some(limit) = max_messages {
                    if let Some(Value::Array(msgs)) = res.get_mut("messages") {
                        let len = msgs.len();
                        let keep = limit as usize;
                        if len > keep {
                            msgs.drain(..len - keep);
                        }
                    }
                }
                Ok(res)
            })
        }
        "pebble_interrupt_session" => {
            let sid = args
                .get("session_id")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(ToString::to_string);
            call_simple(cfg, state, |client| {
                let rpc_params = match sid {
                    Some(s) => json!({ "session_id": s }),
                    None => json!({}),
                };
                client
                    .request("session.interrupt", rpc_params, Duration::from_secs(10))
                    .map_err(|e| e.to_string())
            })
        }
        unknown => Err((-32602, format!("Unknown tool: {unknown}"))),
    }
}

fn connect_from_state(cfg: &McpConfig, state: &Arc<Mutex<McpState>>) -> Result<RpcClient, String> {
    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner());
    connect_gateway_with_holder(&cfg.common, &mut guard.owned_backend)
        .map(|(client, _)| client)
        .map_err(|(_, msg)| msg)
}

fn call_simple<F>(
    cfg: &McpConfig,
    state: &Arc<Mutex<McpState>>,
    op: F,
) -> Result<Value, (i32, String)>
where
    F: FnOnce(&mut RpcClient) -> Result<Value, String>,
{
    let mut client = match connect_from_state(cfg, state) {
        Ok(c) => c,
        Err(msg) => return Ok(mcp_error_result(&msg, None)),
    };
    let outcome = op(&mut client);
    client.close();
    match outcome {
        Ok(val) => {
            let text = serde_json::to_string_pretty(&val).unwrap_or_else(|_| val.to_string());
            Ok(mcp_ok_result(&text, Some(val)))
        }
        Err(msg) => Ok(mcp_error_result(&msg, None)),
    }
}

fn call_run_task(
    args: &Value,
    cfg: &McpConfig,
    state: &Arc<Mutex<McpState>>,
    writer: &McpWriter,
    progress_token: Option<Value>,
    entry: &Arc<InFlightRequest>,
) -> Result<Value, (i32, String)> {
    let prompt = args
        .get("prompt")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or((-32602, "Missing required argument: prompt".to_string()))?
        .to_string();

    let cwd_raw = args
        .get("cwd")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty());

    let session_id = args
        .get("session_id")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string);

    let new_session = args
        .get("new_session")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);

    let agent = args
        .get("agent")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string);

    let model = args
        .get("model")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string);

    let permission_mode = match args.get("permission_mode").and_then(|v| v.as_str()) {
        Some(raw) => {
            let parsed = PermissionMode::parse(raw).map_err(|m| (-32602, m))?;
            if parsed == PermissionMode::Ask {
                PermissionMode::ReadOnly
            } else {
                parsed
            }
        }
        None => cfg.default_permission_mode,
    };

    let timeout_secs = args
        .get("timeout_seconds")
        .and_then(|v| v.as_u64())
        .or(cfg.default_timeout_secs);

    let include_reasoning = args
        .get("include_reasoning")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);

    let (mut client, fallback_session_id) = {
        let mut guard = state.lock().unwrap_or_else(|e| e.into_inner());
        let client = match connect_gateway_with_holder(&cfg.common, &mut guard.owned_backend) {
            Ok((c, _)) => c,
            Err((_, msg)) => return Ok(mcp_error_result(&msg, None)),
        };
        let fallback = if session_id.is_none() && !new_session {
            guard.active_session_id.clone()
        } else {
            None
        };
        (client, fallback)
    };

    if entry.cancel_flag.load(Ordering::SeqCst) {
        client.close();
        return Ok(mcp_error_result("Task cancelled", None));
    }

    // When the MCP caller omits `cwd`, never inherit the host app's binary folder
    // (e.g. Antigravity's AppData install dir); resolve Pebble's active project instead.
    let project_path = match cwd_raw {
        Some(raw) => canonical_project_path(Some(raw), false),
        None => resolve_active_gateway_project(&mut client),
    };

    let req = TaskRequest {
        prompt,
        session_id,
        fallback_session_id,
        project_path,
        agent,
        model,
        permission_mode,
        timeout_secs,
        allow_interactive_tty: false,
    };

    let mut sink = McpTaskSink::new(writer.clone(), progress_token, Arc::clone(entry));
    let outcome = execute_prompt(&mut client, &req, Some(&entry.cancel_flag), &mut sink);
    client.close();

    match outcome {
        Ok(mut res) => {
            if !res.session_id.is_empty() {
                if let Ok(mut guard) = state.lock() {
                    guard.active_session_id = Some(res.session_id.clone());
                }
            }
            if !include_reasoning {
                res.reasoning = None;
            }
            let summary = res.to_summary_json();
            let display_text = if res.ok {
                if res.text.is_empty() {
                    format!("[session_id: {}] (completed with empty text)", res.session_id)
                } else {
                    format!("{}\n\n[session_id: {}]", res.text, res.session_id)
                }
            } else {
                let err_detail = res
                    .error
                    .as_deref()
                    .unwrap_or(if res.timed_out {
                        "Task timed out"
                    } else if res.interrupted {
                        "Task interrupted"
                    } else {
                        "Task failed"
                    });
                if res.text.is_empty() {
                    format!("Error ({err_detail}) [session_id: {}]", res.session_id)
                } else {
                    format!(
                        "{}\n\nError ({err_detail}) [session_id: {}]",
                        res.text, res.session_id
                    )
                }
            };

            if res.ok {
                Ok(mcp_ok_result(&display_text, Some(summary)))
            } else {
                Ok(mcp_error_result(&display_text, Some(summary)))
            }
        }
        Err((_, msg)) => Ok(mcp_error_result(&msg, None)),
    }
}

fn resolve_active_gateway_project(client: &mut RpcClient) -> Option<String> {
    let res = client
        .request("project.list", json!({}), Duration::from_secs(5))
        .ok()?;
    res.get("active")
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
}

fn mcp_ok_result(text: &str, structured: Option<Value>) -> Value {
    let mut obj = json!({
        "content": [{ "type": "text", "text": text }],
        "isError": false
    });
    if let Some(s) = structured {
        obj["structuredContent"] = s;
    }
    obj
}

fn mcp_error_result(text: &str, structured: Option<Value>) -> Value {
    let mut obj = json!({
        "content": [{ "type": "text", "text": text }],
        "isError": true
    });
    if let Some(s) = structured {
        obj["structuredContent"] = s;
    }
    obj
}
