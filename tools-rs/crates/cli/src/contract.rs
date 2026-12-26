//! The wire shape between the tool binary and the Python engine.
//!
//! Exactly one JSON object crosses the process boundary per call. Anything a
//! human should read goes to stderr, because a log line on stdout turns the
//! object into two documents and the engine refuses to parse it.
//!
//! `error` is never folded into `text`. A failed tool returns `ok: false` with
//! a reason and empty text, so the model reads a failure rather than output.

use serde::Serialize;

/// Default ceiling for one result. A tool that produces 200 MB must cut it
/// before it crosses the process boundary, not after.
pub const DEFAULT_LIMIT: usize = 32 * 1024;

#[derive(Serialize, Debug, Default)]
pub struct Meta {
    pub bytes: usize,
    pub truncated: bool,
    pub duration_ms: u128,
}

#[derive(Serialize, Debug)]
pub struct Out {
    pub ok: bool,
    pub text: String,
    pub meta: Meta,
    pub error: Option<String>,
}

impl Out {
    pub fn ok(text: String, bytes: usize, truncated: bool, duration_ms: u128) -> Self {
        Out {
            ok: true,
            text,
            meta: Meta { bytes, truncated, duration_ms },
            error: None,
        }
    }

    pub fn err(reason: impl Into<String>, duration_ms: u128) -> Self {
        Out {
            ok: false,
            text: String::new(),
            meta: Meta { bytes: 0, truncated: false, duration_ms },
            error: Some(reason.into()),
        }
    }
}

/// Cut `text` to roughly `limit` bytes, keeping the head and the tail.
///
/// Head only loses the last lines, and the last lines of a long command are
/// usually the interesting ones. The cut lands on a char boundary: slicing raw
/// bytes splits a multi-byte character in half, and the engine then holds text
/// that is not valid UTF-8 at all.
pub fn truncate_middle(text: &str, limit: usize) -> (String, bool) {
    let bytes = text.len();
    if bytes <= limit {
        return (text.to_string(), false);
    }

    // Reserve room for the marker so the result stays near the limit.
    let marker_budget = 48;
    let keep = limit.saturating_sub(marker_budget);
    let head_target = keep * 2 / 3;
    let tail_target = keep - head_target;

    let head_end = floor_boundary(text, head_target);
    let tail_start = ceil_boundary(text, bytes - tail_target);
    let dropped = tail_start.saturating_sub(head_end);

    let head = &text[..head_end];
    let tail = &text[tail_start..];
    let marker = format!("\n... [truncated {} bytes] ...\n", dropped);
    (format!("{head}{marker}{tail}"), true)
}

fn floor_boundary(text: &str, index: usize) -> usize {
    let mut at = index.min(text.len());
    while at > 0 && !text.is_char_boundary(at) {
        at -= 1;
    }
    at
}

fn ceil_boundary(text: &str, index: usize) -> usize {
    let mut at = index.min(text.len());
    while at < text.len() && !text.is_char_boundary(at) {
        at += 1;
    }
    at
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn short_text_is_untouched() {
        let (out, cut) = truncate_middle("hello", 100);
        assert_eq!(out, "hello");
        assert!(!cut);
    }

    #[test]
    fn truncation_keeps_head_and_tail_and_names_the_loss() {
        let text = "A".repeat(40_000);
        let (out, cut) = truncate_middle(&text, DEFAULT_LIMIT);
        assert!(cut);
        assert!(out.starts_with("AAAA"));
        assert!(out.ends_with("AAAA"));
        assert!(out.contains("truncated"));
        let digits: String = out
            .split("truncated ")
            .nth(1)
            .unwrap()
            .chars()
            .take_while(|c| c.is_ascii_digit())
            .collect();
        assert!(digits.parse::<usize>().unwrap() > 0);
    }

    #[test]
    fn cjk_input_stays_valid_utf8() {
        let text = "漢".repeat(20_000);
        let (out, cut) = truncate_middle(&text, DEFAULT_LIMIT);
        assert!(cut);
        // String is UTF-8 by type, so this fails only if truncation panicked.
        assert!(out.chars().count() > 1000);
        assert!(std::str::from_utf8(out.as_bytes()).is_ok());
    }

    #[test]
    fn emoji_does_not_split_a_four_byte_character() {
        let text = "😀".repeat(10_000);
        let (out, _cut) = truncate_middle(&text, 1000);
        assert!(!out.contains('\u{FFFD}'));
    }

    #[test]
    fn golden_truncation_vectors_match_python() {
        let raw = include_str!("../../../../tests/vectors/truncate.json");
        let document: serde_json::Value = serde_json::from_str(raw).expect("valid vectors");
        let cases = document["cases"].as_array().expect("cases array");
        assert!(!cases.is_empty());
        for case in cases {
            let name = case["name"].as_str().unwrap_or("?");
            let text = case["text"].as_str().expect("text");
            let limit = case["limit"].as_u64().expect("limit") as usize;
            let expected = case["output"].as_str().expect("output");
            let truncated = case["truncated"].as_bool().expect("truncated");
            let (out, cut) = truncate_middle(text, limit);
            assert_eq!(out, expected, "case {name}");
            assert_eq!(cut, truncated, "case {name}");
        }
    }

    #[test]
    fn error_out_has_empty_text_and_a_reason() {
        let out = Out::err("no such file", 3);
        assert!(!out.ok);
        assert_eq!(out.text, "");
        assert_eq!(out.error.as_deref(), Some("no such file"));
    }
}
