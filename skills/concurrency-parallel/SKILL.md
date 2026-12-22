---
name: concurrency-parallel
description: Threads, atomics, locks, channels, async runtimes
---

# Concurrency and parallelism

## Pick the model

- CPU-bound: processes (multiprocessing) or threads without a GIL
  (C/C++/Rust/Go). IO-bound: threads/goroutines/asyncio event loop.
- Shared memory: atomic types + a lock for the invariant; message
  passing: a queue/channel (usually easier to get right).

## Primitive cheat sheet

- Mutex: protect the invariant, hold it briefly, never across IO if
  you can avoid it; lock ordering to prevent deadlock.
- RWLock: many readers / rare writers.
- Atomic: `std::atomic`, `sync/atomic`, `rust atomic`; CAS loop
  (`compare_exchange_weak`) for compound updates; `memory_order_relaxed`
  only when you can explain why, acquire/release for the handoff.
- One-shot init: `Once`/`sync.Once`; semaphore for bounded concurrency.
- Channels: buffered vs unbuffered; close means "no more sends"; select
  with a timeout/cancel arm; context cancellation propagates.

## Event loop / async

- Python asyncio: `asyncio.gather` for parallel tasks, `asyncio.
  TaskGroup` (3.11) for structured cancellation; never block the loop
  (run_in_executor for sync calls).
- Node: everything async; `Promise.all`/`allSettled`; avoid unhandled
  rejections (process exits).
- Go: goroutine + errgroup + context; `-race` in CI.

## Debugging concurrency

- Reproduce with stress: run the test 1000x, `-race`, TSAN; slow
  with a sleep injection to widen the window; log thread/task ids.
- Deadlock: dump stacks (SIGQUIT in Go, `py-spy dump`, `gdb
  thread apply all bt`).

## Output

The test proving safety (race detector clean), throughput numbers,
and no leaked goroutines/threads.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
