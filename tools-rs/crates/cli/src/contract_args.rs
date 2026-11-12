//! Argument decoding shared by every tool.
//!
//! Deserialization errors are reported with the field that failed, because
//! "invalid arguments" sends the reader back to the schema and a named field
//! does not. The caller maps the failure to exit 2: a call the engine got wrong
//! must never look like a tool that answered.

use serde::de::DeserializeOwned;
use serde_json::Value;

pub fn contract_args<T: DeserializeOwned>(raw: &Value) -> Result<T, String> {
    serde_json::from_value(raw.clone()).map_err(|error| format!("invalid arguments: {error}"))
}
