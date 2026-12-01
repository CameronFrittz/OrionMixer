fn main() {
    // tauri-build requires every `bundle.externalBin` to exist. Dev builds run the
    // backend straight from backend/.venv, so give them a placeholder when the
    // frozen sidecar hasn't been built. Release builds still require the real one
    // (python backend/build_sidecar.py).
    if std::env::var("PROFILE").as_deref() == Ok("debug") {
        let target = std::env::var("TARGET").unwrap();
        let ext = if target.contains("windows") { ".exe" } else { "" };
        let path = std::path::Path::new("binaries").join(format!("orion-backend-{target}{ext}"));
        if !path.exists() {
            std::fs::create_dir_all("binaries").unwrap();
            std::fs::write(&path, b"").unwrap();
        }
    }
    tauri_build::build()
}
