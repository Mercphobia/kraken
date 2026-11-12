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
    let entries = match fs::read_dir(directory) {
        Ok(entries) => entries,
        Err(error) => {
            lines.push(format!("{}: {error}", directory.display()));
            return;
        }
    };
    for entry in entries.flatten() {
        lines.push(describe(&entry, root));
        if entry.path().is_dir() {
            collect_recursive(root, &entry.path(), lines);
        }
    }
}

fn describe(entry: &fs::DirEntry, root: &Path) -> String {
    let path = entry.path();
    let relative = path.strip_prefix(root).unwrap_or(&path);
    let metadata = entry.metadata().ok();
    let kind = if path.is_dir() {
        "dir "
    } else if path.is_symlink() {
        "link"
    } else {
        "file"
    };
    let size = metadata.as_ref().map(|meta| meta.len()).unwrap_or(0);
    format!("{kind} {:>10} {}", size, relative.display())
}
