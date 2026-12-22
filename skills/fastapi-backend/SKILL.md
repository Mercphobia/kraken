---
name: fastapi-backend
description: FastAPI: pydantic models, routers, OpenAPI, tests
---

# FastAPI backend

## Layout

```
app/main.py        app = FastAPI(title="api")
app/routers/users.py
app/models.py      pydantic BaseModel
app/db.py          engine + session
tests/
```

## Essential code

```python
from fastapi import FastAPI, Depends, HTTPException, Query
from pydantic import BaseModel

class ItemIn(BaseModel):
    name: str
    qty: int

@app.post("/items", status_code=201)
def create(item: ItemIn):
    ...
```

- `Depends` for the db session; `lifespan` for startup/shutdown.
- Errors: `HTTPException(404, "not found")`; one handler for validation.
- Pagination: `limit: int = Query(20, le=100), offset: int = 0` ->
  `{"items": [...], "total": n}`.

## Run and test

- `uvicorn app.main:app --reload --port 8000`; docs at `/docs`.
- `TestClient(app)` + `httpx`; override `Depends` for a test db; assert
  status and body keys.
- Install: `pip install "fastapi[standard]"`.

## Production

- `uvicorn app.main:app --host 0.0.0.0 --workers 4` behind caddy/nginx
  with `--proxy-headers`.

## Output

`/docs` reachable, tests green, one request logged with its status.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
