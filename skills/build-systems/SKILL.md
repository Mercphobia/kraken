---
name: build-systems
description: Make, CMake, Ninja, Meson, Bazel: fast correct builds
---

# Build systems

## Make

- Targets are files; `.PHONY` for commands; prerequisites on the right;
  `$@` target, `$<` first prereq, `$^` all; `-MMD -MP` + `-include
  $(DEPS)` for header deps; `make -j$(nproc)`.
- Pattern rule: `%.o: %.c` recipes with `$(CC) $(CFLAGS) -c -o $@ $<`.
- Silent by default: prefix with `@`; `V=1` verbose convention.

## CMake

- Out-of-source: `cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release`;
  `cmake --build build`; `ctest --test-dir build --output-on-failure`.
- `target_link_libraries(app PRIVATE fmt::fmt)`; `find_package(fmt
  REQUIRED)`; `target_include_directories` with `PUBLIC`/`PRIVATE`.
- Presets (`CMakePresets.json`) for repeatable configs.

## Meson / Bazel

- Meson: `meson setup build && meson compile -C build && meson test
  -C build`; `meson.build` with `executable('app', 'main.c')`.
- Bazel: `BUILD` `cc_binary(name="app", srcs=[...], deps=[...])`;
  `bazel build //:app`; hermetic, remote cache; steep learning curve.

## Debugging a build

- Wrong thing compiling: `make -n` / `ninja -t deps`; stale: clean the
  build dir; `cmake --build build --verbose` shows the exact command.
- Reproduce the compiler error in a one-line `cc` call before editing
  flags; check the standard flag (`-std=c++20` not `-std=c++2a`).

## Output

A clean build from scratch in one command, tests run via the build
tool, and the compile time noted.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
