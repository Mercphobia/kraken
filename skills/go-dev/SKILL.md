---
name: go-dev
description: Go: modules, concurrency, tests, cross build
---

# Go

## Setup

```
mkdir app && cd app && go mod init example.com/app
go get github.com/...   # dependency
```

`go mod tidy` after edits; `go 1.22` in go.mod.

## Patterns

- Errors: `return fmt.Errorf("read: %w", err)`; `errors.Is`/`As`;
  handle every error.
- HTTP: Go 1.22 mux `mux.HandleFunc("GET /items", ...)`; JSON with
  `json.NewEncoder(w).Encode(v)`; `http.MaxBytesReader` on bodies.
- Concurrency: `context.Context` first arg; `errgroup`; close channels
  from the sender; `-race` in tests.
- JSON tags `json:"name"`; validate at the boundary.

## Test and build

- `go test ./... -race -cover`; table tests with `t.Run`.
- `go vet ./...`; `gofmt -w .`; `golangci-lint run`.
- Cross build: `GOOS=linux GOARCH=amd64 go build -o app ./cmd/app`
  with `-ldflags "-s -w"`.

## Output

Binary runs, `go test` green, race detector clean.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
