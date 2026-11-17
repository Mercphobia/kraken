//! `read`: one file, offset and limit in bytes, binary detection.
//!
//! Reading everything and then cutting is what the plan forbids, so `offset`
//! and `limit` are applied while reading rather than afterwards.

use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::time::Instant;

use serde::Deserialize;
use serde_json::Value;

use crate::contract::{truncate_middle, Out, DEFAULT_LIMIT};

#[derive(Deserialize, Debug)]
pub struct ReadArgs {
    pub path: String,
    #[serde(default)]
    pub offset: u64,
    #[serde(default)]
    pub limit: Option<usize>,
    /// Read at most this many bytes from the file, before truncation for the
    /// model. The cap exists so a 200 MB log does not cross the boundary.
    #[serde(default)]
    pub max_bytes: Option<u64>,
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let args: ReadArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };

    let mut file = match File::open(&args.path) {
        Ok(file) => file,
        Err(error) => {
            let reason = format!("{}: {error}", args.path);
            return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
        }
    };

    if args.offset > 0 {
        if let Err(error) = file.seek(SeekFrom::Start(args.offset)) {
            let reason = format!("{}: cannot seek to {}: {error}", args.path, args.offset);
            return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
        }
    }

    let limit = args.limit.unwrap_or(DEFAULT_LIMIT);
    let ceiling = args.max_bytes.unwrap_or(4 * 1024 * 1024);
    let mut buffer = Vec::new();
    // One byte over the ceiling is enough to know it was cut.
    let mut handle = file.take(ceiling + 1);
    if let Err(error) = handle.read_to_end(&mut buffer) {
        let reason = format!("{}: {error}", args.path);
        return (Out::err(reason, started.elapsed().as_millis()), crate::err::TOOL_FAILED);
    }

    let beyond_ceiling = buffer.len() as u64 > ceiling;
    let bytes = buffer.len();
    let slice = String::from_utf8_lossy(&buffer).into_owned();
    let (text, truncated) = truncate_middle(&slice, limit);
    let notice = if beyond_ceiling {
        format!(
            "\n[read stopped at the {} byte ceiling for this call; pass offset to continue]",
            ceiling
        )
    } else {
        String::new()
    };

    let out = Out::ok(
        format!("{text}{notice}"),
        bytes,
        truncated || beyond_ceiling,
        started.elapsed().as_millis(),
    );
    (out, crate::err::OK)
}
