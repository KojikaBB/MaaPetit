//! Optional reminders in the desktop process. The foreground observer never sends input.
mod chime;

use maapetit_core::commands::utils::{get_app_data_dir, write_atomic};
use serde::{Deserialize, Serialize};
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter};

const HOUR: u64 = 3600;
const GRACE_SECONDS: u64 = 60;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub(crate) struct Settings {
    enabled: bool,
    sound: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            enabled: false,
            sound: false,
        }
    }
}
// The CN server changes game day at 06:00 UTC+8 (22:00 UTC).
fn game_day(hour: u64) -> u64 {
    (hour + 2) / 24
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct Quota {
    hour: u64,
    left: u32,
    at: u64,
}

#[derive(Default, Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub(crate) struct Reminder {
    #[serde(flatten)]
    settings: Settings,
    last_hour: u64,
    unread: bool,
    quota: Option<Quota>,
}

impl Reminder {
    fn exhausted(&self, hour: u64) -> bool {
        self.quota
            .as_ref()
            .is_some_and(|q| q.left == 0 && game_day(q.hour) == game_day(hour))
    }

    fn observe(&mut self, q: Quota, hour: u64) {
        if q.left > 3
            || q.hour > hour
            || game_day(q.hour) != game_day(hour)
            || self.quota.as_ref().is_some_and(|old| old.at >= q.at)
            || self.exhausted(hour)
        {
            return;
        }
        if q.hour == self.last_hour || q.left == 0 {
            self.unread = false;
        }
        self.quota = Some(q);
    }

    fn due(&mut self, seconds: u64) -> bool {
        let hour = seconds / HOUR;
        if !self.settings.enabled || self.last_hour >= hour {
            return false;
        }
        self.last_hour = hour;
        self.unread = false;
        if self.exhausted(hour) || seconds % HOUR >= GRACE_SECONDS {
            return false;
        }
        self.unread = true;
        true
    }
}

fn now() -> Duration {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
}

fn config_path() -> Result<PathBuf, String> {
    Ok(get_app_data_dir()?.join("config/star-orders.json"))
}

fn read(path: &Path) -> Result<Reminder, String> {
    match fs::read(path) {
        Ok(bytes) => serde_json::from_slice(&bytes).map_err(|e| e.to_string()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Reminder::default()),
        Err(e) => Err(e.to_string()),
    }
}

// Serialize the disk update across windows and processes sharing this portable copy.
// Release the lock before playing audio.
fn update<T>(path: &Path, edit: impl FnOnce(&mut Reminder) -> T) -> Result<(Reminder, T), String> {
    let lock = File::options()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path.with_extension("lock"))
        .map_err(|e| e.to_string())?;
    lock.lock().map_err(|e| e.to_string())?;
    let mut state = read(path)?;
    let old = state.clone();
    let result = edit(&mut state);
    if state != old {
        let json = serde_json::to_vec(&state).map_err(|e| e.to_string())?;
        write_atomic(path, json).map_err(|e| e.to_string())?;
    }
    Ok((state, result))
}

#[tauri::command]
pub(crate) fn star_order_status() -> Result<Reminder, String> {
    let state = read(&config_path()?)?;
    Ok(state)
}

#[tauri::command]
pub(crate) fn star_order_change(settings: Option<Settings>) -> Result<Reminder, String> {
    let path = config_path()?;
    fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    let (state, ()) = update(&path, |s| {
        if let Some(next) = settings {
            let hour = now().as_secs() / HOUR;
            if !s.settings.enabled && next.enabled {
                s.last_hour = hour;
            }
            if !next.enabled {
                s.unread = false;
            }
            s.settings = next;
        }
    })?;
    #[cfg(windows)]
    if state.settings.enabled {
        ensure_overlay();
    }
    Ok(state)
}

fn alert(app: &AppHandle, state: &Reminder) {
    if !state.settings.sound {
        return;
    }
    let handle = app.clone();
    std::thread::spawn(move || {
        if let Err(err) = chime::play(70) {
            log::warn!("Star order chime: {err}");
            let _ = handle.emit_to("main", "star-order-audio-error", ());
        }
    });
}

fn tick(app: &AppHandle) -> Result<(), String> {
    let path = config_path()?;
    if !path.exists() {
        return Ok(());
    }
    let (state, notify) = update(&path, |s| s.due(now().as_secs()))?;
    let _ = app.emit_to("main", "star-order-hour", ());
    if notify {
        alert(app, &state);
    }
    Ok(())
}

fn until_next_hour(time: Duration) -> Duration {
    Duration::from_secs((time.as_secs() / HOUR + 1) * HOUR) - time
}

#[cfg(windows)]
fn ensure_overlay() {
    // A disabled feature must not start Python on a clean install.
    static WORKER: std::sync::Mutex<Option<std::process::Child>> = std::sync::Mutex::new(None);
    let Ok(mut child) = WORKER.lock() else { return };
    if child
        .as_mut()
        .is_some_and(|c| matches!(c.try_wait(), Ok(None)))
    {
        return;
    }
    match start_overlay() {
        Ok(worker) => *child = Some(worker),
        Err(e) => log::warn!("Star overlay: {e}"),
    }
}

#[cfg(windows)]
fn start_overlay() -> Result<std::process::Child, String> {
    use std::os::windows::process::CommandExt;
    let root = maapetit_core::commands::utils::get_exe_directory()?;
    if !root
        .join("python/Lib/site-packages/maapetit/agent/star_overlay.py")
        .is_file()
    {
        return Err("star_overlay.py not installed".into());
    }
    std::process::Command::new(root.join("python/python.exe"))
        .args(["-B", "-X", "utf8", "-m", "maapetit.agent.star_overlay"])
        .arg(std::process::id().to_string())
        .env("MAAPETIT_ROOT", &root)
        .env("MAAFW_BINARY_PATH", root.join("maafw"))
        .current_dir(root)
        .creation_flags(0x08000000)
        .spawn()
        .map_err(|e| e.to_string())
}

pub(crate) fn start(app: &AppHandle) {
    #[cfg(windows)]
    if config_path()
        .and_then(|path| read(&path))
        .is_ok_and(|s| s.settings.enabled)
    {
        ensure_overlay();
    }
    let handle = app.clone();
    std::thread::spawn(move || {
        let mut current = now();
        let mut last_observation = None;
        let observation = get_app_data_dir()
            .ok()
            .map(|dir| dir.join("cache/star-observed.json"));
        loop {
            let max_wait = 1;
            std::thread::sleep(until_next_hour(current).min(Duration::from_secs(max_wait)));
            let next = now();
            let boundary = next.as_secs() / HOUR > current.as_secs() / HOUR;
            if let Some(file) = observation.as_ref() {
                if let Ok(modified) = file.metadata().and_then(|m| m.modified()) {
                    if last_observation != Some(modified) {
                        if let Ok((_, ())) = (|| -> Result<_, String> {
                            let q: Quota =
                                serde_json::from_slice(&fs::read(file).map_err(|e| e.to_string())?)
                                    .map_err(|e| e.to_string())?;
                            update(&config_path()?, |s| s.observe(q, next.as_secs() / HOUR))
                        })() {
                            last_observation = Some(modified);
                            let _ = handle.emit_to("main", "star-order-hour", ());
                        }
                    }
                }
            }
            if boundary {
                if let Err(err) = tick(&handle) {
                    log::warn!("Star order reminder: {err}");
                }
            }
            current = next;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn seen_order_can_repeat_next_hour_but_zero_lasts_until_cn_reset() {
        let mut s = Reminder::default();
        s.settings.enabled = true;
        assert!(s.due(17 * HOUR));
        s.observe(
            Quota {
                hour: 17,
                left: 1,
                at: 1,
            },
            17,
        );
        assert!(!s.unread);
        assert!(s.due(18 * HOUR));
        s.observe(
            Quota {
                hour: 18,
                left: 0,
                at: 2,
            },
            18,
        );
        assert!(!s.unread && s.settings.enabled);
        let mut s: Reminder = serde_json::from_str(&serde_json::to_string(&s).unwrap()).unwrap();
        assert!(!s.due(21 * HOUR));
        assert!(s.due(22 * HOUR));
        assert_eq!(
            until_next_hour(Duration::from_millis(3599994)),
            Duration::from_millis(6)
        );
        assert!(!s.due(23 * HOUR + 190));
    }
    #[test]
    fn simultaneous_claims_ring_once_and_settings_survive_reload() {
        let dir = std::env::temp_dir().join(format!(
            "order-qa-{}-{}",
            std::process::id(),
            now().as_nanos()
        ));
        fs::create_dir(&dir).unwrap();
        let path = dir.join("star-orders.json");
        update(&path, |s| {
            s.settings.enabled = true;
            s.last_hour = 123;
        })
        .unwrap();
        let claims: Vec<_> = (0..4)
            .map(|_| {
                let p = path.clone();
                std::thread::spawn(move || update(&p, |s| s.due(124 * HOUR)).unwrap().1)
            })
            .collect();
        assert_eq!(
            claims
                .into_iter()
                .filter_map(|c| c.join().ok())
                .filter(|&v| v)
                .count(),
            1
        );
        assert!(read(&path).unwrap().unread);
        fs::remove_file(path.with_extension("lock")).unwrap();
        fs::remove_file(path).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
