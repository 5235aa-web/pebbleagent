use portable_pty::{native_pty_system, Child, CommandBuilder, MasterPty, PtySize};
use serde::Serialize;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, State};

use crate::{adopt_pid_into_job, kill_tree};

struct PtySession {
    master: Box<dyn MasterPty + Send>,
    writer: Box<dyn Write + Send>,
    child: Box<dyn Child + Send + Sync>,
    pid: Option<u32>,
}

pub struct PtyManager {
    sessions: Arc<Mutex<HashMap<String, PtySession>>>,
    next_id: AtomicU64,
}

impl Default for PtyManager {
    fn default() -> Self {
        Self {
            sessions: Arc::new(Mutex::new(HashMap::new())),
            next_id: AtomicU64::new(1),
        }
    }
}

impl PtyManager {
    pub fn kill_all(&self) {
        let drained: Vec<PtySession> = match self.sessions.lock() {
            Ok(mut map) => map.drain().map(|(_, s)| s).collect(),
            Err(_) => Vec::new(),
        };
        for mut session in drained {
            if let Some(pid) = session.pid {
                kill_tree(pid);
            }
            let _ = session.child.kill();
        }
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PtySpawnResult {
    pub id: String,
    pub cwd: String,
    pub shell: String,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct PtyOutputEvent {
    id: String,
    data: String,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct PtyExitEvent {
    id: String,
    code: Option<u32>,
}

fn resolve_cwd(requested: Option<String>) -> String {
    if let Some(raw) = requested {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            let p = Path::new(trimmed);
            if p.is_dir() {
                return p.to_string_lossy().to_string();
            }
        }
    }
    if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
        if Path::new(&home).is_dir() {
            return home;
        }
    }
    std::env::current_dir()
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_else(|_| ".".to_string())
}

fn build_shell_command(shell_hint: Option<&str>, cwd: &str) -> (CommandBuilder, String) {
    #[cfg(windows)]
    {
        let (program, args, label): (&str, &[&str], &str) = match shell_hint {
            Some("cmd") => ("cmd.exe", &[], "cmd"),
            _ => ("powershell.exe", &["-NoLogo"], "powershell"),
        };
        let mut cmd = CommandBuilder::new(program);
        for arg in args {
            cmd.arg(arg);
        }
        cmd.cwd(cwd);
        cmd.env("TERM", "xterm-256color");
        cmd.env("COLORTERM", "truecolor");
        (cmd, label.to_string())
    }

    #[cfg(not(windows))]
    {
        let _ = shell_hint;
        let program = std::env::var("SHELL").unwrap_or_else(|_| "/bin/sh".to_string());
        let label = Path::new(&program)
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("sh")
            .to_string();
        let mut cmd = CommandBuilder::new(&program);
        cmd.cwd(cwd);
        cmd.env("TERM", "xterm-256color");
        cmd.env("COLORTERM", "truecolor");
        (cmd, label)
    }
}

/// Decodes as much valid UTF-8 from `pending` as possible while keeping any
/// incomplete multi-byte UTF-8 sequence at the tail for the next read chunk.
fn drain_utf8(pending: &mut Vec<u8>) -> String {
    let mut out = String::new();
    loop {
        match std::str::from_utf8(pending) {
            Ok(s) => {
                out.push_str(s);
                pending.clear();
                break;
            }
            Err(e) => {
                let valid = e.valid_up_to();
                if valid > 0 {
                    out.push_str(&String::from_utf8_lossy(&pending[..valid]));
                    pending.drain(..valid);
                }
                match e.error_len() {
                    Some(err_len) => {
                        out.push('\u{FFFD}');
                        let drop_n = err_len.min(pending.len());
                        pending.drain(..drop_n);
                        if pending.is_empty() {
                            break;
                        }
                    }
                    None => {
                        // Incomplete multi-byte suffix; keep until the next chunk arrives.
                        break;
                    }
                }
            }
        }
    }
    out
}

#[tauri::command]
pub fn pty_spawn(
    app: AppHandle,
    state: State<'_, PtyManager>,
    cwd: Option<String>,
    cols: Option<u16>,
    rows: Option<u16>,
    shell: Option<String>,
) -> Result<PtySpawnResult, String> {
    let resolved_cwd = resolve_cwd(cwd);
    let size = PtySize {
        rows: rows.unwrap_or(24).max(2),
        cols: cols.unwrap_or(80).max(10),
        pixel_width: 0,
        pixel_height: 0,
    };

    let pty_system = native_pty_system();
    let pair = pty_system
        .openpty(size)
        .map_err(|e| format!("failed to open pty: {e}"))?;

    let (cmd, shell_label) = build_shell_command(shell.as_deref(), &resolved_cwd);
    let child = pair
        .slave
        .spawn_command(cmd)
        .map_err(|e| format!("failed to spawn shell: {e}"))?;
    drop(pair.slave);

    let pid = child.process_id();
    if let Some(p) = pid {
        unsafe { adopt_pid_into_job(p); }
    }

    let mut reader = pair
        .master
        .try_clone_reader()
        .map_err(|e| format!("failed to clone pty reader: {e}"))?;
    let writer = pair
        .master
        .take_writer()
        .map_err(|e| format!("failed to take pty writer: {e}"))?;

    let seq = state.next_id.fetch_add(1, Ordering::Relaxed);
    let id = format!("term-{seq}");

    {
        let mut map = state
            .sessions
            .lock()
            .map_err(|_| "pty manager lock poisoned".to_string())?;
        map.insert(
            id.clone(),
            PtySession {
                master: pair.master,
                writer,
                child,
                pid,
            },
        );
    }

    let sessions_ref = Arc::clone(&state.sessions);
    let thread_id = id.clone();
    std::thread::spawn(move || {
        let mut buf = [0u8; 8192];
        let mut pending: Vec<u8> = Vec::new();
        loop {
            match reader.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    pending.extend_from_slice(&buf[..n]);
                    let text = drain_utf8(&mut pending);
                    if !text.is_empty() {
                        let _ = app.emit(
                            "pty-output",
                            PtyOutputEvent {
                                id: thread_id.clone(),
                                data: text,
                            },
                        );
                    }
                }
                Err(_) => break,
            }
        }
        if !pending.is_empty() {
            let tail = String::from_utf8_lossy(&pending).to_string();
            if !tail.is_empty() {
                let _ = app.emit(
                    "pty-output",
                    PtyOutputEvent {
                        id: thread_id.clone(),
                        data: tail,
                    },
                );
            }
        }

        let removed = sessions_ref.lock().ok().and_then(|mut m| m.remove(&thread_id));
        let exit_code = removed.and_then(|mut s| s.child.wait().ok().map(|st| st.exit_code()));
        let _ = app.emit(
            "pty-exit",
            PtyExitEvent {
                id: thread_id,
                code: exit_code,
            },
        );
    });

    Ok(PtySpawnResult {
        id,
        cwd: resolved_cwd,
        shell: shell_label,
    })
}

#[tauri::command]
pub fn pty_write(state: State<'_, PtyManager>, id: String, data: String) -> Result<(), String> {
    let mut map = state
        .sessions
        .lock()
        .map_err(|_| "pty manager lock poisoned".to_string())?;
    let session = map
        .get_mut(&id)
        .ok_or_else(|| format!("terminal session '{id}' not found"))?;
    session
        .writer
        .write_all(data.as_bytes())
        .and_then(|_| session.writer.flush())
        .map_err(|e| format!("pty write failed: {e}"))
}

#[tauri::command]
pub fn pty_resize(
    state: State<'_, PtyManager>,
    id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    let map = state
        .sessions
        .lock()
        .map_err(|_| "pty manager lock poisoned".to_string())?;
    let session = map
        .get(&id)
        .ok_or_else(|| format!("terminal session '{id}' not found"))?;
    session
        .master
        .resize(PtySize {
            rows: rows.max(2),
            cols: cols.max(10),
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| format!("pty resize failed: {e}"))
}

#[tauri::command]
pub fn pty_close(state: State<'_, PtyManager>, id: String) -> Result<(), String> {
    let removed = {
        let mut map = state
            .sessions
            .lock()
            .map_err(|_| "pty manager lock poisoned".to_string())?;
        map.remove(&id)
    };
    if let Some(mut session) = removed {
        if let Some(pid) = session.pid {
            kill_tree(pid);
        }
        let _ = session.child.kill();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::drain_utf8;

    #[test]
    fn drain_utf8_preserves_split_multibyte_chars() {
        let full = "你好world🎉".as_bytes();
        let mut pending = full[..4].to_vec(); // "你" (3 bytes) + 1st byte of "好"
        let first = drain_utf8(&mut pending);
        assert_eq!(first, "你");
        assert_eq!(pending, &full[3..4]);

        pending.extend_from_slice(&full[4..]);
        let second = drain_utf8(&mut pending);
        assert_eq!(second, "好world🎉");
        assert!(pending.is_empty());
    }

    #[test]
    fn drain_utf8_replaces_invalid_bytes_and_continues() {
        let mut pending = vec![0xFF, b'a', b'b'];
        assert_eq!(drain_utf8(&mut pending), "\u{FFFD}ab");
        assert!(pending.is_empty());
    }
}
