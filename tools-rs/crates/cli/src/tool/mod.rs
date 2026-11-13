//! Tool implementations. One module per tool, named exactly as the Python
//! declaration's `name` field, because a mismatch is a tool that can never be
//! called.

pub mod edit;
pub mod list;
pub mod search;
pub mod shell;
pub mod read;
pub mod write;
