//! `kraken-tools`: dispatch one tool call and print exactly one JSON object.
//!
//! Usage:
//!   kraken-tools <tool> '<json arguments>'
//!   kraken-tools --version
//!
//! Exit codes are part of the contract (see err.rs).

mod contract;
mod contract_args;
mod err;
mod tool;

use serde_json::Value;

pub use contract_args::contract_args;

const TOOLS: &[&str] = &["read", "write", "edit", "search", "list", "shell"];

fn main() {
    let args: Vec<String> = std::env::args().collect();

    if args.len() == 2 && (args[1] == "--version" || args[1] == "-V") {
        println!("{}", version_line());
        return;
    }

    if args.len() < 3 {
        usage("expected: kraken-tools <tool> '<json arguments>'");
        std::process::exit(err::BAD_CALL);
    }

    let name = args[1].as_str();
    // Arguments arrive as a single argv entry; joining the rest means a shell
    // that split on spaces does not silently truncate the JSON.
    let raw_arguments = args[2..].join(" ");

    let parsed: Value = match serde_json::from_str(&raw_arguments) {
        Ok(value) => value,
        Err(error) => {
            usage(&format!("arguments are not JSON: {error}"));
            std::process::exit(err::BAD_CALL);
        }
    };
    if !parsed.is_object() {
        usage("arguments must be a JSON object");
        std::process::exit(err::BAD_CALL);
    }

    let (out, code) = match name {
        "read" => tool::read::run(&parsed),
        "write" => tool::write::run(&parsed),
        "list" => tool::list::run(&parsed),
        "shell" => tool::shell::run(&parsed),
        "edit" => tool::edit::run(&parsed),
        "search" => tool::search::run(&parsed),
        other => {
            usage(&format!(
                "unknown tool {other:?}; known tools: {}",
                TOOLS.join(", ")
            ));
            std::process::exit(err::BAD_CALL);
        }
    };
    let emitted = err::emit(&out, code);
    std::process::exit(emitted);
}

fn usage(message: &str) {
    // stderr, always: one JSON object on stdout is the contract.
    eprintln!("kraken-tools: {message}");
}

fn version_line() -> String {
    let target = option_env!("KRAKEN_TARGET").unwrap_or("unknown-target");
    let hash = option_env!("KRAKEN_BUILD_HASH").unwrap_or("no-hash");
    format!(
        "kraken-tools {} target={} build={}",
        env!("CARGO_PKG_VERSION"),
        target,
        hash
    )
}
