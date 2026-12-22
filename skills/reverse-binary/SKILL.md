---
name: reverse-binary
description: Understand a binary: Ghidra, r2, gdb, strings workflow
---

# Reverse engineering a binary

## First pass (minutes)

- `file`, `checksec`, `strings -n 5 | less` (format strings, paths,
  error messages), `rabin2 -I -z bin | head`.
- `strace -f ./bin` (syscalls) and `ltrace` (lib calls). Half the logic is
  visible from I/O alone.

## Static

- Ghidra headless: `analyzeHeadless /tmp/ghidra proj -import bin
  -postScript dump.py`; read the decompiler output of main and callees.
- Radare2: `r2 -A bin`, `afl`, `pdf @ main`, `axt` for xrefs to the
  interesting function, `px`/`pd` per function.
- Locate the check: find strings the failure path prints and xref them.

## Dynamic

- `gdb bin`: `set disassembly-flavor intel`, `b main`, `ni`, `x/20i $pc`,
  `info registers`, `x/s $rdi`.
- Break at compare instructions, inspect operands, skip a check with
  `set $eax=1` during analysis.
- Frida for native hooks when gdb stalls:
  `Interceptor.attach(ptr, {onEnter})`.

## Output

The call graph of decision points and the input that passes them.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
