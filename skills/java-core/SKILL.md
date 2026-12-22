---
name: java-core
description: Java: JVM, Maven/Gradle, collections, streams, JUnit
---

# Core Java

## Setup

- Maven: `pom.xml` with `<maven.compiler.release>21</maven.compiler.release>`,
  dependencies, `mvn test`, `mvn package` (fat jar with
  `maven-shade-plugin`).
- Gradle (Kotlin DSL) for new projects: `plugins { java;
  application }`, `application { mainClass = "App" }`, `./gradlew run`.

## Language essentials

- `var` for locals; records for DTOs (`record User(String name, int
  age) {}`); sealed interfaces + pattern `switch` (21).
- Collections: `List.of`, `Map.of`, `ArrayList`/`HashMap`; `Map.
  computeIfAbsent`; `Comparator.comparing(...).thenComparing(...)`.
- Streams: `filter/map/collect(toList())`, `flatMap`, `groupingBy`,
  `reduce`; avoid side effects in map; `Optional` for absence at API
  boundaries.
- Exceptions: checked for recoverable, unchecked for bugs; try-with-
  resources; never swallow (`catch (Exception e) {}`).
- Concurrency: `ExecutorService` + `Future`, `CompletableFuture`,
  virtual threads (`Executors.newVirtualThreadPerTaskExecutor()`).

## Test

- JUnit 5: `@Test`, `@ParameterizedTest`, `assertThrows`;
  AssertJ for fluent asserts; Mockito for collaborators.

## Debug

- `jstack <pid>` (thread dump), `jcmd <pid> GC.heap_info`,
  `jmap -histo <pid>`; JVM flags `-Xmx`, `-XX:+HeapDumpOnOutOfMemoryError`.

## Output

`mvn test` green, the jar runs, and one real request/command works.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
