---
name: gdb-lldb
description: gdb/lldb: breakpoints, watchpoints, scripting, core
---

# gdb and lldb

## gdb quick set

- `gdb -q ./app`, `set pagination off`, `set disassembly-flavor intel`;
  `run arg1`, `bt`, `frame 3`, `info args`, `info locals`, `p var`,
  `p *ptr`, `x/16bx addr`, `x/s addr`.
- Breakpoints: `b main`, `b file.c:42`, `b *0x401000`, `b func if x==5`;
  `commands` to auto-print; `tbreak` once; `watch var` / `rwatch` /
  `awatch`; `catch syscall openat`, `catch throw` (C++).
- Stepping: `n` (next), `s` (step), `fin`, `ni`/`si` (instruction);
  `until 50`.
- Threads: `info threads`, `thread N`, `thread apply all bt`.
- Memory: `find 0x..., 0x..., "pattern"`, `dump binary memory out.bin
  start end`.

## lldb

- `lldb ./app`, `b main`, `run`, `bt`, `frame select 2`, `var x`,
  `expr x+1`, `memory read -fx -s8 addr`, `watchpoint set variable x`,
  `process attach --name app`.

## Scripting and cores

- gdb Python: `python import gdb; gdb.parse_and_eval("x")` inside a
  `commands` block or `-x script.py`; `struct.unpack` on inferior
  memory for heap dumps (`inferior.read_memory`).
- Core: `ulimit -c unlimited`, `gdb ./app core`; `bt full`,
  `info registers` -- the crash address + faulting instruction.
- `pwndbg`/`gef`/`peda` for heap/ROP views: `heap`, `vis_heap_chunks`,
  `rop`, `vmmap`.

## Output

The breakpoint/command list that showed the bug, with the register
and memory evidence.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `list`.
- Done means the Output section above is filled from real command output, not
  summarised.
