// gatewayEngine: the Engine the TUI talks to when the launcher passes
// `kraken gateway` (Hermes shape: JSON-RPC requests + event notifications +
// server->client requests for blocking prompts).
//
// It translates gateway messages into the wire events the transcript
// reducer already understands, so the UI layer keeps one code path while
// the transport underneath follows the Hermes split (client <-> gateway).

import {
  GatewayClient,
  type GatewayOptions,
  type GatewayPayload,
  type GatewayTransport,
} from "./gateway.ts";
import type { WireEvent, WireRequest } from "./wire.ts";

export type EngineLike = {
  send: (request: WireRequest) => void;
  onEvent: (cb: (event: WireEvent) => void) => void;
  onClose: (cb: (code: number | null) => void) => void;
  onError: (cb: (error: Error) => void) => void;
  finish: () => void;
};

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function count(value: unknown): number {
  return typeof value === "number" ? value : 0;
}

function flag(value: unknown): boolean {
  return value === true;
}

function record(value: unknown): GatewayPayload {
  if (typeof value === "object" && value !== null && !Array.isArray(value)) {
    return value as GatewayPayload;
  }
  return {};
}

// Pure: one gateway notification (name, payload) -> the wire event the
// transcript reducer knows, or null for a notification this client ignores.
export function wireEventFromGateway(name: string, payload: GatewayPayload): WireEvent | null {
  switch (name) {
    case "session.info":
      return {
        t: "ready",
        version: text(payload.version),
        model: text(payload.model),
        session: text(payload.session),
        approval: text(payload.approval),
        isolation: text(payload.isolation),
        cwd: text(payload.cwd),
      };
    case "session.switched": {
      const cleared = payload.cleared;
      return {
        t: "session.switched",
        session: text(payload.session),
        ...(typeof payload.model === "string" ? { model: payload.model } : {}),
        ...(typeof cleared === "boolean" ? { cleared } : {}),
      };
    }
    case "message.start":
      return { t: "turn.start", turn: text(payload.turn), prompt: text(payload.prompt) };
    case "message.delta":
      return { t: "delta", turn: text(payload.turn), text: text(payload.text) };
    case "thinking.delta":
      return {
        t: "delta",
        turn: text(payload.turn),
        text: text(payload.text),
        channel: "reasoning",
      };
    case "tool.start":
      return {
        t: "tool.call",
        call_id: text(payload.call_id),
        name: text(payload.name),
        summary: text(payload.summary),
        risk: text(payload.risk),
      };
    case "tool.complete":
      return {
        t: "tool.result",
        call_id: text(payload.call_id),
        ok: flag(payload.ok),
        text: text(payload.text),
        ms: count(payload.ms),
      };
    case "message.complete": {
      const reason = payload.reason;
      return {
        t: "turn.end",
        turn: text(payload.turn),
        answer: text(payload.answer),
        ms: count(payload.ms),
        ...(typeof reason === "string" ? { reason } : {}),
      };
    }
    case "approval.request": {
      const diff = Array.isArray(payload.diff)
        ? payload.diff.filter((line): line is string => typeof line === "string")
        : [];
      const timeout = payload.timeout_s;
      return {
        t: "approval.request",
        call_id: text(payload.call_id),
        summary: text(payload.summary),
        reason: text(payload.reason),
        ...(diff.length > 0 ? { diff } : {}),
        ...(typeof timeout === "number" ? { timeout_s: timeout } : {}),
      };
    }
    case "error":
      return {
        t: "error",
        where: text(payload.where),
        message: text(payload.message),
        fatal: flag(payload.fatal),
        ...(typeof payload.detail === "string" ? { detail: payload.detail } : {}),
      };
    case "budget":
      return {
        t: "budget",
        kind: text(payload.kind),
        count: count(payload.count),
        limit: count(payload.limit),
        ...(typeof payload.remaining === "number" ? { remaining: payload.remaining } : {}),
      };
    case "taint":
      return {
        t: "taint",
        on: flag(payload.on),
        tool: text(payload.tool),
        call_id: text(payload.call_id),
      };
    case "slash.result":
      return {
        t: "slash.result",
        ok: flag(payload.ok),
        code: count(payload.code),
        stdout: text(payload.stdout),
        stderr: text(payload.stderr),
      };
    default:
      return null;
  }
}

export type GatewayClientFactory = (options: GatewayOptions) => GatewayTransport;

export function gatewayEngine(argv: string[], makeClient?: GatewayClientFactory): EngineLike {
  const eventCbs: Array<(event: WireEvent) => void> = [];
  const closeCbs: Array<(code: number | null) => void> = [];
  const errorCbs: Array<(error: Error) => void> = [];
  // approval call_id -> resolver of the server->client request waiting on it
  const approvalResolvers = new Map<string, (result: unknown) => void>();
  const emit = (event: WireEvent) => {
    for (const cb of eventCbs) cb(event);
  };
  const options: GatewayOptions = {
    onEvent: (name, payload) => {
      const event = wireEventFromGateway(name, payload);
      if (event !== null) emit(event);
    },
    onRequest: (_id, method, params) => {
      if (method !== "approval") {
        throw new Error(`gateway: unknown request ${method}`);
      }
      const callId = text(params.call_id);
      const event = wireEventFromGateway("approval.request", params);
      if (event === null) throw new Error("gateway: approval without a call id");
      return new Promise((resolve) => {
        approvalResolvers.set(callId, resolve);
        emit(event);
      });
    },
    onClose: (code) => {
      for (const cb of closeCbs) cb(code);
    },
    onError: (error) => {
      for (const cb of errorCbs) cb(error);
    },
  };
  const transport = makeClient !== undefined ? makeClient(options) : new GatewayClient(argv, options);
  return {
    send: (request) => {
      if (request.t === "prompt") {
        void transport.request("prompt.send", { text: request.text }).catch(() => {});
        return;
      }
      if (request.t === "slash") {
        void transport
          .request("slash.exec", { command: request.command, args: request.args })
          .then((result) => {
            const answer = record(result);
            emit({
              t: "slash.result",
              ok: flag(answer.ok),
              code: count(answer.code),
              stdout: text(answer.stdout),
              stderr: text(answer.stderr),
            });
          })
          .catch((error: unknown) => {
            emit({
              t: "slash.result",
              ok: false,
              code: 1,
              stdout: "",
              stderr: error instanceof Error ? error.message : "slash failed",
            });
          });
        return;
      }
      if (request.t === "approval") {
        const resolve = approvalResolvers.get(request.call_id);
        approvalResolvers.delete(request.call_id);
        if (resolve !== undefined) resolve({ intent: request.intent });
        return;
      }
      if (request.t === "cancel") {
        void transport.request("cancel").catch(() => {});
        return;
      }
      if (request.t === "shutdown") {
        void transport
          .request("shutdown")
          .catch(() => {})
          .finally(() => transport.close());
      }
    },
    onEvent: (cb) => {
      eventCbs.push(cb);
    },
    onClose: (cb) => {
      closeCbs.push(cb);
    },
    onError: (cb) => {
      errorCbs.push(cb);
    },
    finish: () => {
      transport.close();
    },
  };
}
