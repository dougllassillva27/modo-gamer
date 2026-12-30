fn main() {
    tauri_build::build();
    // Sem console so no release (no debug o subsystem WINDOWS exigiria
    // WinMain e quebraria o `cargo test`).
    #[cfg(windows)]
    {
        let profile = std::env::var("PROFILE").unwrap_or_default();
        if profile == "release" {
            println!("cargo:rustc-link-arg=/SUBSYSTEM:WINDOWS");
            println!("cargo:rustc-link-arg=/ENTRY:mainCRTStartup");
        }
    }
    println!("cargo:rerun-if-changed=build.rs");
}
