---
name: sockets-networking
description: Sockets: BSD API, select/poll/epoll, HTTP from scratch
---

# Sockets and networking

## BSD socket API (the sequence)

```
socket(AF_INET, SOCK_STREAM, 0)
setsockopt(SO_REUSEADDR)
bind(ip, port); listen(backlog)
accept() -> conn fd; read/write; close
```

- Client: `socket`, `connect` (with a timeout via non-blocking +
  `select`), `send`/`recv` loop until 0.
- UDP: `SOCK_DGRAM`, `sendto`/`recvfrom`; handle ECONNREFUSED.
- `getaddrinfo` for both v4/v6 (do not hand-roll inet_pton only).

## Multiplexing

- `select` (fd < 1024, O(n)), `poll` (no limit, still O(n)),
  `epoll` (Linux): `epoll_create1`, `epoll_ctl(ADD, fd, EPOLLIN)`,
  `epoll_wait`; level vs edge-triggered (drain in a loop for ET).
- Loop pattern: accept -> set nonblocking -> add to epoll -> on read
  return 0 remove+close; write buffering with EPOLLOUT when partial.
- kqueue (BSD/macOS), io_uring (Linux, newer) for high perf.

## Protocol from scratch

- HTTP/1.1 request: `GET /path HTTP/1.1\r\nHost: x\r\nConnection:
  close\r\n\r\n`; response: status line, headers, `\r\n\r\n`, body;
  read exact Content-Length or chunked sizes.
- TLS: OpenSSL `SSL_CTX_new(TLS_client_method())`, `SSL_set_tlsext_
  host_name` (SNI), `SSL_connect`, then `SSL_read/write`.
- Timeouts: `SO_RCVTIMEO`/`SO_SNDTIMEO` or non-blocking + poll deadline.

## Output

A server answering with a real client request, and connection counts.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
