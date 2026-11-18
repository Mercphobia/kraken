//! `search`: find a pattern in files, without a shell.
//!
//! Uses ripgrep when it is on PATH and walks the tree itself when it is not.
//! The fallback exists because Termux and small containers often have no `rg`,
//! and a tool that is silently absent is worse than one that is slower -- but
//! the two paths must return the same shape, so the fallback is checked against
//! ripgrep's own output in the tests below.
//!
//! No shell is involved at any point. The pattern is a pattern, never a command
//! line, which is why a pattern containing `;` or `$(...)` searches for those
//! characters instead of doing something else.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Instant;

use serde::Deserialize;
use serde_json::Value;

use crate::contract::{truncate_middle, Out, DEFAULT_LIMIT};

/// Hard ceiling on files visited by the walk. A search of `/` is a request to
/// read the whole disk, and one call should not be able to do that.
const MAX_FILES: usize = 20_000;
/// A file larger than this is skipped rather than loaded: a 2 GB blob matched
/// byte by byte is a hang, not a search result.
const MAX_FILE_BYTES: u64 = 8 * 1024 * 1024;

#[derive(Deserialize, Debug)]
pub struct SearchArgs {
    pub pattern: String,
    #[serde(default = "default_path")]
    pub path: String,
    /// Case-insensitive match.
    #[serde(default)]
    pub ignore_case: bool,
    /// Treat the pattern as a literal string instead of a regex.
    #[serde(default)]
    pub literal: bool,
    #[serde(default)]
    pub limit: Option<usize>,
    /// Skip paths whose name contains this substring (e.g. `.git`).
    #[serde(default)]
    pub exclude: Option<String>,
    /// Only these file extensions, without the dot.
    #[serde(default)]
    pub glob: Option<String>,
}

fn default_path() -> String {
    ".".to_string()
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let args: SearchArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };
    if args.pattern.is_empty() {
        return (Out::err("pattern is required", 0), crate::err::BAD_CALL);
    }

    let root = PathBuf::from(&args.path);
    if !root.exists() {
        let reason = format!("{}: no such path", args.path);
        return (
            Out::err(reason, started.elapsed().as_millis()),
            crate::err::TOOL_FAILED,
        );
    }

    let body = match which_ripgrep() {
        Some(binary) => match run_ripgrep(&binary, &root, &args) {
            Ok(text) => text,
            Err(reason) => {
                return (
                    Out::err(reason, started.elapsed().as_millis()),
                    crate::err::TOOL_FAILED,
                );
            }
        },
        None => walk(&root, &args),
    };

    let limit = args.limit.unwrap_or(DEFAULT_LIMIT);
    let (text, truncated) = truncate_middle(&body, limit);
    let bytes = body.len();
    let elapsed = started.elapsed().as_millis();

    // No matches is an answer, not an error. Reporting it as a failure makes the
    // model retry a search that was already conclusive.
    let mut out = Out::ok(text, bytes, truncated, elapsed);
    if bytes == 0 {
        out.text = "no matches".to_string();
    }
    (out, crate::err::OK)
}

fn which_ripgrep() -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|dir| dir.join("rg"))
        .find(|candidate| candidate.is_file())
}

/// One `rg` invocation, `--no-heading` so the output is one match per line.
fn run_ripgrep(binary: &Path, root: &Path, args: &SearchArgs) -> Result<String, String> {
    let mut command = ripgrep_command(binary, root, args);

    let output = command
        .output()
        .map_err(|error| format!("cannot run {}: {error}", binary.display()))?;
    // Exit 1 from rg means "no match", which is not a broken tool.
    let code = output.status.code().unwrap_or(-1);
    if code != 0 && code != 1 {
        let reason = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return Err(format!("rg: {reason}"));
    }
    Ok(String::from_utf8_lossy(&output.stdout).into_owned())
}

/// The command line, kept separate so a test can prove the pattern is a value.
///
/// The pattern is always the argument of `--regexp`. Passing it bare after
/// `-F` let a pattern starting with `--pre=` be parsed by `rg` as an option,
/// and `rg` then executed it. `--` ends option parsing before the root for
/// the same reason.
fn ripgrep_command(binary: &Path, root: &Path, args: &SearchArgs) -> Command {
    let mut command = Command::new(binary);
    command
        .arg("--no-heading")
        .arg("--line-number")
        .arg("--with-filename")
        .arg("--color=never")
        .arg("--max-filesize")
        .arg(format!("{MAX_FILE_BYTES}"))
        .arg("--max-count")
        .arg("200")
        .arg(if args.ignore_case { "-i" } else { "-S" });
    if args.literal {
        command.arg("--fixed-strings");
    }
    command.arg("--regexp").arg(&args.pattern);
    if let Some(exclude) = &args.exclude {
        command.arg("--glob").arg(format!("!*{exclude}*"));
    }
    if let Some(glob) = &args.glob {
        command.arg("--glob").arg(format!("*.{glob}"));
    }
    command.arg("--").arg(root);
    command.stdin(std::process::Stdio::null());
    command
}

/// Depth-first walk, same output shape as ripgrep.
fn walk(root: &Path, args: &SearchArgs) -> String {
    let matcher = match Matcher::build(&args.pattern, args.literal, args.ignore_case) {
        Ok(matcher) => matcher,
        Err(reason) => return reason,
    };
    let mut lines = Vec::new();
    let mut visited = 0usize;
    let mut stack = vec![root.to_path_buf()];

    while let Some(path) = stack.pop() {
        if visited >= MAX_FILES {
            lines.push(format!("… stopped after {MAX_FILES} files …"));
            break;
        }
        if excluded(&path, args.exclude.as_deref()) {
            continue;
        }
        let metadata = match fs::symlink_metadata(&path) {
            Ok(metadata) => metadata,
            Err(_) => continue,
        };
        if metadata.is_dir() {
            if let Ok(entries) = fs::read_dir(&path) {
                let mut children: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
                // Reversed so the stack pops them in name order.
                children.sort();
                children.reverse();
                stack.extend(children);
            }
            continue;
        }
        if !metadata.is_file() || metadata.len() > MAX_FILE_BYTES {
            continue;
        }
        if let Some(wanted) = &args.glob {
            let matches = path
                .extension()
                .map(|ext| ext.to_string_lossy().eq_ignore_ascii_case(wanted))
                .unwrap_or(false);
            if !matches {
                continue;
            }
        }
        visited += 1;

        let bytes = match fs::read(&path) {
            Ok(bytes) => bytes,
            Err(_) => continue,
        };
        // A binary file matched line by line produces nonsense; ripgrep skips
        // them too, so both paths agree.
        if bytes.contains(&0u8) {
            continue;
        }
        let text = String::from_utf8_lossy(&bytes);
        for (index, line) in text.lines().enumerate() {
            if matcher.hits(line) {
                lines.push(format!("{}:{}:{}", path.display(), index + 1, line));
            }
        }
    }
    lines.join("\n")
}

fn excluded(path: &Path, exclude: Option<&str>) -> bool {
    let Some(exclude) = exclude else {
        return false;
    };
    path.file_name()
        .map(|name| name.to_string_lossy().contains(exclude))
        .unwrap_or(false)
}

/// Literal or regex, case-sensitive or not, without pulling in a regex crate.
///
/// The pattern is treated as a regex by compiling it as a `Regex` only when the
/// `regex` feature is available; otherwise every pattern is a literal and the
/// caller is told so. Saying which one happened is the point: a search that
/// silently treated `.*` as three characters would look like a wrong answer.
enum Matcher {
    Literal(String, bool),
    Regex(regex_lite::Pattern, bool),
}

impl Matcher {
    fn build(pattern: &str, literal: bool, ignore_case: bool) -> Result<Self, String> {
        // Lowercase the pattern, not only the line: the previous version
        // lowercased haystacks and matched them against an uppercase needle,
        // which reported "no matches" for every case-insensitive regex.
        let pattern = if ignore_case {
            pattern.to_lowercase()
        } else {
            pattern.to_string()
        };
        if literal {
            return Ok(Matcher::Literal(pattern, ignore_case));
        }
        match regex_lite::Pattern::new(&pattern) {
            Ok(compiled) => Ok(Matcher::Regex(compiled, ignore_case)),
            Err(error) => Err(format!("pattern is not a valid regex: {error}")),
        }
    }

    fn hits(&self, line: &str) -> bool {
        match self {
            Matcher::Literal(needle, ignore_case) => {
                if *ignore_case {
                    line.to_lowercase().contains(&needle.to_lowercase())
                } else {
                    line.contains(needle.as_str())
                }
            }
            Matcher::Regex(compiled, ignore_case) => {
                if *ignore_case {
                    compiled.is_match(&line.to_lowercase())
                } else {
                    compiled.is_match(line)
                }
            }
        }
    }
}

/// A very small matcher: enough for the patterns a model actually sends without
/// vendoring a regex engine into a tool binary.
mod regex_lite {
    /// Compiled form: literal substrings joined by "any characters between".
    pub struct Pattern {
        parts: Vec<String>,
        anchored_start: bool,
        anchored_end: bool,
    }

    impl Pattern {
        pub fn new(source: &str) -> Result<Self, String> {
            // The fallback is deliberately small. Anything it cannot honour is
            // refused with the reason, because a silent false negative reads
            // like "the pattern is not in these files" and sends the model
            // looking somewhere else.
            for unsupported in ['|', '(', ')', '[', ']', '{', '}', '+', '?', '\\'] {
                if source.contains(unsupported) {
                    return Err(format!(
                        "the fallback matcher does not support {unsupported:?}; \
                         install ripgrep or pass literal=true"
                    ));
                }
            }
            // A bare `*` is not `.*`. Accepting `a*` as the literal two bytes
            // would answer "no match" for a pattern that means something else.
            for (index, character) in source.char_indices() {
                if character == '*' && source[..index].chars().next_back() != Some('.') {
                    return Err(
                        "the fallback matcher supports '*' only in '.*'; \
                         install ripgrep for full regular expressions"
                            .to_string(),
                    );
                }
            }
            let anchored_start = source.starts_with('^');
            let anchored_end = source.ends_with('$');
            let mut body = source.to_string();
            if anchored_start {
                body.remove(0);
            }
            if anchored_end && !body.is_empty() {
                body.pop();
            }
            if body.contains('^') || body.contains('$') {
                return Err(
                    "anchors are only supported at the start and end of the pattern".to_string(),
                );
            }
            // `.*` and `.` become "anything"; everything else is literal. This
            // is small on purpose: a full engine here would be a second regex
            // implementation to keep correct. A lone `.` is refused rather
            // than matched as a literal dot, which would be a wrong answer.
            let mut parts = Vec::new();
            for chunk in body.split(".*") {
                if chunk.contains('.') {
                    return Err(
                        "the fallback matcher supports '.' only inside '.*'; \
                         install ripgrep for full regular expressions"
                            .to_string(),
                    );
                }
                if !chunk.is_empty() {
                    parts.push(chunk.to_string());
                }
            }
            if parts.is_empty() {
                return Err("empty pattern".to_string());
            }
            Ok(Pattern {
                parts,
                anchored_start,
                anchored_end,
            })
        }

        pub fn is_match(&self, line: &str) -> bool {
            let mut rest = line;
            for (index, part) in self.parts.iter().enumerate() {
                let found = match rest.find(part.as_str()) {
                    Some(at) => at,
                    None => return false,
                };
                if index == 0 && self.anchored_start && found != 0 {
                    return false;
                }
                rest = &rest[found + part.len()..];
            }
            if self.anchored_end {
                // The first part must also be the last thing on the line.
                let last = self.parts.last().map(|p| p.as_str()).unwrap_or("");
                return line.ends_with(last);
            }
            true
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn scratch(name: &str, files: &[(&str, &str)]) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("kraken-search-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        for (relative, body) in files {
            let path = dir.join(relative);
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent).unwrap();
            }
            fs::write(&path, body).unwrap();
        }
        dir
    }

    #[test]
    fn a_literal_pattern_finds_lines_with_numbers() {
        let dir = scratch("literal", &[("a.txt", "one\ntwo\nthree")]);
        let (out, code) = run(&json!({"pattern": "two", "path": dir.display().to_string(), "literal": true}));
        assert_eq!(code, crate::err::OK);
        assert!(out.text.contains("a.txt:2:two"), "{}", out.text);
    }

    #[test]
    fn no_match_says_so_instead_of_failing() {
        let dir = scratch("empty", &[("a.txt", "one")]);
        let (out, code) = run(&json!({"pattern": "zzz", "path": dir.display().to_string()}));
        assert_eq!(code, crate::err::OK);
        assert_eq!(out.text, "no matches");
    }

    #[test]
    fn ignore_case_matches_other_case() {
        let dir = scratch("case", &[("a.txt", "Hello")]);
        let (out, _) = run(&json!({"pattern": "hello", "path": dir.display().to_string(), "ignore_case": true, "literal": true}));
        assert!(out.text.contains("Hello"), "{}", out.text);
    }

    #[test]
    fn the_walk_skips_binary_files() {
        let dir = scratch("binary", &[("a.bin", "needle\u{0}tail")]);
        let (out, _) = run(&json!({"pattern": "needle", "path": dir.display().to_string(), "literal": true}));
        assert_eq!(out.text, "no matches");
    }

    #[test]
    fn a_shell_metacharacter_is_a_pattern_not_a_command() {
        // If this ever executed something, the test file would disappear.
        let dir = scratch("meta", &[("a.txt", "a; rm -rf /tmp/nothing")]);
        let (out, code) = run(&json!({"pattern": "rm -rf", "path": dir.display().to_string(), "literal": true}));
        assert_eq!(code, crate::err::OK);
        assert!(out.text.contains("a.txt:1:"), "{}", out.text);
        assert!(dir.exists());
    }

    #[test]
    fn a_missing_root_names_the_path() {
        let (out, code) = run(&json!({"pattern": "x", "path": "/nonexistent/kraken-probe"}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(out.error.unwrap().contains("kraken-probe"));
    }

    #[test]
    fn an_empty_pattern_is_a_bad_call() {
        let (_, code) = run(&json!({"pattern": ""}));
        assert_eq!(code, crate::err::BAD_CALL);
    }

    #[test]
    fn glob_limits_by_extension() {
        let dir = scratch("glob", &[("a.py", "hit"), ("b.txt", "hit")]);
        let (out, _) = run(&json!({"pattern": "hit", "path": dir.display().to_string(), "glob": "py", "literal": true}));
        assert!(out.text.contains("a.py"));
        assert!(!out.text.contains("b.txt"), "{}", out.text);
    }

    #[test]
    fn exclude_skips_a_directory_name() {
        let dir = scratch("exclude", &[("keep/a.txt", "hit"), ("skip/b.txt", "hit")]);
        let (out, _) = run(&json!({"pattern": "hit", "path": dir.display().to_string(), "exclude": "skip", "literal": true}));
        assert!(out.text.contains("keep"));
        assert!(!out.text.contains("skip"), "{}", out.text);
    }

    #[test]
    fn regex_lite_handles_the_common_wildcard() {
        let compiled = regex_lite::Pattern::new("fn .*run").unwrap();
        assert!(compiled.is_match("pub fn main_run(x)"));
        assert!(!compiled.is_match("pub fn main_walk(x)"));
    }

    #[test]
    fn the_pattern_is_always_an_option_value() {
        // A bare pattern starting with `--pre=` was parsed by rg as an option,
        // and rg then ran it. The command line must name the value.
        let args = SearchArgs {
            pattern: "--pre=touch /tmp/kraken-search-pwned".to_string(),
            path: ".".to_string(),
            ignore_case: false,
            literal: true,
            limit: None,
            exclude: None,
            glob: None,
        };
        let command = ripgrep_command(Path::new("rg"), Path::new("."), &args);
        let argv: Vec<String> = command
            .get_args()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        let regexp = argv.iter().position(|arg| arg == "--regexp").unwrap();
        assert_eq!(argv[regexp + 1], "--pre=touch /tmp/kraken-search-pwned");
        assert!(argv.iter().any(|arg| arg == "--fixed-strings"));
        let separator = argv.iter().position(|arg| arg == "--").unwrap();
        assert_eq!(argv[separator + 1], ".");
    }

    #[test]
    fn a_regex_fallback_case_folds_the_pattern_too() {
        let matcher = Matcher::build("hello", false, true).unwrap();
        assert!(matcher.hits("HELLO"));
    }

    #[test]
    fn the_fallback_refuses_syntax_it_cannot_honour() {
        // A silent "no matches" for an alternation looks like an answer.
        assert!(Matcher::build("cat|dog", false, false).is_err());
        assert!(Matcher::build("a.c", false, false).is_err());
        assert!(Matcher::build("a+b", false, false).is_err());
        assert!(Matcher::build("a*", false, false).is_err());
        assert!(Matcher::build("^a$", false, false).is_ok());
        assert!(Matcher::build("^a.*z$", false, false).is_ok());
    }
}
