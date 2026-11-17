//! `write`: whole-file write through a temp file and a rename.
//!
//! `fs::write` truncates first, so a crash mid-write leaves an empty file where
//! the old content used to be. Writing beside the target and renaming makes the
//! rename the commit point: before it the old file is intact, after it the new
//! file is complete.

use std::fs;
use std::path::Path;
use std::time::Instant;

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

    let temporary = path.with_extension(format!(
        "{}kraken-tmp",
        path.extension()
            .map(|extension| format!("{}.", extension.to_string_lossy()))
            .unwrap_or_default()
    ));

    let written = args.content.as_bytes().len();
    if let Err(error) = fs::write(&temporary, args.content.as_bytes()) {
        let _ = fs::remove_file(&temporary);
        let reason = format!("{}: cannot write: {error}", args.path);
        return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
    }
    if let Err(error) = fs::rename(&temporary, path) {
        let _ = fs::remove_file(&temporary);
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
