// The link scheme follows PAGETIDE_RELEASE (ADR 0049): the Rust side decides it from that variable, the bundle registers
// it from the configuration, so a build where the two disagree is refused.
fn check_link_scheme() {
    println!("cargo:rerun-if-env-changed=PAGETIDE_RELEASE");
    println!("cargo:rerun-if-env-changed=TAURI_CONFIG");
    let read = |text: &str| serde_json::from_str::<serde_json::Value>(text).expect("invalid tauri configuration");
    let base = read(&std::fs::read_to_string("tauri.conf.json").expect("tauri.conf.json"));
    let overlay = std::env::var("TAURI_CONFIG").map(|text| read(&text)).unwrap_or_default();
    let path = "/plugins/deep-link/desktop/schemes";
    let schemes = overlay.pointer(path).or_else(|| base.pointer(path));
    let want = if std::env::var_os("PAGETIDE_RELEASE").is_some() { "pagetide" } else { "pagetide-dev" };
    assert_eq!(schemes, Some(&serde_json::json!([want])),
               "a release build needs PAGETIDE_RELEASE=1 and `--config tauri.release.conf.json` together");
}

fn main() {
    check_link_scheme();
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["save_export", "complete_quit", "pick_folder", "relaunch", "open_pdf_file", "reveal_pdf_file",
                                                   "cnki_start", "cnki_poll", "cnki_cancel", "cnki_next", "cnki_report",
                                                   "pdf_window_open", "pdf_window_poll", "pdf_window_take", "pdf_window_cancel",
                                                   "pdf_window_chunk", "take_deep_link"])
    )).expect("failed to build desktop permissions");
}
