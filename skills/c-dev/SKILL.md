---
name: c-dev
description: C: gcc/clang, make, pointers, valgrind, sanitizers
---

# C

## Build

```
cc -std=c17 -Wall -Wextra -Werror -O2 -g main.c -o app
```

- Makefile: `app: main.o util.o` / `cc $(CFLAGS) -o $@ $^`;
  `CFLAGS = -std=c17 -Wall -Wextra -Werror -g -O2 -MMD -MP`.
- Sanitizers: `-fsanitize=address,undefined -fno-omit-frame-pointer`
  for the test build; valgrind when sanitizers are not available.
- Header guard `#ifndef X_H` / `#pragma once`; declarations in the
  header, definitions in the .c.

## Memory rules

- `malloc` result checked; free in the reverse order of allocation;
  never free a pointer that was not returned by allocator (except NULL).
- Strings: `strlen`/`strnlen`; prefer `snprintf` over `sprintf`;
  `strdup` result freed.
- `sizeof` array: only when the array is in scope (`sizeof(a)/sizeof(a[0])`);
  pass a length next to a pointer.
- Off-by-one: loop `< n` when allocating `n`; `calloc` zeroes.
- Valgrind: `valgrind --leak-check=full --error-exitcode=1 ./app`.

## Debug

- `gdb ./app`, `run`, `bt`, `p var`, `x/8wx ptr`, `watch var`.
- `-fsanitize=address` prints the stack for the exact overflow.

## Output

Clean compile with warnings as errors, sanitizer run clean, tests pass.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
