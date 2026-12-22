---
name: lua-scripting
description: Lua: tables, metatables, closures, C embedding
---

# Lua

## Basics

- `local` for every variable; tables as arrays (`t[1]`) and maps
  (`t.key`); `#t` length; `ipairs`/`pairs` difference (array order vs
  all keys).
- Functions are values; closures capture upvalues; varargs `...`,
  `select("#", ...)`, `table.pack/unpack`.
- String formatting: `string.format("%d %s", n, s)`, `..` concat,
  `string.gsub` with a function.

## Metatables

- `setmetatable(t, {__index = other, __newindex = ..., __add = ...,
  __tostring = ..., __eq, __call})`; `__index` as a function enables
  lazy defaults; class pattern via `setmetatable({}, {__index = Base})`
  and `__index = Class` in the instance metatable.
- `__gc` for cleanup (5.4 `__close` + `<close>` to-be-closed vars).

## Embedding (C API)

- `luaL_newstate(); luaL_openlibs(L); luaL_dostring(L, code);`
  push args with `lua_push*`, call `lua_pcall(L, nargs, nres, 0)`;
  read with `lua_to*`; `luaL_register` for C functions.
- Sandbox: do not open `os`/`io`; a whitelist of globals is the safe
  path. `lua_sethook` for an instruction budget.

## Tools

- `luac -p file.lua` syntax check; `luacheck`; `lua -e` one-liners.

## Output

Script runs, metatable behavior demonstrated, embedding call works.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
