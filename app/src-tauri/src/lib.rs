//! Orion Mixer desktop shell.
//!
//! Starts the Python backend (Antelope-Ctl device server) as a child process,
//! keeps its stdin open as a lifeline (the backend exits on EOF, so it never
//! outlives the app even if we crash), and exposes a few OS-level commands
//! the UI needs -- e.g. releasing the Orion from Antelope's Windows service.

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use serde::Serialize;
use tauri::{Manager, RunEvent};

pub const BACKEND_PORT: u16 = 8714;

#[derive(Default)]
struct Backend {
    child: Mutex<Option<Child>>,
    mode: Mutex<String>,
}

#[derive(Serialize)]
struct BackendInfo {
    url: String,
    mode: String,
    running: bool,
}

/// How to launch the backend.
/// * release: the frozen sidecar bundled next to our executable
/// * debug:   `python -m orion_backend` from the repo's backend/ folder
/// ORION_BACKEND_MOCK=1 selects the simulated device in either case.
fn backend_command(mock: bool) -> Command {
    let mut args: Vec<String> = vec!["--port".into(), BACKEND_PORT.to_string(), "--lifeline".into()];
    if mock {
        args.push("--mock".into());
    }

    let sidecar = std::env::current_exe().ok().and_then(|exe| {
        let name = if cfg!(windows) { "orion-backend.exe" } else { "orion-backend" };
        let p = exe.parent()?.join(name);
        p.exists().then_some(p)
    });

    let mut cmd = match sidecar {
        Some(path) if !cfg!(debug_assertions) || std::env::var_os("ORION_USE_SIDECAR").is_some() => {
            let mut c = Command::new(path);
            c.args(&args);
            c
        }
        _ => {
            let backend_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../backend");
            let venv_py = if cfg!(windows) {
                backend_dir.join(".venv/Scripts/python.exe")
            } else {
                backend_dir.join(".venv/bin/python")
            };
            let python = if venv_py.exists() { venv_py } else { PathBuf::from("python") };
            let mut c = Command::new(python);
            c.current_dir(&backend_dir).arg("-m").arg("orion_backend").args(&args);
            c
        }
    };

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    cmd
}

fn start_backend(state: &Backend) -> Result<(), String> {
    let mut guard = state.child.lock().unwrap();
    if let Some(child) = guard.as_mut() {
        if matches!(child.try_wait(), Ok(None)) {
            return Ok(()); // already running
        }
    }
    let mock = std::env::var("ORION_BACKEND_MOCK").as_deref() == Ok("1");
    let mut child = backend_command(mock)
        .spawn()
        .map_err(|e| format!("could not start backend: {e}"))?;

    // Forward backend logs to our stdout/stderr (visible in `tauri dev`).
    for stream in [child.stdout.take().map(|s| Box::new(s) as Box<dyn std::io::Read + Send>),
                   child.stderr.take().map(|s| Box::new(s) as Box<dyn std::io::Read + Send>)]
        .into_iter()
        .flatten()
    {
        std::thread::spawn(move || {
            for line in BufReader::new(stream).lines().map_while(Result::ok) {
                eprintln!("[backend] {line}");
            }
        });
    }

    *state.mode.lock().unwrap() = if mock { "mock".into() } else { "device".into() };
    *guard = Some(child);
    Ok(())
}

fn stop_backend(state: &Backend) {
    if let Some(mut child) = state.child.lock().unwrap().take() {
        drop(child.stdin.take()); // lifeline EOF: backend releases the HID handle and exits
        for _ in 0..30 {
            if matches!(child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        let _ = child.kill();
    }
}

#[tauri::command]
fn backend_info(state: tauri::State<Backend>) -> BackendInfo {
    let running = state
        .child
        .lock()
        .unwrap()
        .as_mut()
        .map(|c| matches!(c.try_wait(), Ok(None)))
        .unwrap_or(false);
    BackendInfo {
        url: format!("http://127.0.0.1:{BACKEND_PORT}"),
        mode: state.mode.lock().unwrap().clone(),
        running,
    }
}

#[tauri::command]
fn restart_backend(state: tauri::State<Backend>) -> Result<(), String> {
    stop_backend(&state);
    start_backend(&state)
}

/// Stop (or restart) Antelope's Windows service, which holds the Orion's control
/// interface exclusively. Runs an elevated PowerShell, so Windows shows its own
/// UAC prompt; nothing happens unless the user approves it there.
#[tauri::command]
async fn antelope_service(action: String) -> Result<(), String> {
    #[cfg(windows)]
    {
        let script = match action.as_str() {
            "stop" => "Stop-Service Antelope-Manager-Service -Force; \
                       Get-Process 'Antelope Launcher','AntelopeAudioServer' -ErrorAction SilentlyContinue | Stop-Process -Force",
            "start" => "Start-Service Antelope-Manager-Service",
            _ => return Err("action must be 'stop' or 'start'".into()),
        };
        // -EncodedCommand (UTF-16LE base64) avoids Start-Process re-splitting the script on spaces.
        let encoded = base64(&script.encode_utf16().flat_map(|u| u.to_le_bytes()).collect::<Vec<u8>>());
        use std::os::windows::process::CommandExt;
        let status = Command::new("powershell")
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW for the outer shell
            .args([
                "-NoProfile",
                "-Command",
                &format!(
                    "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden \
                     -ArgumentList '-NoProfile','-EncodedCommand','{encoded}'"
                ),
            ])
            .status()
            .map_err(|e| e.to_string())?;
        if status.success() {
            Ok(())
        } else {
            Err("The service change was cancelled or failed.".into())
        }
    }
    #[cfg(not(windows))]
    {
        let _ = action;
        Err("Antelope's service control is only needed on Windows.".into())
    }
}

#[cfg_attr(not(windows), allow(dead_code))]
fn base64(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (u32::from(b[0]) << 16) | (u32::from(b[1]) << 8) | u32::from(b[2]);
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(T[((n >> (18 - 6 * i)) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    #[test]
    fn base64_matches_rfc4648() {
        assert_eq!(super::base64(b""), "");
        assert_eq!(super::base64(b"f"), "Zg==");
        assert_eq!(super::base64(b"fo"), "Zm8=");
        assert_eq!(super::base64(b"foobar"), "Zm9vYmFy");
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(Backend::default())
        .setup(|app| {
            if let Err(e) = start_backend(&app.state::<Backend>()) {
                eprintln!("{e}");
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![backend_info, restart_backend, antelope_service])
        .build(tauri::generate_context!())
        .expect("error while building Orion Mixer");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            stop_backend(&handle.state::<Backend>());
        }
    });
}
