//! `edit`: replace one unique string in a file.
//!
//! Uniqueness is the whole safety property. Replacing "the first match" edits a
//! file the model did not read -- the same three characters exist twice and the
//! wrong one changed. So a string that occurs zero times and a string that
//! occurs twice both fail, with the count in the reason, and the caller has to
//! say more context instead of guessing.
//!
//! The write is atomic by the same route as `write`: a temp file in the same
//! directory, then a rename. A crash mid-edit leaves the original intact.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::Instant;

use serde::Deserialize;
use serde_json::Value;

use crate::contract::Out;

#[derive(Deserialize, Debug)]
pub struct EditArgs {
    pub path: String,
    pub old: String,
    pub new: String,
    /// Replace every occurrence instead of requiring exactly one.
    #[serde(default)]
    pub all: bool,
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let args: EditArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };
    if args.old.is_empty() {
        // An empty search string matches everywhere and would insert between
        // every character. There is no edit a person means by that.
        return (
            Out::err("old must not be empty", 0),
            crate::err::BAD_CALL,
        );
    }

    let path = Path::new(&args.path);
    let original = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) => {
            let reason = format!("{}: {error}", args.path);
            return (
                Out::err(reason, started.elapsed().as_millis()),
                crate::err::TOOL_FAILED,
            );
        }
    };

    let count = original.matches(&args.old).count();
    if count == 0 {
        let reason = format!("{}: old string not found (0 matches)", args.path);
        return (
            Out::err(reason, started.elapsed().as_millis()),
            crate::err::TOOL_FAILED,
        );
    }
    if count > 1 && !args.all {
        let reason = format!(
            "{}: old string occurs {count} times; add context or pass all=true",
            args.path
        );
        return (
            Out::err(reason, started.elapsed().as_millis()),
            crate::err::TOOL_FAILED,
        );
    }

    let updated = if args.all {
        original.replace(&args.old, &args.new)
    } else {
        original.replacen(&args.old, &args.new, 1)
    };

    if let Err(error) = write_atomically(path, updated.as_bytes()) {
        let reason = format!("{}: {error}", args.path);
        return (
            Out::err(reason, started.elapsed().as_millis()),
            crate::err::TOOL_FAILED,
        );
    }

    let elapsed = started.elapsed().as_millis();
    let replaced = if args.all { count } else { 1 };
    let text = format!(
        "{}: replaced {replaced} occurrence(s), {} -> {} bytes",
        args.path,
        original.len(),
        updated.len()
    );
    (Out::ok(text, updated.len(), false, elapsed), crate::err::OK)
}

/// Temp file beside the target, then rename. Same directory, because rename
/// across filesystems copies instead of replacing.
fn write_atomically(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let parent = path.parent().filter(|dir| !dir.as_os_str().is_empty());
    let dir = parent.unwrap_or_else(|| Path::new("."));
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let temp: PathBuf = dir.join(format!(".{name}.kraken-edit.{}", std::process::id()));

    {
        let mut file = fs::File::create(&temp)?;
        file.write_all(bytes)?;
        file.sync_all()?;
    }
    match fs::rename(&temp, path) {
        Ok(()) => Ok(()),
        Err(error) => {
            let _ = fs::remove_file(&temp);
            Err(error)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn scratch(name: &str, body: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("kraken-edit-{}-{name}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let path = dir.join("f.txt");
        fs::write(&path, body).unwrap();
        path
    }

    #[test]
    fn one_unique_match_is_replaced() {
        let path = scratch("unique", "alpha beta gamma");
        let (out, code) = run(&json!({"path": path.display().to_string(), "old": "beta", "new": "BETA"}));
        assert_eq!(code, crate::err::OK, "{:?}", out.error);
        assert_eq!(fs::read_to_string(&path).unwrap(), "alpha BETA gamma");
    }

    #[test]
    fn two_matches_are_refused_without_all() {
        let path = scratch("ambig", "x x");
        let (out, code) = run(&json!({"path": path.display().to_string(), "old": "x", "new": "y"}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(out.error.unwrap().contains("2 times"));
        assert_eq!(fs::read_to_string(&path).unwrap(), "x x", "file must be untouched");
    }

    #[test]
    fn all_true_replaces_every_match() {
        let path = scratch("all", "x x x");
        let (_, code) = run(&json!({"path": path.display().to_string(), "old": "x", "new": "y", "all": true}));
        assert_eq!(code, crate::err::OK);
        assert_eq!(fs::read_to_string(&path).unwrap(), "y y y");
    }

    #[test]
    fn no_match_is_a_failure_not_a_silent_success() {
        let path = scratch("none", "abc");
        let (_, code) = run(&json!({"path": path.display().to_string(), "old": "zzz", "new": "y"}));
        assert_eq!(code, crate::err::TOOL_FAILED);
    }

    #[test]
    fn an_empty_old_is_a_bad_call() {
        let path = scratch("empty", "abc");
        let (_, code) = run(&json!({"path": path.display().to_string(), "old": "", "new": "y"}));
        assert_eq!(code, crate::err::BAD_CALL);
    }

    #[test]
    fn a_missing_file_names_the_path() {
        let (out, code) = run(&json!({"path": "/nonexistent/kraken-probe", "old": "a", "new": "b"}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(out.error.unwrap().contains("kraken-probe"));
    }

    #[test]
    fn no_temp_file_is_left_behind() {
        let path = scratch("clean", "abc");
        run(&json!({"path": path.display().to_string(), "old": "a", "new": "z"}));
        let leftovers: Vec<_> = fs::read_dir(path.parent().unwrap())
            .unwrap()
            .flatten()
            .filter(|entry| entry.file_name().to_string_lossy().contains("kraken-edit"))
            .collect();
        assert!(leftovers.is_empty(), "temp file survived: {leftovers:?}");
    }
}
