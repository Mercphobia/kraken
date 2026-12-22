---
name: docker-dev
description: Dockerfile multi-stage, compose for dev, cache
---

# Docker for development

## Dockerfile (multi-stage)

```
FROM python:3.12-slim AS builder
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && pip wheel --no-deps -w /wheels .

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl
USER 10001
ENTRYPOINT ["python","-m","pkg"]
```

- Copy dependency files first so layers cache; copy source last.
- `USER` non-root; `-slim`/`-alpine` base; no secrets in the image.

## Compose for dev

```
services:
  api:
    build: .
    volumes: [".:/app"]
    ports: ["8000:8000"]
    env_file: .env
    depends_on: [db]
  db:
    image: postgres:16
    environment: { POSTGRES_PASSWORD: dev }
    volumes: ["pgdata:/var/lib/postgresql/data"]
volumes: { pgdata: }
```

- `docker compose up --build`; logs `docker compose logs -f api`;
  `docker compose exec api sh`.
- Use `compose watch` or a dev server with reload for live edits.

## Output

Image builds, container runs as the app user, and the stack is up.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
