---
name: cpp-modern
description: C++20: CMake, RAII, smart pointers, STL, gdb
---

# Modern C++

## Build

```cmake
cmake_minimum_required(VERSION 3.20)
project(app CXX)
set(CMAKE_CXX_STANDARD 20)
add_executable(app src/main.cpp src/util.cpp)
target_compile_options(app PRIVATE -Wall -Wextra -Werror)
```

`cmake -B build -DCMAKE_BUILD_TYPE=Debug && cmake --build build -j`;
release `-DCMAKE_BUILD_TYPE=Release`; tests via `enable_testing()`.

## Ownership and types

- `std::unique_ptr<T>` for owning, `T*`/`T&` for borrowing,
  `shared_ptr` only for real shared lifetime (avoid cycles with `weak_ptr`).
- `std::vector`, `std::string_view` for read-only string params,
  `std::optional` for maybe-value, `std::variant` for alternatives,
  `std::span` for array views.
- Rule of zero: rely on value semantics; when you write a destructor,
  think copy/move (rule of five).
- `const` everywhere it holds; `auto` for iterator types, explicit for
  conversions (`static_cast`).
- Errors: exceptions at the boundary or `std::expected`-style results.

## Tools

- Sanitizers: `-fsanitize=address,undefined`; `clang-tidy`; `clang-format`.
- gdb: `p *ptr`, `bt full`, `info locals`, `frame N`.
- `std::thread`, `std::mutex`, `std::atomic`; `std::jthread` for join
  on scope exit.

## Output

CMake build clean, tests pass, sanitizer run clean.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
