//! pagetide:// links (ADR 0049). The shell checks the scheme and length and keeps the text; the page takes it with
//! `take_deep_link` and parses it (app/static/deep-link.js). Link text is data: it is never put into a script.

use std::sync::{atomic::Ordering, Mutex};
use tauri::{AppHandle, Manager, State, Url, WebviewWindow};

/// Release builds own `pagetide`, development builds `pagetide-dev`, so a development build never takes over the
/// release links. build.rs refuses a build whose bundle configuration registers the other one.
pub const SCHEME: &str = if crate::RELEASE_BUILD { "pagetide" } else { "pagetide-dev" };
const MAX_URL: usize = 4096;

#[derive(Default)]
pub struct Pending(Mutex<Option<String>>);

fn accept(url: &str, scheme: &str) -> Option<String> {
    let ours = url.len() <= MAX_URL
        && url.bytes().all(|b| b.is_ascii_graphic())
        && url.strip_prefix(scheme).is_some_and(|rest| rest.starts_with("://"));
    ours.then(|| url.to_owned())
}

/// Keep the newest accepted link, bring the window forward and tell the page. A page that is still loading takes the
/// link itself once it is ready.
pub fn receive(handle: &AppHandle, urls: &[Url]) {
    let Some(url) = urls.iter().rev().find_map(|url| accept(url.as_str(), SCHEME)) else { return; };
    if handle.try_state::<crate::DesktopSession>().is_some_and(|s| s.quitting.load(Ordering::SeqCst)) {
        return;
    }
    match handle.state::<Pending>().0.lock() {
        Ok(mut slot) => *slot = Some(url),
        Err(_) => return,
    }
    crate::show_main_window(handle);
    if let Some(window) = handle.get_webview_window("main") {
        let _ = window.eval("window.PTDeepLinkArrived && window.PTDeepLinkArrived()");
    }
}

#[tauri::command]
pub fn take_deep_link(window: WebviewWindow, session: State<'_, crate::DesktopSession>,
                      pending: State<'_, Pending>) -> Result<Option<String>, String> {
    crate::owned_page(&window, &session)?;
    Ok(pending.0.lock().map_err(|_| "Deep link state unavailable")?.take())
}

#[cfg(test)]
mod tests {
    use super::accept;

    #[test]
    fn only_the_builds_own_scheme_within_the_length_limit_is_kept() {
        assert_eq!(accept("pagetide-dev://settings", "pagetide-dev").as_deref(), Some("pagetide-dev://settings"));
        assert!(accept("pagetide://settings", "pagetide-dev").is_none());
        assert!(accept("pagetide-dev://settings", "pagetide").is_none());
        assert!(accept("pagetide-devx://settings", "pagetide-dev").is_none());
        assert!(accept("https://example.org/", "pagetide").is_none());
        assert!(accept("pagetide://paper/a b", "pagetide").is_none());
        assert!(accept(&format!("pagetide://paper/{}", "a".repeat(5000)), "pagetide").is_none());
    }

    #[test]
    fn a_test_build_without_the_release_variable_uses_the_development_scheme() {
        assert_eq!(super::SCHEME, if option_env!("PAGETIDE_RELEASE").is_some() { "pagetide" } else { "pagetide-dev" });
    }
}
