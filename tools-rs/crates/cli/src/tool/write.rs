//! `write`: whole-file write through a temp file and a rename.
//!
//! `fs::write` truncates first, so a crash mid-write leaves an empty file where
//! the old content used to be. Writing beside the target and renaming makes the
//! rename the commit point: before it the old file is intact, after it the new
//! file is complete.
//!
//! The temporary name is created fresh with `O_CREAT|O_EXCL`. A name derived
//! from the target (`f.txt.kraken-tmp`) is predictable: an attacker who can
//! write in the directory pre-plants a symlink there and the write lands on the
//! symlink's target instead, outside the workspace. `create_new` refuses an
//! existing path of any kind, symlinks included.

use std::fs::{self, OpenOptions};
use std::io::{ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use serde::Deserialize;
use serde_json::Value;

use crate::contract::Out;

#[derive(Deserialize, Debug)]
pub struct WriteArgs {
    pub path: String,
    pub content: String,
    #[serde(default)]
    pub create_parents: bool,
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let args: WriteArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };

    let path = Path::new(&args.path);
    if args.create_parents {
        if let Some(parent) = path.parent() {
            if let Err(error) = fs::create_dir_all(parent) {
                let reason = format!("{}: cannot create parents: {error}", args.path);
                return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
            }
        }
    }

    let parent = path
        .parent()
        .filter(|candidate| !candidate.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let (mut temporary, temporary_path) = match create_temporary(parent, path) {
        Ok(created) => created,
        Err(error) => {
            let reason = format!("{}: cannot create temporary file: {error}", args.path);
            return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
        }
    };

    let written = args.content.as_bytes().len();
    if let Err(error) = temporary.write_all(args.content.as_bytes()) {
        drop(temporary);
        let _ = fs::remove_file(&temporary_path);
        let reason = format!("{}: cannot write: {error}", args.path);
        return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
    }
    drop(temporary);
    if let Err(error) = fs::rename(&temporary_path, path) {
        let _ = fs::remove_file(&temporary_path);
        let reason = format!("{}: cannot replace: {error}", args.path);
        return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
    }

    let out = Out::ok(
        format!("wrote {written} bytes to {}", args.path),
        written,
        false,
        started.elapsed().as_millis(),
    );
    (out, crate::err::OK)
}

/// A file this call created, in the target's directory, under a fresh name.
fn create_temporary(
    parent: &Path,
    target: &Path,
) -> std::io::Result<(fs::File, PathBuf)> {
    let stem = target
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_else(|| "file".to_string());
    for attempt in 0..64u32 {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|elapsed| elapsed.as_nanos())
            .unwrap_or(0);
        let candidate = parent.join(format!(
            ".{stem}.kraken-tmp.{}.{nanos}.{attempt}",
            std::process::id()
        ));
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&candidate)
        {
            Ok(file) => return Ok((file, candidate)),
            // Only a name collision is retried. A symlink also lands here,
            // which is the point: it is never followed.
            Err(error) if error.kind() == ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
    Err(std::io::Error::new(
        ErrorKind::AlreadyExists,
        "no unique temporary name after 64 attempts",
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("kraken-write-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn a_write_replaces_the_file_and_leaves_no_temp_behind() {
        let dir = scratch("roundtrip");
        let target = dir.join("notes.txt");
        fs::write(&target, "old").unwrap();

        let (out, code) = run(&json!({"path": target.display().to_string(), "content": "new"}));
        assert_eq!(code, crate::err::OK);
        assert!(out.ok);
        assert_eq!(fs::read_to_string(&target).unwrap(), "new");
        let leftovers: Vec<_> = fs::read_dir(&dir)
            .unwrap()
            .flatten()
            .filter(|entry| entry.file_name().to_string_lossy().contains("kraken-tmp"))
            .collect();
        assert!(leftovers.is_empty(), "temporary file was left behind");
    }

    #[cfg(unix)]
    #[test]
    fn a_planted_temp_symlink_is_never_followed() {
        use std::os::unix::fs::symlink;

        let dir = scratch("symlink");
        let victim = dir.join("victim.txt");
        fs::write(&victim, "untouched").unwrap();
        // The old implementation derived this name from the target.
        let predictable = dir.join("f.txt.kraken-tmp");
        symlink(&victim, &predictable).unwrap();

        let target = dir.join("f.txt");
        let (out, code) = run(&json!({"path": target.display().to_string(), "content": "PWNED"}));
        assert_eq!(code, crate::err::OK);
        assert!(out.ok);
        assert_eq!(fs::read_to_string(&victim).unwrap(), "untouched");
        assert_eq!(fs::read_to_string(&target).unwrap(), "PWNED");
        assert!(fs::symlink_metadata(&predictable).unwrap().file_type().is_symlink());
    }

    #[test]
    fn create_parents_is_opt_in() {
        let dir = scratch("parents");
        let target = dir.join("a").join("b").join("c.txt");
        let (out, code) = run(&json!({"path": target.display().to_string(), "content": "x"}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(!out.ok);

        let (out, code) = run(&json!({
            "path": target.display().to_string(),
            "content": "x",
            "create_parents": true
        }));
        assert_eq!(code, crate::err::OK);
        assert!(out.ok);
        assert_eq!(fs::read_to_string(&target).unwrap(), "x");
    }
}
