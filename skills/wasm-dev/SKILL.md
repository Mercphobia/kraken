---
name: wasm-dev
description: WebAssembly: WAT, wasmtime, bindgen, memory, ABI
---

# WebAssembly

## Toolchain

- `wat2wasm add.wat -o add.wasm`, `wasm-objdump -d add.wasm`,
  `wasmtime add.wasm`, `wasm2wat`.
- Rust: `cargo build --target wasm32-wasi` (or `wasm32-unknown-unknown`
  + `wasm-bindgen` for the browser); `wasmtime` runs the wasi module.
- C: `clang --target=wasm32 -nostdlib -Wl,--no-entry -Wl,--export-all
  -o app.wasm app.c`.

## WAT basics

```wat
(module
  (func $add (param $a i32) (param $b i32) (result i32)
    local.get $a
    local.get $b
    i32.add)
  (export "add" (func $add))
  (memory (export "memory") 1)
)
```

- ABI: numeric params/returns are direct; strings/structs through linear
  memory pointers + lengths (write at an offset, pass ptr/len).
- `memory.grow`, `data` segments for initial bytes; bounds check on
  every load/store (trap otherwise).
- JS host: `WebAssembly.instantiateStreaming(fetch("app.wasm"),
  imports)` -> `instance.exports.add(1,2)`.

## Security notes

- Sandboxed by default: no syscalls except through imports/WASI; watch
  for host functions that trust lengths (the classic wasm escape is a
  host bug: missing bounds check on a copied buffer).
- `wasm-objdump -x` to list imports/exports; `wasmtime --invoke`.

## Output

Module builds, runs its export, and a test vector passes.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `write`, `list`, `fetch`, `browser`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
