---
name: asm-x86-64
description: x86-64 asm: ABI, syscalls, NASM, shellcode, disasm
---

# x86-64 assembly

## Basics

- Toolchain: `nasm -f elf64 main.asm -o main.o && ld -o app main.o`
  (or `gcc -nostdlib main.o -o app`); `objdump -d -M intel app`.
- Registers: rax..r15, args rdi, rsi, rdx, rcx, r8, r9; return rax;
  callee-saved rbx, rbp, r12-r15; stack must be 16-byte aligned before
  a `call`.
- Linux syscalls: rax = number, args rdi/rsi/rdx/r10/r8/r9, `syscall`;
  read=0, write=1, open=2, close=3, mmap=9, execve=59, exit=60.
- Windows x64: args in rcx, rdx, r8, r9 + shadow space; syscall numbers
  differ per build.

## Patterns

- Hello: `mov eax,1; mov edi,1; lea rsi,[rel msg]; mov edx,len;
  syscall`.
- PIE-safe addressing: `lea rax,[rel label]`, `call [rel func@GOTPCREL]`.
- Shellcode: build with `-nostdlib`, extract `.text` (`objcopy -O binary
  -j .text`), avoid absolute addresses and null bytes; or use the
  jmp-call-pop trick for the string address.

## Reading disassembly

- `objdump -d -M intel`, `gdb` `x/20i $pc`; find the function prologue
  (`endbr64`/`push rbp; mov rbp,rsp`), the call targets (`call rax`),
  and loops (backward jump).
- Compare `-O0` vs `-O2` to spot an inlined/optimized check.

## Output

The asm file, the linked binary, and a working syscall trace.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
