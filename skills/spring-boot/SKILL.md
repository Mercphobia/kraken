---
name: spring-boot
description: Spring Boot: gradle, JPA, actuator, tests, jar
---

# Spring Boot

## Scaffold

- `curl https://start.spring.io/starter.zip -d
  dependencies=web,data-jpa,postgresql,actuator -o app.zip` (or Gradle
  init). Java 17+.

## Structure

```
src/main/java/com/x/App.java          @SpringBootApplication
  web/Controller                      @RestController /v1/...
  service/Service                     @Service @Transactional
  repo/Repository                     extends JpaRepository<Entity, Long>
  model/Entity                        @Entity @Id @GeneratedValue
src/main/resources/application.yml
```

## Patterns

- Records as DTOs + `@Valid @NotBlank`; map entity <-> DTO in the
  service; never serialize entities.
- `@RestControllerAdvice` + `@ExceptionHandler` for a JSON error shape.
- Config from env: `spring.datasource.url=${DATABASE_URL:...}`; profiles
  for prod. Expose only `/actuator/health`.
- N+1: use `@EntityGraph` or a fetch join.

## Test and build

- `@WebMvcTest` slices with MockMvc; `@SpringBootTest` +
  Testcontainers for Postgres.
- `./gradlew test build bootRun`; fat jar at
  `build/libs/app.jar`; run `java -jar app.jar`.

## Output

Endpoint responding, tests green, jar runs with env config.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
