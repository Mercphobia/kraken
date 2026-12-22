---
name: zig-dev
description: Zig: build.zig, comptime, C interop, cross compile
---

# Zig

## Setup

```
zig init
zig build run
zig test src/main.zig
```

- `build.zig`: `b.addExecutable(.{ .name = "app", .root_source_file =
  b.path("src/main.zig"), .target = target, .optimize = optimize })`;
  `b.installArtifact(exe)`.
- Cross compile is the killer feature: `zig build -Dtarget=x86_64-linux-musl
  -Doptimize=ReleaseSafe`; `zig cc` as a C compiler for any target.

## Language patterns

- Error handling: `const x = foo() catch |err| { log.err(...); return err; };`
  / `try foo()`; `error{OutOfMemory}` sets; `errdefer` for cleanup.
- `defer` / `errdefer`; `@memcpy`, `@memset`; `std.ArrayListUnmanaged`.
- Comptime: `fn max(comptime T: type, a: T, b: T) T`; `inline for`
  over tuples; `@typeInfo` for reflection.
- C interop: `@cImport({ @cInclude("stdio.h"); })`; `export fn` to be
  called from C; link with `exe.linkLibC()`, `exe.linkSystemLibrary("ssl")`.
- Memory: `std.heap.GeneralPurposeAllocator` in debug, `std.heap.c_allocator`
  with libc; check for leaks (`std.testing.allocator` in tests).

## Output

`zig build` clean, `zig test` green, cross-target binary runs.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
