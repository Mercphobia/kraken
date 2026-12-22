---
name: rust-dev
description: Rust: cargo, crates, async, clippy, cross compile
---

# Rust

## Setup

```
cargo new app && cd app
cargo add serde serde_json anyhow reqwest tokio --features tokio/full
```

## Patterns

- Errors: `anyhow::Result` at the edge, `thiserror` in libraries; `?`
  everywhere; no `unwrap` outside tests.
- Borrow checker: `.clone()` to silence it is a smell; take `&str` /
  `&[T]` in signatures; `Cow` for maybe-owned strings.
- Async: `#[tokio::main]`, `tokio::spawn`, `tokio::select!`;
  `reqwest` + `serde` for HTTP/JSON.
- CLI: `clap` derive (`#[derive(Parser)]`); config from env.
- Shared state: `Arc<Mutex<T>>` or channels.

## Check and build

- `cargo check`, `cargo test`, `cargo clippy -- -D warnings`,
  `cargo fmt`.
- Release: `cargo build --release` (target/release/<name>); static with
  `cross build --target x86_64-unknown-linux-musl`.

## Output

`cargo test` + clippy clean; the binary runs.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
