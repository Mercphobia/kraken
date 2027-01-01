// GatewayClient: the JSON-RPC client for the TUI gateway (Hermes shape).
//
// The client sends requests with ids (`{id, method, params}`), resolves on
// the matching `{id, result | error}` frame, receives notifications as
// `{event, payload}`, and answers server->client requests (approval) with a
// `{id, result}` frame of its own. One child process, one stdin/stdout pipe.

import { spawn, type ChildProcessByStdio } from "node:child_process";
import type { Readable, Writable } from "node:stream";
import { createInterface } from "node:readline";

export type GatewayPayload = Record<string, unknown>;

export type GatewayRequestHandler = (
  id: string,
  method: string,
  params: GatewayPayload,
) => Promise<unknown> | unknown;

export type GatewayOptions = {
  // `seq` is the gateway's notification sequence (0 when the frame had none).
  onEvent: (name: string, payload: GatewayPayload, seq: number) => void;
  onRequest: GatewayRequestHandler;
  onClose: (code: number | null) => void;
  onError: (error: Error) => void;
};

export type GatewayTransport = {
  request: (method: string, params?: GatewayPayload) => Promise<unknown>;
  close: () => void;
  seq?: () => number;
};

function record(value: unknown): GatewayPayload {
  if (typeof value === "object" && value !== null && !Array.isArray(value)) {
    return value as GatewayPayload;
  }
  return {};
}

export class GatewayClient implements GatewayTransport {
  private nextId = 0;
  private dead = false;
  private lastSeq = 0;
  private readonly pending = new Map<
    string,
    { resolve: (value: unknown) => void; reject: (error: Error) => void }
  >();
  private readonly child: ChildProcessByStdio<Writable, Readable, null>;
  private readonly options: GatewayOptions;

  constructor(argv: string[], options: GatewayOptions) {
    const [command, ...args] = argv;
    this.options = options;
    this.child = spawn(command, args, { stdio: ["pipe", "pipe", "inherit"] });
    const lines = createInterface({ input: this.child.stdout });
    lines.on("line", (line) => this.handleLine(line));
    this.child.on("error", (error) => {
      this.dead = true;
      options.onError(error);
    });
    this.child.on("close", (code) => {
      this.dead = true;
      for (const waiter of this.pending.values()) waiter.reject(new Error("gateway closed"));
      this.pending.clear();
      options.onClose(code);
    });
    // EPIPE after the gateway died is the same fact as `close`; swallowing it
    // keeps a write race from crashing the client before it can clean up.
    this.child.stdin.on("error", () => {});
  }

  request(method: string, params: GatewayPayload = {}): Promise<unknown> {
    if (this.dead || !this.child.stdin.writable) {
      return Promise.reject(new Error("gateway is closed"));
    }
    this.nextId += 1;
    const id = `c${this.nextId}`;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.write({ id, method, params });
    });
  }

  seq(): number {
    return this.lastSeq;
  }

  close(): void {
    try {
      this.child.stdin.end();
    } catch {
      // Already closed: ending the pipe twice is not an error we act on.
    }
  }

  private write(message: Record<string, unknown>): void {
    if (!this.child.stdin.writable) return;
    this.child.stdin.write(JSON.stringify(message) + "\n");
  }

  private handleLine(line: string): void {
    let parsed: unknown;
    try {
      parsed = JSON.parse(line);
    } catch {
      return;
    }
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return;
    const message = parsed as Record<string, unknown>;
    if (typeof message.event === "string") {
      const seq = typeof message.seq === "number" ? message.seq : 0;
      if (seq > this.lastSeq) this.lastSeq = seq;
      this.options.onEvent(message.event, record(message.payload), seq);
      return;
    }
    if (typeof message.method === "string") {
      // server -> client request: the answer goes back with the same id
      const id = String(message.id ?? "");
      const params = record(message.params);
      Promise.resolve()
        .then(() => this.options.onRequest(id, message.method as string, params))
        .then((result) => this.write({ id: message.id ?? null, result: result ?? null }))
        .catch((error: unknown) => {
          this.write({
            id: message.id ?? null,
            error: { code: -32603, message: error instanceof Error ? error.message : String(error) },
          });
        });
      return;
    }
    if (!("id" in message)) return;
    const id = String(message.id);
    const waiter = this.pending.get(id);
    if (waiter === undefined) return;
    this.pending.delete(id);
    const error = message.error;
    if (typeof error === "object" && error !== null) {
      const detail = record(error);
      waiter.reject(new Error(typeof detail.message === "string" ? detail.message : "gateway error"));
      return;
    }
    waiter.resolve(message.result);
  }
}
