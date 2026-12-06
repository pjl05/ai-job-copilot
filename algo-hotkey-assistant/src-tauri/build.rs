use std::path::Path;

fn main() {
    // 1. Sync the root HTML sources before Tauri resolves frontendDist.
    sync_frontend_html();

    // 2. Run the regular Tauri build script.
    tauri_build::build();

    // Re-run this build script whenever either frontend source changes.
    println!("cargo:rerun-if-changed=../setup.html");
    println!("cargo:rerun-if-changed=../choice.html");
    println!("cargo:rerun-if-env-changed=LICENSE_SERVER_URL");
}

fn sync_frontend_html() {
    let manifest_dir = std::env::var("CARGO_MANIFEST_DIR").unwrap_or_default();
    let project_root = Path::new(&manifest_dir).join("..");
    for filename in ["setup.html", "choice.html"] {
        let source = project_root.join(filename);
        let destination = project_root.join("dist").join(filename);

        if !source.exists() {
            eprintln!("[sync-frontend] source not found: {}", source.display());
            continue;
        }

        if let Some(parent) = destination.parent() {
            if let Err(error) = std::fs::create_dir_all(parent) {
                eprintln!("[sync-frontend] failed to create dist directory: {error}");
                return;
            }
        }

        if let Err(error) = std::fs::copy(&source, &destination) {
            eprintln!("[sync-frontend] failed to copy {filename}: {error}");
            return;
        }
    }
}
