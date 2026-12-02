mod backend;
mod client;
mod mcp;
mod ops;
mod ws;

use backend::{
    discover_backend, is_gateway_ready, is_port_open, read_daemon_pid, resolve_data_dir,
    spawn_backend, stop_daemon, ManagedBackend,
};
use client::RpcClient;
use mcp::{serve_stdio, McpConfig};
use ops::{
    canonical_project_path, clean_windows_verbatim, connect_gateway_with_holder, execute_prompt,
    query_models_redacted, query_status, stdin_is_tty, CommonOpts, PermissionMode, TaskRequest,
    TaskSink,
};
use serde_json::{json, Value};
use std::env;
use std::io::{self, Read, Write};
use std::path::Path;
use std::process::{Command, ExitCode};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

const VERSION: &str = env!("CARGO_PKG_VERSION");

static INTERRUPTED: AtomicBool = AtomicBool::new(false);

#[cfg(windows)]
extern "system" {
    fn SetConsoleCtrlHandler(
        handler: Option<unsafe extern "system" fn(u32) -> i32>,
        add: i32,
    ) -> i32;
}

#[cfg(windows)]
unsafe extern "system" fn ctrl_handler(_ctrl_type: u32) -> i32 {
    if INTERRUPTED.swap(true, Ordering::SeqCst) {
        return 0;
    }
    1
}

fn install_ctrl_c_handler() {
    #[cfg(windows)]
    unsafe {
        SetConsoleCtrlHandler(Some(ctrl_handler), 1);
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum OutputFormat {
    Text,
    Json,
    StreamJson,
}

struct RunOpts {
    common: CommonOpts,
    session_id: Option<String>,
    cwd: Option<String>,
    no_cwd: bool,
    agent: Option<String>,
    model: Option<String>,
    format: OutputFormat,
    permission_mode: Option<PermissionMode>,
    timeout_secs: Option<u64>,
    quiet: bool,
    show_thinking: bool,
    show_tools: bool,
    use_stdin: bool,
    prompt_parts: Vec<String>,
}

struct CliTaskSink {
    format: OutputFormat,
    quiet: bool,
    show_thinking: bool,
    show_tools: bool,
    thinking_header_printed: bool,
    answer_started: bool,
}

impl CliTaskSink {
    fn new(opts: &RunOpts) -> Self {
        Self {
            format: opts.format,
            quiet: opts.quiet,
            show_thinking: opts.show_thinking,
            show_tools: opts.show_tools,
            thinking_header_printed: false,
            answer_started: false,
        }
    }
}

impl TaskSink for CliTaskSink {
    fn on_session(&mut self, session_id: &str, project_path: Option<&str>) {
        if self.format == OutputFormat::StreamJson {
            emit_ndjson(&json!({
                "type": "session",
                "session_id": session_id,
                "project_path": project_path,
            }));
        } else if self.format == OutputFormat::Text && !self.quiet {
            eprintln!("[pebble] session={session_id}");
        }
    }

    fn on_event(&mut self, event_type: &str, payload: &Value) {
        if self.format == OutputFormat::StreamJson {
            emit_ndjson(&json!({
                "type": event_type,
                "payload": payload,
            }));
        }
    }

    fn on_thinking_delta(&mut self, chunk: &str) {
        if self.format == OutputFormat::Text && self.show_thinking {
            if !self.thinking_header_printed {
                self.thinking_header_printed = true;
                eprint!("[thinking] ");
            }
            eprint!("{chunk}");
            let _ = io::stderr().flush();
        }
    }

    fn on_message_delta(&mut self, chunk: &str) {
        if self.format == OutputFormat::Text {
            if self.thinking_header_printed && !self.answer_started {
                eprintln!();
            }
            self.answer_started = true;
            print!("{chunk}");
            let _ = io::stdout().flush();
        }
    }

    fn on_tool_start(&mut self, name: &str) {
        if self.format == OutputFormat::Text && self.show_tools {
            eprintln!("\n[tool:start] {name}");
        }
    }

    fn on_tool_complete(&mut self, name: &str, status: &str, duration_s: f64) {
        if self.format == OutputFormat::Text && self.show_tools {
            eprintln!("[tool:{status}] {name} ({duration_s:.2}s)");
        }
    }

    fn on_notice(&mut self, msg: &str) {
        if self.format == OutputFormat::Text && !self.quiet {
            eprintln!("\n{msg}");
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        print_help();
        return ExitCode::from(0);
    }

    match args[0].as_str() {
        "-h" | "--help" | "help" => {
            print_help();
            ExitCode::from(0)
        }
        "-V" | "--version" | "version" => {
            println!("pebble {VERSION}");
            ExitCode::from(0)
        }
        "run" => match run_command(&args[1..]) {
            Ok(code) => ExitCode::from(code),
            Err((code, msg)) => {
                eprintln!("Error: {msg}");
                ExitCode::from(code)
            }
        },
        "mcp" => cmd_mcp_entry(&args[1..]),
        "status" => simple_command(&args[1..], cmd_status),
        "agents" => simple_command(&args[1..], cmd_agents),
        "models" => simple_command(&args[1..], cmd_models),
        "sessions" => cmd_sessions_entry(&args[1..]),
        "daemon" => cmd_daemon_entry(&args[1..]),
        "rpc" => cmd_rpc_entry(&args[1..]),
        "path-install" => cmd_path_install(),
        other => {
            if other.starts_with('-') {
                eprintln!("Unknown option: {other}\nRun 'pebble --help' for usage.");
            } else {
                eprintln!("Unknown command: {other}\nRun 'pebble --help' for usage.");
            }
            ExitCode::from(2)
        }
    }
}

fn simple_command<F>(args: &[String], handler: F) -> ExitCode
where
    F: FnOnce(&CommonOpts, &mut RpcClient) -> Result<(), (u8, String)>,
{
    let mut common = CommonOpts::default();
    let mut i = 0;
    while i < args.len() {
        match parse_common_flag(args, &mut i, &mut common) {
            Ok(true) => {}
            Ok(false) => {
                if args[i] == "-h" || args[i] == "--help" {
                    print_help();
                    return ExitCode::from(0);
                }
                eprintln!("Unknown argument: {}", args[i]);
                return ExitCode::from(2);
            }
            Err(msg) => {
                eprintln!("Error: {msg}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    let mut holder: Option<ManagedBackend> = None;
    match connect_gateway_with_holder(&common, &mut holder) {
        Ok((mut client, _)) => {
            let res = handler(&common, &mut client);
            client.close();
            match res {
                Ok(()) => ExitCode::from(0),
                Err((code, msg)) => {
                    eprintln!("Error: {msg}");
                    ExitCode::from(code)
                }
            }
        }
        Err((code, msg)) => {
            eprintln!("Error: {msg}");
            ExitCode::from(code)
        }
    }
}

fn parse_common_flag(args: &[String], i: &mut usize, common: &mut CommonOpts) -> Result<bool, String> {
    let flag = args[*i].as_str();
    match flag {
        "--host" => {
            *i += 1;
            let val = args.get(*i).ok_or("--host requires a value")?;
            common.host = val.clone();
            Ok(true)
        }
        "--port" => {
            *i += 1;
            let val = args.get(*i).ok_or("--port requires a value")?;
            common.port = val
                .parse::<u16>()
                .map_err(|_| format!("Invalid port: {val}"))?;
            Ok(true)
        }
        "--backend" => {
            *i += 1;
            let val = args.get(*i).ok_or("--backend requires a path")?;
            common.backend_path = Some(val.clone());
            Ok(true)
        }
        "--no-start" => {
            common.no_start = true;
            Ok(true)
        }
        "--keep-alive" => {
            common.keep_alive = true;
            Ok(true)
        }
        "--json" => {
            common.json = true;
            Ok(true)
        }
        _ => Ok(false),
    }
}

fn cmd_mcp_entry(args: &[String]) -> ExitCode {
    let mut common = CommonOpts::default();
    let mut default_permission_mode = PermissionMode::ReadOnly;
    let mut default_timeout_secs: Option<u64> = Some(300);

    let mut i = 0;
    while i < args.len() {
        let arg = args[i].as_str();
        if arg == "-h" || arg == "--help" {
            print_mcp_help();
            return ExitCode::from(0);
        }
        match parse_common_flag(args, &mut i, &mut common) {
            Ok(true) => {
                i += 1;
                continue;
            }
            Ok(false) => {}
            Err(m) => {
                eprintln!("Error: {m}");
                return ExitCode::from(2);
            }
        }
        match arg {
            "--permission-mode" | "--default-permission-mode" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("Error: --permission-mode requires a value");
                    return ExitCode::from(2);
                };
                match PermissionMode::parse(v) {
                    Ok(PermissionMode::Ask) => {
                        default_permission_mode = PermissionMode::ReadOnly;
                    }
                    Ok(m) => default_permission_mode = m,
                    Err(m) => {
                        eprintln!("Error: {m}");
                        return ExitCode::from(2);
                    }
                }
            }
            "--timeout" | "--default-timeout" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("Error: --timeout requires seconds");
                    return ExitCode::from(2);
                };
                match v.parse::<u64>() {
                    Ok(0) => default_timeout_secs = None,
                    Ok(s) => default_timeout_secs = Some(s),
                    Err(_) => {
                        eprintln!("Error: invalid timeout '{v}'");
                        return ExitCode::from(2);
                    }
                }
            }
            other => {
                eprintln!("Unknown argument for 'mcp': {other}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    let code = serve_stdio(McpConfig {
        common,
        default_permission_mode,
        default_timeout_secs,
    });
    ExitCode::from(code)
}

fn run_command(args: &[String]) -> Result<u8, (u8, String)> {
    let mut opts = RunOpts {
        common: CommonOpts::default(),
        session_id: None,
        cwd: None,
        no_cwd: false,
        agent: None,
        model: None,
        format: OutputFormat::Text,
        permission_mode: None,
        timeout_secs: None,
        quiet: false,
        show_thinking: false,
        show_tools: true,
        use_stdin: false,
        prompt_parts: Vec::new(),
    };

    let mut i = 0;
    while i < args.len() {
        let arg = args[i].as_str();
        if arg == "-h" || arg == "--help" {
            print_run_help();
            return Ok(0);
        }
        if parse_common_flag(args, &mut i, &mut opts.common).map_err(|m| (2u8, m))? {
            if arg == "--json" {
                opts.format = OutputFormat::Json;
            }
            i += 1;
            continue;
        }
        match arg {
            "-s" | "--session" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--session requires a session id".to_string()))?;
                opts.session_id = Some(v.clone());
            }
            "-C" | "--cwd" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--cwd requires a directory path".to_string()))?;
                opts.cwd = Some(v.clone());
            }
            "--no-cwd" => opts.no_cwd = true,
            "--agent" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--agent requires an agent name".to_string()))?;
                opts.agent = Some(v.clone());
            }
            "--model" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--model requires a model name".to_string()))?;
                opts.model = Some(v.clone());
            }
            "--stream-json" => opts.format = OutputFormat::StreamJson,
            "--permission-mode" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--permission-mode requires a value".to_string()))?;
                opts.permission_mode = Some(PermissionMode::parse(v).map_err(|m| (2u8, m))?);
            }
            "--timeout" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or((2u8, "--timeout requires seconds".to_string()))?;
                let secs = v
                    .parse::<u64>()
                    .map_err(|_| (2u8, format!("Invalid --timeout value: {v}")))?;
                opts.timeout_secs = Some(secs);
            }
            "-q" | "--quiet" => {
                opts.quiet = true;
                opts.show_tools = false;
            }
            "--show-thinking" => opts.show_thinking = true,
            "--no-tools" => opts.show_tools = false,
            "--stdin" | "-" => opts.use_stdin = true,
            "--" => {
                for rest in &args[i + 1..] {
                    opts.prompt_parts.push(rest.clone());
                }
                break;
            }
            _ if arg.starts_with('-') => {
                return Err((2, format!("Unknown flag for 'run': {arg}")));
            }
            _ => opts.prompt_parts.push(args[i].clone()),
        }
        i += 1;
    }

    let prompt = read_prompt(&opts)?;
    if prompt.trim().is_empty() {
        return Err((
            2,
            "Prompt cannot be empty. Pass prompt text or '-' / --stdin.".into(),
        ));
    }

    let project_path = canonical_project_path(opts.cwd.as_deref(), opts.no_cwd);

    install_ctrl_c_handler();
    INTERRUPTED.store(false, Ordering::SeqCst);

    let mut holder: Option<ManagedBackend> = None;
    let (mut client, spawned_by_cli) = connect_gateway_with_holder(&opts.common, &mut holder)?;

    let permission_mode = opts.permission_mode.unwrap_or_else(|| {
        if stdin_is_tty() {
            PermissionMode::Ask
        } else if spawned_by_cli {
            PermissionMode::ReadOnly
        } else {
            PermissionMode::Wait
        }
    });

    let req = TaskRequest {
        prompt,
        session_id: opts.session_id.clone(),
        fallback_session_id: None,
        project_path,
        agent: opts.agent.clone(),
        model: opts.model.clone(),
        permission_mode,
        timeout_secs: opts.timeout_secs,
        allow_interactive_tty: true,
    };

    let mut sink = CliTaskSink::new(&opts);
    let res = execute_prompt(&mut client, &req, Some(&INTERRUPTED), &mut sink);
    client.close();

    let result = res?;
    let summary = result.to_summary_json();

    match opts.format {
        OutputFormat::Text => {
            if !sink.answer_started && !result.text.is_empty() {
                print!("{}", result.text);
            }
            if !result.text.ends_with('\n') && !result.text.is_empty() {
                println!();
            }
            if let Some(err) = result.error.as_deref() {
                eprintln!("[pebble:error] {err}");
            }
        }
        OutputFormat::Json => {
            println!(
                "{}",
                serde_json::to_string_pretty(&summary).unwrap_or_else(|_| summary.to_string())
            );
        }
        OutputFormat::StreamJson => {
            emit_ndjson(&summary);
        }
    }

    if result.timed_out {
        Ok(124)
    } else if result.interrupted && result.error.is_none() {
        Ok(130)
    } else if result.error.is_some() {
        Ok(1)
    } else {
        Ok(0)
    }
}

fn read_prompt(opts: &RunOpts) -> Result<String, (u8, String)> {
    if opts.use_stdin {
        let mut buf = String::new();
        io::stdin()
            .read_to_string(&mut buf)
            .map_err(|e| (2u8, format!("Failed to read stdin: {e}")))?;
        if opts.prompt_parts.is_empty() {
            return Ok(buf);
        }
        return Ok(format!("{}\n\n{}", opts.prompt_parts.join(" "), buf));
    }
    Ok(opts.prompt_parts.join(" "))
}

fn emit_ndjson(v: &Value) {
    println!("{}", v);
    let _ = io::stdout().flush();
}

fn cmd_status(common: &CommonOpts, client: &mut RpcClient) -> Result<(), (u8, String)> {
    let out = query_status(client, common).map_err(|e| (1u8, e))?;
    if common.json {
        println!("{}", serde_json::to_string_pretty(&out).unwrap());
    } else {
        let configured = out
            .get("provider_configured")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let active_agent = out.get("active_agent").and_then(|v| v.as_str()).unwrap_or("unknown");
        let active_provider = out.get("active_provider").and_then(|v| v.as_str()).unwrap_or("none");
        let active_model = out.get("active_model").and_then(|v| v.as_str()).unwrap_or("unknown");
        println!("Gateway:    ws://{}:{} (connected)", common.host, common.port);
        println!("Configured: {configured}");
        println!("Agent:      {active_agent}");
        println!("Provider:   {active_provider}");
        println!("Model:      {active_model}");
    }
    Ok(())
}

fn cmd_agents(common: &CommonOpts, client: &mut RpcClient) -> Result<(), (u8, String)> {
    let res = client
        .request("agent.list", json!({}), Duration::from_secs(10))
        .map_err(|e| (1u8, e.to_string()))?;
    if common.json {
        println!("{}", serde_json::to_string_pretty(&res).unwrap());
    } else if let Some(arr) = res.get("agents").and_then(|v| v.as_array()) {
        for a in arr {
            let mark = if a.get("current").and_then(|v| v.as_bool()) == Some(true) {
                "*"
            } else {
                " "
            };
            let name = a.get("name").and_then(|v| v.as_str()).unwrap_or("");
            let desc = a.get("description").and_then(|v| v.as_str()).unwrap_or("");
            println!("{mark} {name:<20} {desc}");
        }
    }
    Ok(())
}

fn cmd_models(common: &CommonOpts, client: &mut RpcClient) -> Result<(), (u8, String)> {
    let out = query_models_redacted(client).map_err(|e| (1u8, e))?;
    if common.json {
        println!("{}", serde_json::to_string_pretty(&out).unwrap());
        return Ok(());
    }

    let active = out.get("active_model").and_then(|v| v.as_str()).unwrap_or("");
    let active_provider = out
        .get("active_provider")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    println!("Active model: {active} (provider: {active_provider})");
    if let Some(providers) = out.get("providers").and_then(|v| v.as_array()) {
        for p in providers {
            let pname = p.get("name").and_then(|v| v.as_str()).unwrap_or("provider");
            let ready = p.get("ready").and_then(|v| v.as_bool()).unwrap_or(false);
            let ready_tag = if ready { "ready" } else { "unconfigured" };
            println!("\n[{pname}] ({ready_tag})");
            if let Some(models) = p.get("models").and_then(|v| v.as_array()) {
                for m in models {
                    if let Some(name) = m.as_str() {
                        let mark = if name == active { "*" } else { " " };
                        println!("  {mark} {name}");
                    }
                }
            }
        }
    }
    Ok(())
}

fn cmd_sessions_entry(args: &[String]) -> ExitCode {
    let mut common = CommonOpts::default();
    let mut limit: u64 = 20;
    let mut project_path: Option<String> = None;
    let mut i = 0;
    while i < args.len() {
        match parse_common_flag(args, &mut i, &mut common) {
            Ok(true) => {}
            Ok(false) => match args[i].as_str() {
                "--limit" => {
                    i += 1;
                    let Some(v) = args.get(i) else {
                        eprintln!("Error: --limit requires a number");
                        return ExitCode::from(2);
                    };
                    limit = match v.parse::<u64>() {
                        Ok(n) => n,
                        Err(_) => {
                            eprintln!("Error: invalid --limit: {v}");
                            return ExitCode::from(2);
                        }
                    };
                }
                "--cwd" | "-C" => {
                    i += 1;
                    let Some(v) = args.get(i) else {
                        eprintln!("Error: --cwd requires a path");
                        return ExitCode::from(2);
                    };
                    project_path = Some(v.clone());
                }
                "-h" | "--help" => {
                    print_help();
                    return ExitCode::from(0);
                }
                other => {
                    eprintln!("Unknown argument: {other}");
                    return ExitCode::from(2);
                }
            },
            Err(m) => {
                eprintln!("Error: {m}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    let mut holder: Option<ManagedBackend> = None;
    let (mut client, _) = match connect_gateway_with_holder(&common, &mut holder) {
        Ok(ok) => ok,
        Err((code, msg)) => {
            eprintln!("Error: {msg}");
            return ExitCode::from(code);
        }
    };

    let mut params = json!({ "limit": limit });
    if let Some(p) = project_path {
        params["project_path"] = Value::String(p);
    }
    let res = client.request("session.list", params, Duration::from_secs(10));
    client.close();

    match res {
        Ok(val) => {
            if common.json {
                println!("{}", serde_json::to_string_pretty(&val).unwrap());
            } else if let Some(arr) = val.get("sessions").and_then(|v| v.as_array()) {
                for s in arr {
                    let sid = s
                        .get("id")
                        .or_else(|| s.get("session_id"))
                        .and_then(|v| v.as_str())
                        .unwrap_or("");
                    let title = s.get("title").and_then(|v| v.as_str()).unwrap_or("");
                    let count = s.get("message_count").and_then(|v| v.as_u64()).unwrap_or(0);
                    println!("{sid}  ({count} msgs)  {title}");
                }
            }
            ExitCode::from(0)
        }
        Err(e) => {
            eprintln!("Error: {e}");
            ExitCode::from(1)
        }
    }
}

fn cmd_daemon_entry(args: &[String]) -> ExitCode {
    if args.is_empty() || args[0] == "-h" || args[0] == "--help" {
        println!(
            "Usage: pebble daemon <start|stop|status> [--host HOST] [--port PORT] [--backend PATH]"
        );
        return ExitCode::from(0);
    }

    let action = args[0].as_str();
    let mut common = CommonOpts::default();
    let mut i = 1;
    while i < args.len() {
        match parse_common_flag(args, &mut i, &mut common) {
            Ok(true) => {}
            Ok(false) => {
                eprintln!("Unknown argument: {}", args[i]);
                return ExitCode::from(2);
            }
            Err(m) => {
                eprintln!("Error: {m}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    let Some(data_dir) = resolve_data_dir() else {
        eprintln!("Error: Could not resolve PEBBLE_HOME / USERPROFILE");
        return ExitCode::from(3);
    };

    match action {
        "start" => {
            if is_gateway_ready(&common.host, common.port, &data_dir, Duration::from_millis(300)) {
                println!(
                    "Gateway already listening on {}:{}",
                    common.host, common.port
                );
                return ExitCode::from(0);
            }
            let Some(target) = discover_backend(common.backend_path.as_deref()) else {
                eprintln!("Error: Backend executable/script not found. Pass --backend <path>.");
                return ExitCode::from(3);
            };
            match spawn_backend(&target, &data_dir, &common.host, common.port, true) {
                Ok(proc_handle) => {
                    println!(
                        "Started Pebble gateway daemon (pid={}) on ws://{}:{}",
                        proc_handle.pid(),
                        common.host,
                        common.port
                    );
                    ExitCode::from(0)
                }
                Err(e) => {
                    eprintln!("Error: {e}");
                    ExitCode::from(3)
                }
            }
        }
        "stop" => match stop_daemon(&data_dir) {
            Ok(Some(pid)) => {
                println!("Stopped Pebble daemon (pid={pid})");
                ExitCode::from(0)
            }
            Ok(None) => {
                println!("No tracked daemon PID found (if desktop GUI is open, close it to stop its gateway).");
                ExitCode::from(0)
            }
            Err(e) => {
                eprintln!("Error: {e}");
                ExitCode::from(1)
            }
        },
        "status" => {
            let listening =
                is_gateway_ready(&common.host, common.port, &data_dir, Duration::from_millis(300))
                    || is_port_open(&common.host, common.port, Duration::from_millis(250));
            let pid = read_daemon_pid(&data_dir);
            if common.json {
                let out = json!({
                    "listening": listening,
                    "host": common.host,
                    "port": common.port,
                    "daemon_pid": pid,
                });
                println!("{}", serde_json::to_string_pretty(&out).unwrap());
            } else {
                println!("Listening: {listening} ({}:{})", common.host, common.port);
                if let Some(p) = pid {
                    println!("Daemon PID: {p}");
                }
            }
            if listening {
                ExitCode::from(0)
            } else {
                ExitCode::from(3)
            }
        }
        other => {
            eprintln!("Unknown daemon action: {other} (expected start|stop|status)");
            ExitCode::from(2)
        }
    }
}

fn cmd_rpc_entry(args: &[String]) -> ExitCode {
    let mut common = CommonOpts::default();
    let mut pos: Vec<String> = Vec::new();
    let mut i = 0;
    while i < args.len() {
        match parse_common_flag(args, &mut i, &mut common) {
            Ok(true) => {}
            Ok(false) => {
                if args[i] == "-h" || args[i] == "--help" {
                    println!("Usage: pebble rpc <METHOD> [PARAMS_JSON]");
                    return ExitCode::from(0);
                }
                pos.push(args[i].clone());
            }
            Err(m) => {
                eprintln!("Error: {m}");
                return ExitCode::from(2);
            }
        }
        i += 1;
    }

    if pos.is_empty() {
        eprintln!("Usage: pebble rpc <METHOD> [PARAMS_JSON]");
        return ExitCode::from(2);
    }

    let method = &pos[0];
    let params: Value = if let Some(raw_json) = pos.get(1) {
        match serde_json::from_str(raw_json) {
            Ok(v) => v,
            Err(e) => {
                eprintln!("Error: invalid JSON params: {e}");
                return ExitCode::from(2);
            }
        }
    } else {
        json!({})
    };

    let mut holder: Option<ManagedBackend> = None;
    let (mut client, _) = match connect_gateway_with_holder(&common, &mut holder) {
        Ok(ok) => ok,
        Err((code, msg)) => {
            eprintln!("Error: {msg}");
            return ExitCode::from(code);
        }
    };

    let res = client.request(method, params, Duration::from_secs(30));
    client.close();
    match res {
        Ok(val) => {
            println!("{}", serde_json::to_string_pretty(&val).unwrap());
            ExitCode::from(0)
        }
        Err(e) => {
            eprintln!("Error: {e}");
            ExitCode::from(1)
        }
    }
}

fn cmd_path_install() -> ExitCode {
    #[cfg(windows)]
    {
        let Ok(exe) = env::current_exe() else {
            eprintln!("Error: could not locate pebble.exe path");
            return ExitCode::from(1);
        };
        let Some(dir) = exe.parent().map(Path::to_path_buf) else {
            eprintln!("Error: could not resolve directory");
            return ExitCode::from(1);
        };
        let dir_str = clean_windows_verbatim(dir).display().to_string();
        let ps = format!(
            "$d = '{0}'; \
             $cur = [Environment]::GetEnvironmentVariable('Path', 'User'); \
             $parts = @(); if ($cur) {{ $parts = $cur -split ';' | Where-Object {{ $_ -ne '' }} }}; \
             if ($parts -icontains $d) {{ Write-Output ('Already in user PATH: ' + $d); exit 0 }}; \
             $next = (@($parts) + $d) -join ';'; \
             [Environment]::SetEnvironmentVariable('Path', $next, 'User'); \
             Write-Output ('Added to user PATH: ' + $d)",
            dir_str.replace('\'', "''")
        );
        match Command::new("powershell")
            .args(["-NoProfile", "-Command", &ps])
            .status()
        {
            Ok(st) if st.success() => {
                println!("Open a new terminal to use 'pebble' directly.");
                ExitCode::from(0)
            }
            Ok(st) => {
                eprintln!("PowerShell exited with {st}");
                ExitCode::from(1)
            }
            Err(e) => {
                eprintln!("Failed to run PowerShell: {e}");
                ExitCode::from(1)
            }
        }
    }
    #[cfg(not(windows))]
    {
        eprintln!("path-install is only supported on Windows.");
        ExitCode::from(1)
    }
}

fn print_help() {
    println!(
        "pebble {VERSION} — Pebble Agent CLI & MCP Server

USAGE:
  pebble <COMMAND> [OPTIONS]

COMMANDS:
  run <PROMPT>        Execute a prompt (use '-' or --stdin to read prompt from stdin)
  mcp                 Run an MCP (Model Context Protocol) stdio server for external agents
  status              Show gateway status, configured state, active agent & model
  agents              List available agents
  models              List configured models
  sessions            List recent sessions
  daemon <ACTION>     Manage headless backend daemon (start | stop | status)
  rpc <METHOD> [JSON] Send a raw JSON-RPC 2.0 request to the gateway
  path-install        Add pebble.exe directory to Windows user PATH

COMMON OPTIONS:
  --host <HOST>       Gateway host (default: 127.0.0.1 or PEBBLE_HOST)
  --port <PORT>       Gateway port (default: 19876 or PEBBLE_PORT)
  --backend <PATH>    Path to pebble-backend executable or run_backend.py
  --no-start          Fail instead of auto-starting backend if not listening
  --keep-alive        Keep auto-started headless backend alive after command exits
  --json              Emit machine-readable JSON output
  -h, --help          Show help
  -V, --version       Show version

Run 'pebble run --help' or 'pebble mcp --help' for command-specific options."
    );
}

fn print_run_help() {
    println!(
        "pebble run — Execute a task via Pebble Agent

USAGE:
  pebble run [OPTIONS] <PROMPT>
  echo \"review changes\" | pebble run --stdin --json

OPTIONS:
  -s, --session <ID>          Continue an existing session instead of creating a new one
  -C, --cwd <DIR>             Project working directory (defaults to current directory)
      --no-cwd                Do not bind a project directory
      --agent <NAME>          Switch active agent before running
      --model <NAME>          Switch active model before running
      --json                  Output structured final JSON object on stdout
      --stream-json           Stream NDJSON events line-by-line to stdout
      --permission-mode <M>   ask | read-only | auto | deny | wait
                              (defaults: ask on TTY, read-only if headless non-TTY, wait if GUI open)
      --timeout <SECS>        Abort turn after <SECS> seconds (exit code 124)
      --show-thinking         Print reasoning tokens to stderr in text mode
      --no-tools              Suppress tool execution status lines on stderr
  -q, --quiet                 Suppress progress status lines on stderr
      --stdin, -              Read prompt text from stdin"
    );
}

fn print_mcp_help() {
    println!(
        "pebble mcp — Run an MCP stdio server exposing Pebble Agent tools

USAGE:
  pebble mcp [OPTIONS]

OPTIONS:
  --permission-mode <M>   Default permission mode when caller omits permission_mode
                          (read-only | auto | deny | wait, default: read-only)
  --timeout <SECS>        Default per-task timeout in seconds (0 = unlimited, default: 300)
  --host <HOST>           Gateway host (default: 127.0.0.1)
  --port <PORT>           Gateway port (default: 19876)
  --backend <PATH>        Path to pebble-backend executable or run_backend.py
  --no-start              Do not auto-start backend if gateway is offline
  --keep-alive            Keep auto-started backend alive even after MCP server exits"
    );
}
