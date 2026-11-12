//! Exit codes and the mapping from a failure to one.
//!
//! The code is part of the contract: 0 is a result, 1 is a tool that ran and
//! failed, 2 is a malformed call. The engine treats 2 as `tool.error`, not
//! `tool.result`, because a call the engine built wrongly must not look like a
//! tool that answered. That distinction only holds if exit 2 prints nothing on
//! stdout: a result object alongside a bad-call code would leave the engine
//! deciding which of two channels to believe.

use crate::contract::Out;

pub const OK: i32 = 0;
pub const TOOL_FAILED: i32 = 1;
pub const BAD_CALL: i32 = 2;

pub fn emit(out: &Out, code: i32) -> i32 {
    if code == BAD_CALL {
        // The reason belongs on stderr; stdout stays empty so there is exactly
        // one interpretation of this call.
        let reason = out.error.as_deref().unwrap_or("malformed call");
        eprintln!("kraken-tools: {reason}");
        return BAD_CALL;
    }
    match serde_json::to_string(out) {
        Ok(line) => {
            println!("{line}");
            code
        }
        // Failing to serialize our own struct is a bug in this binary, not a
        // tool failure; say so on stderr and exit with the call error.
        Err(error) => {
            eprintln!("kraken-tools: cannot serialize result: {error}");
            BAD_CALL
        }
    }
}
