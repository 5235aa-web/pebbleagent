use crate::ws::WsClient;
use std::collections::BTreeMap;
use std::ffi::{c_void, OsString};
use std::fs;
use std::io;
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::ffi::OsStrExt;
#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
#[cfg(windows)]
const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
#[cfg(windows)]
const CREATE_UNICODE_ENVIRONMENT: u32 = 0x0000_0400;
#[cfg(windows)]
const STILL_ACTIVE: u32 = 259;
#[cfg(windows)]
const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;
#[cfg(windows)]
const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS: u32 = 9;

#[cfg(windows)]
#[repr(C)]
struct StartupInfoW {
    cb: u32,
    lp_reserved: *mut u16,
    lp_desktop: *mut u16,
    lp_title: *mut u16,
    dw_x: u32,
    dw_y: u32,
    dw_x_size: u32,
    dw_y_size: u32,
    dw_x_count_chars: u32,
    dw_y_count_chars: u32,
    dw_fill_attribute: u32,
    dw_flags: u32,
    w_show_window: u16,
    cb_reserved2: u16,
    lp_reserved2: *mut u8,
    h_std_input: isize,
    h_std_output: isize,
    h_std_error: isize,
}

#[cfg(windows)]
impl Default for StartupInfoW {
    fn default() -> Self {
        Self {
            cb: std::mem::size_of::<StartupInfoW>() as u32,
            lp_reserved: std::ptr::null_mut(),
            lp_desktop: std::ptr::null_mut(),
            lp_title: std::ptr::null_mut(),
            dw_x: 0,
            dw_y: 0,
            dw_x_size: 0,
            dw_y_size: 0,
            dw_x_count_chars: 0,
            dw_y_count_chars: 0,
            dw_fill_attribute: 0,
            dw_flags: 0,
            w_show_window: 0,
            cb_reserved2: 0,
            lp_reserved2: std::ptr::null_mut(),
            h_std_input: 0,
            h_std_output: 0,
            h_std_error: 0,
        }
    }
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct ProcessInformation {
    h_process: isize,
    h_thread: isize,
    dw_process_id: u32,
    dw_thread_id: u32,
}

#[cfg(windows)]
extern "system" {
    fn CreateProcessW(
        lp_application_name: *const u16,
        lp_command_line: *mut u16,
        lp_process_attributes: *mut c_void,
        lp_thread_attributes: *mut c_void,
        b_inherit_handles: i32,
        dw_creation_flags: u32,
        lp_environment: *const u16,
        lp_current_directory: *const u16,
        lp_startup_info: *const StartupInfoW,
        lp_process_information: *mut ProcessInformation,
    ) -> i32;
    fn GetExitCodeProcess(h_process: isize, lp_exit_code: *mut u32) -> i32;
    fn CreateJobObjectW(attrs: *mut c_void, name: *const u16) -> isize;
    fn SetInformationJobObject(job: isize, class: u32, info: *const c_void, len: u32) -> i32;
    fn AssignProcessToJobObject(job: isize, process: isize) -> i32;
    fn CloseHandle(handle: isize) -> i32;
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct JobObjectBasicLimitInformation {
    per_process_user_time_limit: i64,
    per_job_user_time_limit: i64,
    limit_flags: u32,
    minimum_working_set_size: usize,
    maximum_working_set_size: usize,
    active_process_limit: u32,
    affinity: usize,
    priority_class: u32,
    scheduling_class: u32,
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct IoCounters {
    read_operation_count: u64,
    write_operation_count: u64,
    other_operation_count: u64,
    read_transfer_count: u64,
    write_transfer_count: u64,
    other_transfer_count: u64,
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct JobObjectExtendedLimitInformation {
    basic_limit_information: JobObjectBasicLimitInformation,
    io_info: IoCounters,
    process_memory_limit: usize,
    job_memory_limit: usize,
    peak_process_memory_used: usize,
    peak_job_memory_used: usize,
}

#[derive(Debug, Clone)]
pub enum BackendTarget {
    Executable(PathBuf),
    PythonScript { python: String, script: PathBuf },
}

impl BackendTarget {
    pub fn display_path(&self) -> String {
        match self {
            BackendTarget::Executable(p) => p.display().to_string(),
            BackendTarget::PythonScript { python, script } => {
                format!("{python} {}", script.display())
            }
        }
    }
}

pub struct ManagedBackend {
    pid: u32,
    keep_alive: bool,
    #[cfg(windows)]
    process_handle: isize,
    #[cfg(windows)]
    job_handle: isize,
    #[cfg(not(windows))]
    child: Option<std::process::Child>,
}

impl ManagedBackend {
    pub fn pid(&self) -> u32 {
        self.pid
    }
}

impl Drop for ManagedBackend {
    fn drop(&mut self) {
        #[cfg(windows)]
        {
            if !self.keep_alive {
                kill_process_tree(self.pid);
            }
            if self.process_handle != 0 {
                unsafe {
                    CloseHandle(self.process_handle);
                }
                self.process_handle = 0;
            }
            if self.job_handle != 0 {
                unsafe {
                    CloseHandle(self.job_handle);
                }
                self.job_handle = 0;
            }
        }
        #[cfg(not(windows))]
        {
            if !self.keep_alive {
                if let Some(child) = self.child.as_mut() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
            let _ = self.child.take();
        }
    }
}

pub fn resolve_data_dir() -> Option<PathBuf> {
    if let Ok(custom) = std::env::var("PEBBLE_HOME") {
        let trimmed = custom.trim();
        if !trimmed.is_empty() {
            return Some(PathBuf::from(trimmed));
        }
    }
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .ok()?;
    let trimmed = home.trim();
    if trimmed.is_empty() {
        return None;
    }
    Some(PathBuf::from(trimmed).join(".pebble"))
}

pub fn read_gateway_token(data_dir: &Path) -> io::Result<String> {
    let token_path = data_dir.join("gateway.token");
    let raw = fs::read_to_string(&token_path)?;
    let trimmed = raw.trim().to_string();
    if trimmed.is_empty() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("Empty gateway token at {}", token_path.display()),
        ));
    }
    Ok(trimmed)
}

pub fn is_port_open(host: &str, port: u16, timeout: Duration) -> bool {
    let Ok(mut addrs) = (host, port).to_socket_addrs() else {
        return false;
    };
    let Some(addr): Option<SocketAddr> = addrs.next() else {
        return false;
    };
    TcpStream::connect_timeout(&addr, timeout).is_ok()
}

pub fn is_gateway_ready(host: &str, port: u16, data_dir: &Path, timeout: Duration) -> bool {
    let Ok(token) = read_gateway_token(data_dir) else {
        return false;
    };
    match WsClient::connect(host, port, &token, timeout) {
        Ok(mut ws) => {
            let _ = ws.send_close();
            true
        }
        Err(_) => false,
    }
}

pub fn discover_backend(explicit: Option<&str>) -> Option<BackendTarget> {
    if let Some(raw) = explicit.filter(|s| !s.trim().is_empty()) {
        return target_from_path(Path::new(raw.trim()));
    }
    if let Ok(env_path) = std::env::var("PEBBLE_BACKEND") {
        let trimmed = env_path.trim();
        if !trimmed.is_empty() {
            if let Some(t) = target_from_path(Path::new(trimmed)) {
                return Some(t);
            }
        }
    }

    let prefer_dev_python = std::env::var("PEBBLE_DEV_BACKEND")
        .map(|v| matches!(v.trim(), "1" | "true" | "yes"))
        .unwrap_or(false);

    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf));
    let cwd = std::env::current_dir().ok();

    if !prefer_dev_python {
        if let Some(dir) = &exe_dir {
            for name in [
                "pebble-backend-x86_64-pc-windows-msvc.exe",
                "pebble-backend.exe",
                "pebble-backend",
            ] {
                let candidate = dir.join(name);
                if candidate.is_file() {
                    return Some(BackendTarget::Executable(candidate));
                }
            }
        }

        for base in [exe_dir.as_deref(), cwd.as_deref()].into_iter().flatten() {
            if let Some(found) = find_in_ancestors(
                base,
                &[
                    "frontend/src-tauri/binaries/pebble-backend-x86_64-pc-windows-msvc.exe",
                    "src-tauri/binaries/pebble-backend-x86_64-pc-windows-msvc.exe",
                    "binaries/pebble-backend-x86_64-pc-windows-msvc.exe",
                ],
                5,
            ) {
                return Some(BackendTarget::Executable(found));
            }
        }
    }

    for base in [cwd.as_deref(), exe_dir.as_deref()].into_iter().flatten() {
        if let Some(script) = find_in_ancestors(base, &["run_backend.py"], 5) {
            let python = find_python(&script);
            return Some(BackendTarget::PythonScript { python, script });
        }
    }

    None
}

fn target_from_path(path: &Path) -> Option<BackendTarget> {
    if !path.is_file() {
        return None;
    }
    if path.extension().and_then(|s| s.to_str()) == Some("py") {
        Some(BackendTarget::PythonScript {
            python: find_python(path),
            script: path.to_path_buf(),
        })
    } else {
        Some(BackendTarget::Executable(path.to_path_buf()))
    }
}

fn find_in_ancestors(start: &Path, rel_paths: &[&str], max_depth: usize) -> Option<PathBuf> {
    let mut cur = Some(start);
    for _ in 0..=max_depth {
        let dir = cur?;
        for rel in rel_paths {
            let candidate = dir.join(rel);
            if candidate.is_file() {
                return Some(candidate);
            }
        }
        cur = dir.parent();
    }
    None
}

fn find_python(script: &Path) -> String {
    if let Ok(explicit) = std::env::var("PEBBLE_PYTHON") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    if let Some(root) = script.parent() {
        for rel in [
            ".venv/Scripts/python.exe",
            "venv/Scripts/python.exe",
            ".venv/bin/python",
            "venv/bin/python",
        ] {
            let candidate = root.join(rel);
            if candidate.is_file() {
                return candidate.display().to_string();
            }
        }
    }
    "python".to_string()
}

pub fn spawn_backend(
    target: &BackendTarget,
    data_dir: &Path,
    host: &str,
    port: u16,
    keep_alive: bool,
) -> io::Result<ManagedBackend> {
    fs::create_dir_all(data_dir)?;

    #[cfg(windows)]
    let mut managed = spawn_windows_isolated(target, data_dir, host, port, keep_alive)?;

    #[cfg(not(windows))]
    let mut managed = spawn_unix(target, data_dir, host, port, keep_alive)?;

    if keep_alive {
        let _ = write_daemon_pid(data_dir, managed.pid);
    }

    let deadline = Instant::now() + Duration::from_secs(25);
    loop {
        if let Some(code) = check_child_exited(&mut managed) {
            return Err(io::Error::new(
                io::ErrorKind::BrokenPipe,
                format!("Backend exited early with code {code}"),
            ));
        }

        if is_gateway_ready(host, port, data_dir, Duration::from_millis(400)) {
            return Ok(managed);
        }

        if Instant::now() >= deadline {
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                format!("Timed out waiting for Pebble backend on {host}:{port}"),
            ));
        }
        thread::sleep(Duration::from_millis(120));
    }
}

#[cfg(windows)]
fn spawn_windows_isolated(
    target: &BackendTarget,
    data_dir: &Path,
    host: &str,
    port: u16,
    keep_alive: bool,
) -> io::Result<ManagedBackend> {
    let (argv, work_dir) = match target {
        BackendTarget::Executable(exe) => (
            vec![exe.display().to_string()],
            exe.parent().map(Path::to_path_buf),
        ),
        BackendTarget::PythonScript { python, script } => (
            vec![python.clone(), script.display().to_string()],
            script.parent().map(Path::to_path_buf),
        ),
    };

    let cmdline = build_windows_cmdline(&argv);
    let mut cmdline_w = to_wide_z(&cmdline);
    let env_w = build_windows_env_block(data_dir, host, port);
    let cwd_w = work_dir.as_deref().map(|p| to_wide_z(&p.to_string_lossy()));

    let si = StartupInfoW::default();
    let mut pi = ProcessInformation::default();

    // bInheritHandles = 0 ensures detached daemons never inherit parent pipe FDs
    // (critical when another agent invokes `pebble` with captured stdout/stderr).
    let ok = unsafe {
        CreateProcessW(
            std::ptr::null(),
            cmdline_w.as_mut_ptr(),
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            0,
            CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_UNICODE_ENVIRONMENT,
            env_w.as_ptr(),
            cwd_w
                .as_ref()
                .map(|v| v.as_ptr())
                .unwrap_or(std::ptr::null()),
            &si,
            &mut pi,
        )
    };
    if ok == 0 {
        let err = io::Error::last_os_error();
        return Err(io::Error::new(
            err.kind(),
            format!("Failed to start backend ({}): {err}", target.display_path()),
        ));
    }

    if pi.h_thread != 0 {
        unsafe {
            CloseHandle(pi.h_thread);
        }
    }

    let job_handle = if !keep_alive {
        unsafe { create_kill_on_close_job(pi.h_process) }
    } else {
        0
    };

    Ok(ManagedBackend {
        pid: pi.dw_process_id,
        keep_alive,
        process_handle: pi.h_process,
        job_handle,
    })
}

#[cfg(not(windows))]
fn spawn_unix(
    target: &BackendTarget,
    data_dir: &Path,
    host: &str,
    port: u16,
    keep_alive: bool,
) -> io::Result<ManagedBackend> {
    use std::process::Stdio;
    let mut cmd = match target {
        BackendTarget::Executable(exe) => {
            let mut c = Command::new(exe);
            if let Some(dir) = exe.parent() {
                c.current_dir(dir);
            }
            c
        }
        BackendTarget::PythonScript { python, script } => {
            let mut c = Command::new(python);
            c.arg(script);
            if let Some(dir) = script.parent() {
                c.current_dir(dir);
            }
            c
        }
    };
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .env("PYTHONUNBUFFERED", "1")
        .env("PEBBLE_HOME", data_dir)
        .env("PEBBLE_WS_HOST", host)
        .env("PEBBLE_WS_PORT", port.to_string());
    let child = cmd.spawn()?;
    let pid = child.id();
    Ok(ManagedBackend {
        pid,
        keep_alive,
        child: Some(child),
    })
}

fn check_child_exited(managed: &mut ManagedBackend) -> Option<u32> {
    #[cfg(windows)]
    {
        if managed.process_handle == 0 {
            return None;
        }
        let mut code: u32 = STILL_ACTIVE;
        let ok = unsafe { GetExitCodeProcess(managed.process_handle, &mut code) };
        if ok != 0 && code != STILL_ACTIVE {
            return Some(code);
        }
        None
    }
    #[cfg(not(windows))]
    {
        if let Some(ch) = managed.child.as_mut() {
            if let Ok(Some(st)) = ch.try_wait() {
                return Some(st.code().unwrap_or(1) as u32);
            }
        }
        None
    }
}

#[cfg(windows)]
fn to_wide_z(s: &str) -> Vec<u16> {
    let mut v: Vec<u16> = std::ffi::OsStr::new(s).encode_wide().collect();
    v.push(0);
    v
}

#[cfg(windows)]
fn quote_windows_arg(arg: &str) -> String {
    if !arg.is_empty() && !arg.bytes().any(|b| matches!(b, b' ' | b'\t' | b'\n' | b'\x0b' | b'"')) {
        return arg.to_string();
    }
    let mut out = String::from("\"");
    let mut backslashes = 0usize;
    for ch in arg.chars() {
        if ch == '\\' {
            backslashes += 1;
        } else if ch == '"' {
            out.push_str(&"\\".repeat(backslashes * 2 + 1));
            out.push('"');
            backslashes = 0;
        } else {
            out.push_str(&"\\".repeat(backslashes));
            backslashes = 0;
            out.push(ch);
        }
    }
    out.push_str(&"\\".repeat(backslashes * 2));
    out.push('"');
    out
}

#[cfg(windows)]
fn build_windows_cmdline(argv: &[String]) -> String {
    argv.iter()
        .map(|a| quote_windows_arg(a))
        .collect::<Vec<_>>()
        .join(" ")
}

#[cfg(windows)]
fn build_windows_env_block(data_dir: &Path, host: &str, port: u16) -> Vec<u16> {
    let mut map: BTreeMap<String, OsString> = BTreeMap::new();
    for (k, v) in std::env::vars_os() {
        map.insert(k.to_string_lossy().to_string(), v);
    }
    map.insert("PYTHONUNBUFFERED".into(), OsString::from("1"));
    map.insert("PEBBLE_HOME".into(), data_dir.as_os_str().to_os_string());
    map.insert("PEBBLE_WS_HOST".into(), OsString::from(host));
    map.insert("PEBBLE_WS_PORT".into(), OsString::from(port.to_string()));

    let mut block: Vec<u16> = Vec::new();
    for (k, v) in map {
        block.extend(OsString::from(k).encode_wide());
        block.push(b'=' as u16);
        block.extend(v.encode_wide());
        block.push(0);
    }
    block.push(0);
    block
}

pub fn write_daemon_pid(data_dir: &Path, pid: u32) -> io::Result<()> {
    fs::create_dir_all(data_dir)?;
    fs::write(data_dir.join("daemon.pid"), format!("{pid}\n"))
}

pub fn read_daemon_pid(data_dir: &Path) -> Option<u32> {
    let raw = fs::read_to_string(data_dir.join("daemon.pid")).ok()?;
    raw.trim().parse::<u32>().ok()
}

pub fn clear_daemon_pid(data_dir: &Path) {
    let _ = fs::remove_file(data_dir.join("daemon.pid"));
}

pub fn stop_daemon(data_dir: &Path) -> io::Result<Option<u32>> {
    let Some(pid) = read_daemon_pid(data_dir) else {
        return Ok(None);
    };
    #[cfg(windows)]
    kill_process_tree(pid);
    #[cfg(not(windows))]
    {
        let _ = Command::new("kill")
            .args(["-TERM", &pid.to_string()])
            .status();
    }
    clear_daemon_pid(data_dir);
    Ok(Some(pid))
}

#[cfg(windows)]
pub fn kill_process_tree(pid: u32) {
    use std::process::Stdio;
    let _ = Command::new("taskkill")
        .args(["/F", "/T", "/PID", &pid.to_string()])
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

#[cfg(windows)]
unsafe fn create_kill_on_close_job(process_handle: isize) -> isize {
    if process_handle == 0 {
        return 0;
    }
    let job = CreateJobObjectW(std::ptr::null_mut(), std::ptr::null());
    if job == 0 {
        return 0;
    }
    let mut info = JobObjectExtendedLimitInformation::default();
    info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    let size = std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32;
    let ok = SetInformationJobObject(
        job,
        JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
        &info as *const _ as *const c_void,
        size,
    );
    if ok == 0 {
        CloseHandle(job);
        return 0;
    }
    if AssignProcessToJobObject(job, process_handle) == 0 {
        CloseHandle(job);
        return 0;
    }
    job
}
