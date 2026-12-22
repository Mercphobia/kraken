---
name: perf-profiling
description: Profile CPU and memory: py-spy, perf, flame graphs
---

# Performance profiling

## Measure first

- Wall time with a benchmark: `hyperfine "cmd"`, or in Python
  `time.perf_counter()` around the loop; record before numbers.
- Find the hot path with a profiler, never by reading code:
  - Python: `py-spy top --pid <pid>` / `py-spy record -o prof.svg -- python
    app.py`; deterministic: `cProfile -s cumtime`; memory:
    `tracemalloc` or `memray run`.
  - Native/Linux: `perf record -g -- ./bin`, `perf report`; flame graph
    with `flamegraph.pl` or `speedscope`.
  - Node: `node --prof` + `--prof-process`, or `clinic flame`.
  - Go: `pprof` (`net/http/pprof`), `go test -bench . -cpuprofile`.
- DB: `EXPLAIN (ANALYZE, BUFFERS)` (see sql-schema); app spans with
  OpenTelemetry when the bottleneck is between services.

## Common wins

- N+1 queries -> batch/join; repeated parsing -> cache/lru_cache;
  sync I/O in a hot loop -> batch or async; allocation in a tight loop ->
  reuse buffers; `O(n^2)` membership -> set.

## Prove the change

- Re-run the same benchmark and profiler: time down, same output; add
  the benchmark as a test (`pytest-benchmark`, `criterion` in Rust).

## Output

Before/after numbers, the hot function, and the one change that moved it.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
