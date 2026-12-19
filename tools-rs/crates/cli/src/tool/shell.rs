//! `shell`: run one command through the user's shell, and nothing else.
//!
//! There is deliberately no inspection of the command text. `rm -rf /` and
//! `ls` take the same path through this file, because a scanner that reads the
//! command is a filter with a blacklist underneath it -- it blocks the harmless
//! spelling and misses the same act spelled with `find -delete`. What decides
//! whether a person is asked first is the declaration in Python (`risk`,
//! `reversible`), decided before this binary is spawned.
//!
//! The shell is named, not hidden. `sh -c` runs the command the same way a
//! terminal would, which is what makes shell syntax (pipes, globs, `&&`) work
//! at all -- and running the string without a shell would be a different
//! command than the one that was written.

use std::io::Read;
use std::process::{Command, Stdio};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::time::{Duration, Instant};

use serde::Deserialize;
use serde_json::Value;

use crate::contract::{truncate_middle, Out, DEFAULT_LIMIT};

/// A command that never returns must not hold the caller forever. The default
/// is generous because compiling and test suites are legitimate long calls.
const DEFAULT_TIMEOUT_S: u64 = 120;
/// Cap on what is read from each stream. Beyond this the process is killed:
/// reading forever is how a chatty command exhausts the caller's memory.
const STREAM_CEILING: usize = 8 * 1024 * 1024;

#[derive(Deserialize, Debug)]
pub struct ShellArgs {
    /// The command string. Not inspected, not trimmed, not rewritten.
    pub cmd: String,
    #[serde(default)]
    pub cwd: Option<String>,
    #[serde(default)]
    pub timeout_s: Option<u64>,
    /// Merged into the child environment. `None` means inherit.
    #[serde(default)]
    pub env: Option<std::collections::BTreeMap<String, String>>,
    #[serde(default)]
    pub limit: Option<usize>,
    /// Restrict output to one stream. Both by default, labelled.
    #[serde(default)]
    pub stream: Option<String>,
}

pub fn run(raw: &Value) -> (Out, i32) {
    let started = Instant::now();
    let externally_grouped = std::env::var_os("KRAKEN_TOOL_PROCESS_GROUP").is_some();
    let args: ShellArgs = match crate::contract_args(raw) {
        Ok(args) => args,
        Err(reason) => return (Out::err(reason, 0), crate::err::BAD_CALL),
    };
    if args.cmd.is_empty() {
        return (Out::err("cmd is required", 0), crate::err::BAD_CALL);
    }

    let shell = std::env::var("SHELL").unwrap_or_else(|_| "/bin/sh".to_string());
    let mut command = Command::new(&shell);
    command
        .arg("-c")
        .arg(&args.cmd)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env_remove("KRAKEN_TOOL_PROCESS_GROUP");

    if let Some(cwd) = &args.cwd {
        command.current_dir(cwd);
    }
    if let Some(env) = &args.env {
        for (key, value) in env {
            command.env(key, value);
        }
    }

    // The shell leads its own process group when invoked directly, so a timeout
    // can stop the whole tree. The engine already owns the outer group; making
    // another one here would hide the command from the engine's cancellation.
    #[cfg(unix)]
    if !externally_grouped {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }

    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(error) => {
            let reason = format!("cannot run {shell}: {error}");
            return (
                Out::err(reason, started.elapsed().as_millis()),
                crate::err::TOOL_FAILED,
            );
        }
    };

    // Both pipes are drained on their own thread. Reading them in sequence
    // deadlocks as soon as one fills its pipe buffer while we wait on the
    // other -- a command writing 64 KB to stderr would hang forever.
    let stdout = child.stdout.take().map(drain);
    let stderr = child.stderr.take().map(drain);

    let timeout = Duration::from_secs(args.timeout_s.unwrap_or(DEFAULT_TIMEOUT_S));
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) => {}
            Err(error) => {
                let reason = format!("cannot wait on child: {error}");
                return (
                    Out::err(reason, started.elapsed().as_millis()),
                    crate::err::TOOL_FAILED,
                );
            }
        }
        if started.elapsed() > timeout {
            let group = if externally_grouped { std::process::id() } else { child.id() };
            kill_group(group);
            let _ = child.kill();
            let _ = child.wait();
            break None;
        }
        std::thread::sleep(Duration::from_millis(10));
    };

    // The drain threads end when every writer closes the pipe. A descendant
    // that survived the kill could hold it open forever, so the wait for the
    // text is bounded too.
    let drain_grace = Duration::from_secs(2);
    let out_text = stdout.map(|pipe| collect(pipe, drain_grace)).unwrap_or_default();
    let err_text = stderr.map(|pipe| collect(pipe, drain_grace)).unwrap_or_default();

    let code = match &status {
        Some(status) => status.code().unwrap_or(-1),
        None => -1,
    };
    let timed_out = status.is_none();

    let body = match args.stream.as_deref() {
        Some("stdout") => out_text.clone(),
        Some("stderr") => err_text.clone(),
        // Labels, because after the fact "which stream said this" is the first
        // question, and reconstructing it from an unlabelled blob is guesswork.
        _ => match (out_text.is_empty(), err_text.is_empty()) {
            (true, true) => String::new(),
            (false, true) => out_text.clone(),
            (true, false) => format!("[stderr]\n{err_text}"),
            (false, false) => format!("{out_text}\n[stderr]\n{err_text}"),
        },
    };

    let limit = args.limit.unwrap_or(DEFAULT_LIMIT);
    let (text, truncated) = truncate_middle(&body, limit);
    let bytes = body.len();
    let elapsed = started.elapsed().as_millis();

    if timed_out {
        let reason = format!(
            "timed out after {}s and was killed (partial output above)",
            timeout.as_secs()
        );
        let mut out = Out::err(reason, elapsed);
        out.text = text;
        out.meta.bytes = bytes;
        out.meta.truncated = truncated;
        return (out, crate::err::TOOL_FAILED);
    }

    // A non-zero exit is a successful observation of a failing command: the
    // model needs the output and the code together, and folding it into an
    // error would throw away the output that explains it.
    let mut out = Out::ok(text, bytes, truncated, elapsed);
    if code != 0 {
        out.error = Some(format!("exit {code}"));
    }
    (out, crate::err::OK)
}

/// Read one stream to the ceiling on its own thread.
fn drain<R: Read + Send + 'static>(mut pipe: R) -> Receiver<String> {
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        let mut buffer = Vec::new();
        let mut chunk = [0u8; 8192];
        loop {
            match pipe.read(&mut chunk) {
                Ok(0) => break,
                Ok(read) => {
                    buffer.extend_from_slice(&chunk[..read]);
                    if buffer.len() >= STREAM_CEILING {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
        // Lossy on purpose: a command may emit bytes that are not UTF-8, and
        // refusing the whole result over one bad byte loses the call.
        let _ = sender.send(String::from_utf8_lossy(&buffer).into_owned());
    });
    receiver
}

fn collect(pipe: Receiver<String>, grace: Duration) -> String {
    match pipe.recv_timeout(grace) {
        Ok(text) => text,
        Err(RecvTimeoutError::Timeout) | Err(RecvTimeoutError::Disconnected) => String::new(),
    }
}

/// Kill the process group this call started, without a libc dependency.
#[cfg(unix)]
fn kill_group(pid: u32) {
    // Resolve the shell instead of assuming /bin/sh: a Termux image that keeps
    // its shell at /system/bin/sh would otherwise skip the kill silently, and
    // the call would return without having stopped the tree. `kill -s` avoids
    // the `-KILL` form some BusyBox builds reject; `pkill -P` is the fallback
    // for a shell with no job-control kill at all.
    for shell in ["/bin/sh", "/system/bin/sh"] {
        let status = Command::new(shell)
            .arg("-c")
            .arg("kill -s KILL -- -\"$1\" 2>/dev/null || pkill -KILL -P \"$1\" 2>/dev/null")
            .arg("sh")
            .arg(pid.to_string())
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
        if matches!(status, Ok(status) if status.success()) {
            return;
        }
    }
}

#[cfg(not(unix))]
fn kill_group(_pid: u32) {}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn echo_comes_back_verbatim() {
        let (out, code) = run(&json!({"cmd": "printf 'a b\\nc'"}));
        assert_eq!(code, crate::err::OK);
        assert!(out.ok);
        assert_eq!(out.text, "a b\nc");
    }

    #[test]
    fn shell_syntax_is_available() {
        let (out, _) = run(&json!({"cmd": "printf x | tr x y && printf z"}));
        assert_eq!(out.text, "yz");
    }

    #[test]
    fn a_failing_command_keeps_its_output_and_names_the_code() {
        let (out, code) = run(&json!({"cmd": "printf oops >&2; exit 3"}));
        assert_eq!(code, crate::err::OK);
        assert!(out.ok, "a non-zero exit is an observation, not a broken call");
        assert!(out.text.contains("oops"));
        assert_eq!(out.error.as_deref(), Some("exit 3"));
    }

    #[test]
    fn stderr_is_labelled_when_both_streams_speak() {
        let (out, _) = run(&json!({"cmd": "printf out; printf err >&2"}));
        assert!(out.text.contains("out"));
        assert!(out.text.contains("[stderr]"));
    }

    #[test]
    fn destructive_text_is_not_refused_here() {
        // The whole point: this binary never reads the command.
        for cmd in ["rm -rf /nonexistent-kraken-probe", "cat /etc/shadow || true"] {
            let (out, code) = run(&json!({ "cmd": cmd }));
            assert_ne!(code, crate::err::BAD_CALL, "{cmd} was treated as a bad call");
            assert!(!out.text.contains("refused"), "{cmd} was refused");
        }
    }

    #[test]
    fn a_timeout_kills_the_child_and_says_so() {
        let (out, code) = run(&json!({"cmd": "sleep 5", "timeout_s": 1}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(out.error.unwrap_or_default().contains("timed out"));
    }

    #[test]
    fn a_timeout_reaches_the_whole_process_group() {
        // The direct child is `sh`; `sleep` is its child and holds the pipe.
        // Killing only `sh` made this call wait for the full sleep.
        let started = Instant::now();
        let (_, code) = run(&json!({"cmd": "sleep 10 & wait", "timeout_s": 1}));
        assert_eq!(code, crate::err::TOOL_FAILED);
        assert!(
            started.elapsed() < Duration::from_secs(5),
            "timeout took {:?}",
            started.elapsed()
        );
    }

    #[test]
    fn cwd_is_honoured() {
        let dir = std::env::temp_dir();
        let (out, _) = run(&json!({"cmd": "pwd", "cwd": dir.display().to_string()}));
        assert!(out.text.contains(dir.file_name().unwrap().to_str().unwrap()));
    }

    #[test]
    fn an_empty_command_is_a_bad_call() {
        let (_, code) = run(&json!({"cmd": ""}));
        assert_eq!(code, crate::err::BAD_CALL);
    }
}
