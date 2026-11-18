//! `list`: directory entries with size and kind, no recursion by default.
//!
//! Sorted by name so two runs over the same directory produce the same text.
//! An unsorted listing looks non-deterministic in a journal and makes a diff of
//! two tool results useless.

use std::fs;
use std::path::Path;
use std::time::Instant;

use serde::Deserialize;
use serde_json::Value;

use crate::contract::{truncate_middle, Out, DEFAULT_LIMIT};

/// A recursive listing is bounded so one call cannot walk the whole disk.
const MAX_ENTRIES: usize = 10_000;

#[derive(Deserialize, Debug)]
pub struct ListArgs {
    #[serde(default = "default_path")]
    pub path: String,
    /// One-level default matches what a person means by "ls"; deeper needs a
    /// flag, because a recursive listing of a source tree floods the context.
    #[serde(default)]
    pub recursive: bool,
    #[serde(default)]
    pub limit: Option<usize>,
}

fn default_path() -> String {
    ".".to_string()
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let args: ListArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };

    let root = Path::new(&args.path);
    let mut lines: Vec<String> = Vec::new();

    if args.recursive {
        // A missing root is a failed call, not an empty listing with an error
        // line inside a successful result.
        if let Err(error) = fs::symlink_metadata(root) {
            let reason = format!("{}: {error}", args.path);
            return (
                Out::err(reason, started.elapsed().as_millis()),
                crate::err::TOOL_FAILED,
            );
        }
        collect_recursive(root, root, &mut lines);
    } else {
        let entries = match fs::read_dir(root) {
            Ok(entries) => entries,
            Err(error) => {
                let reason = format!("{}: {error}", args.path);
                return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
            }
        };
        for entry in entries.flatten() {
            lines.push(describe(&entry, root));
        }
    }

    lines.sort();
    let joined = lines.join("\n");
    let limit = args.limit.unwrap_or(DEFAULT_LIMIT);
    let (text, truncated) = truncate_middle(&joined, limit);
    let out = Out::ok(
        text,
        joined.len(),
        truncated,
        started.elapsed().as_millis(),
    );
    (out, crate::err::OK)
}

fn collect_recursive(root: &Path, directory: &Path, lines: &mut Vec<String>) {
    if lines.len() >= MAX_ENTRIES {
        return;
    }
    let entries = match fs::read_dir(directory) {
        Ok(entries) => entries,
        Err(error) => {
            lines.push(format!("{}: {error}", directory.display()));
            return;
        }
    };
    for entry in entries.flatten() {
        if lines.len() >= MAX_ENTRIES {
            lines.push(format!("... stopped after {MAX_ENTRIES} entries ..."));
            return;
        }
        lines.push(describe(&entry, root));
        // `DirEntry::file_type` does not follow a symlink. Recursing through
        // `path().is_dir()` did, so `ws/etc -> /etc` listed the host's /etc.
        match entry.file_type() {
            Ok(kind) if kind.is_dir() => collect_recursive(root, &entry.path(), lines),
            _ => {}
        }
    }
}

fn describe(entry: &fs::DirEntry, root: &Path) -> String {
    let path = entry.path();
    let relative = path.strip_prefix(root).unwrap_or(&path);
    let metadata = entry.metadata().ok();
    let kind = match entry.file_type() {
        Ok(file_type) if file_type.is_symlink() => "link",
        Ok(file_type) if file_type.is_dir() => "dir ",
        _ => "file",
    };
    let size = metadata.as_ref().map(|meta| meta.len()).unwrap_or(0);
    format!("{kind} {:>10} {}", size, relative.display())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("kraken-list-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn a_missing_root_is_a_failed_call_even_when_recursive() {
        let (out, code) = run(&json!({
            "path": "/nonexistent/kraken-list-probe",
            "recursive": true
        }));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(!out.ok);
        assert!(out.error.unwrap_or_default().contains("kraken-list-probe"));
    }

    #[cfg(unix)]
    #[test]
    fn a_symlinked_directory_is_listed_but_not_walked() {
        use std::os::unix::fs::symlink;

        let root = scratch("symlink-root");
        let outside = scratch("symlink-outside");
        fs::write(outside.join("secret.txt"), "secret").unwrap();
        symlink(&outside, root.join("link")).unwrap();

        let (out, code) = run(&json!({
            "path": root.display().to_string(),
            "recursive": true
        }));
        assert_eq!(code, crate::err::OK);
        assert!(out.text.contains("link"), "{}", out.text);
        assert!(
            !out.text.contains("secret.txt"),
            "walked through a symlink: {}",
            out.text
        );
    }
}
