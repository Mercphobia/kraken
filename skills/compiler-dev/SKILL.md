---
name: compiler-dev
description: Build a lexer, parser, AST, bytecode VM, codegen
---

# Compiler and interpreter engineering

## Pipeline (build it in this order)

1. Lexer: token stream with kind, text, line/col; handle whitespace,
   comments, strings with escapes, numbers.
2. Parser: recursive descent, one function per grammar rule; Pratt
   parsing for expressions with precedence table; error recovery (skip
   to the next statement).
3. AST: dataclasses/variants per node; a visitor or pattern match
   (`match node: case BinOp(left, op, right):`).
4. Resolver: scopes, variable bindings, one-pass name resolution
   (delete the environment lookup for locals).
5. Tree-walk evaluator first (correctness), then bytecode VM
   (`PushConst`, `LoadLocal`, `Add`, `Call`, `Jump`), then a compiler
   to a target (C, wasm, asm).

## Testing

- Golden files: input program -> expected stdout; run every test
  through the runner; error tests check the message and line.
- Fuzz the parser: random token streams must not panic (assert
  never-crash).

## Performance

- VM dispatch: `while (ip < len) switch (code[ip++]) { ... }` (or
  computed goto); locals in a flat array; stack machine with an
  operand stack; ref counted or traced strings.

## Output

A working pipeline: source -> tokens -> AST -> output, with tests.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
