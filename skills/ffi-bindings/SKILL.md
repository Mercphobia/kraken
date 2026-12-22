---
name: ffi-bindings
description: FFI: ctypes, cffi, pyo3, napi, JNI, bindgen
---

# FFI bindings

## Python -> C

- `ctypes`: `lib = CDLL("./lib.so")`; set `argtypes`/`restype`
  (`lib.f.argtypes = [c_int, c_char_p]`) for every function; keep
  buffers alive; `create_string_buffer`.
- `cffi`: `ffi.cdef("int add(int, int);")`, `ffi.dlopen`; verify()
  compiles a test stub -- catches ABI mismatches early.
- pyo3 (Rust): `#[pyfunction] fn add(a: i64, b: i64) -> i64`, `#[pymodule]`
  + `maturin develop`; GIL: `Python::with_gil`, `py.allow_threads` for
  long native work; returning `PyResult`.
- C extension via Cython or `setuptools.Extension` (`Python.h`,
  `PyModule_Create`).

## Node -> native

- N-API (`node-addon-api`): `Napi::Function` export, `napi` handles;
  `node-gyp` build. `ffi-napi` for quick calls.
- WASM as a portable alternative (wasm-dev skill).

## JVM / Android -> native

- JNI: `native` method, `Java_pkg_Class_method` symbol, `JNIEnv*`
  first arg; `javac -h` generates the header; `System.loadLibrary`.
- Android NDK: `CMakeLists.txt` + `externalNativeBuild`; `@JvmStatic`.

## ABI traps

- Calling conventions and struct layout: use `#[repr(C)]`/`#[repr(C,
  packed)]` or a shared header; `int` is 32-bit on both, `long` differs.
- Memory ownership: who frees? Document it; expose `free_*` functions.
- Errors: C return codes -> exceptions at the boundary; never let a
  native panic/unwind cross FFI (`catch_unwind`).

## Output

A binding that builds, a test calling native from the host, and the
ownership rule written at the top of the file.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
