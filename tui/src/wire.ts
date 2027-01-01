// Wire codec: NDJSON lines to typed events, requests to NDJSON lines.
//
// The shapes mirror the engine's wire module exactly -- field names and
// kinds are the contract both sides are tested against (docs/04-wire.md).
// Parsing validates: a line whose fields do not match its kind is refused
// as null, never guessed at, because a client that guesses at a malformed
// event renders a lie. Unknown kinds are likewise refused here; the state
// reducer has its own foreign-event rule for events that parse but are
// not the client's business.

export type WireEvent =
  | {
      t: "ready";
      version: string;
      model: string;
      session: string;
      approval?: string;
      isolation?: string;
      cwd?: string;
      thinking?: string;
      cost_input_per_m?: number;
      cost_output_per_m?: number;
    }
  | { t: "settings"; thinking: string }
  | { t: "session.switched"; session: string; model?: string; cleared?: boolean }
  | { t: "turn.start"; turn: string; prompt: string }
  | { t: "delta"; turn: string; text: string; channel?: string }
  | { t: "tool.call"; call_id: string; name: string; summary: string; risk: string }
  | { t: "tool.result"; call_id: string; ok: boolean; text: string; ms: number }
  | {
      t: "question.request";
      id: string;
      question: string;
      choices?: string[];
      secret?: boolean;
      timeout_s?: number;
    }
  | {
      t: "approval.request";
      call_id: string;
      summary: string;
      reason: string;
      path?: string;
      diff?: string[];
      timeout_s?: number;
    }
  | {
      t: "turn.end";
      turn: string;
      answer: string;
      ms: number;
      reason?: string;
      prompt_tokens?: number;
      completion_tokens?: number;
      cache_read_tokens?: number;
      cache_write_tokens?: number;
      tool_calls?: number;
    }
  | { t: "error"; where: string; message: string; detail?: string; fatal: boolean }
  | { t: "budget"; kind: string; count: number; limit: number; remaining?: number }
  | { t: "taint"; on: boolean; tool: string; call_id: string }
  | { t: "slash.result"; ok: boolean; code: number; stdout: string; stderr: string };

export type WireRequest =
  | { t: "prompt"; text: string; images?: string[] }
  | { t: "slash"; command: string; args: string }
  | { t: "approval"; intent: "approve" | "deny" | "session" | "always"; call_id: string }
  | { t: "question"; id: string; answer: string }
  | { t: "cancel" }
  | { t: "shutdown" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasStrings(obj: Record<string, unknown>, fields: string[]): boolean {
  return fields.every((field) => typeof obj[field] === "string");
}

function hasNumbers(obj: Record<string, unknown>, fields: string[]): boolean {
  return fields.every((field) => typeof obj[field] === "number");
}

// Fields an older engine may not send: absent is fine, a wrong type is not.
function optionalStrings(obj: Record<string, unknown>, fields: string[]): boolean {
  return fields.every((field) => obj[field] === undefined || typeof obj[field] === "string");
}

export function parseEvent(line: string): WireEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(line);
  } catch {
    return null;
  }
  if (!isRecord(parsed) || typeof parsed.t !== "string") return null;
  switch (parsed.t) {
    case "ready":
      return hasStrings(parsed, ["version", "model", "session"]) &&
        optionalStrings(parsed, ["approval", "isolation", "cwd", "thinking"])
        ? (parsed as WireEvent)
        : null;
    case "settings":
      return hasStrings(parsed, ["thinking"]) ? (parsed as WireEvent) : null;
    case "session.switched":
      return hasStrings(parsed, ["session"]) &&
        optionalStrings(parsed, ["model"]) &&
        (parsed.cleared === undefined || typeof parsed.cleared === "boolean")
        ? (parsed as WireEvent)
        : null;
    case "turn.start":
      return hasStrings(parsed, ["turn", "prompt"]) ? (parsed as WireEvent) : null;
    case "delta":
      return hasStrings(parsed, ["turn", "text"]) && optionalStrings(parsed, ["channel"])
        ? (parsed as WireEvent)
        : null;
    case "tool.call":
      return hasStrings(parsed, ["call_id", "name", "summary", "risk"]) ? (parsed as WireEvent) : null;
    case "tool.result":
      return hasStrings(parsed, ["call_id", "text"]) &&
        typeof parsed.ok === "boolean" &&
        hasNumbers(parsed, ["ms"])
        ? (parsed as WireEvent)
        : null;
    case "question.request": {
      if (!hasStrings(parsed, ["id", "question"])) return null;
      const choices = parsed.choices;
      if (
        choices !== undefined &&
        !(Array.isArray(choices) && choices.every((item) => typeof item === "string"))
      ) {
        return null;
      }
      if (parsed.secret !== undefined && typeof parsed.secret !== "boolean") return null;
      if (parsed.timeout_s !== undefined && typeof parsed.timeout_s !== "number") return null;
      return parsed as WireEvent;
    }
    case "approval.request": {
      if (!hasStrings(parsed, ["call_id", "summary", "reason"])) return null;
      const diff = parsed.diff;
      if (diff !== undefined && !(Array.isArray(diff) && diff.every((line) => typeof line === "string"))) {
        return null;
      }
      if (parsed.timeout_s !== undefined && typeof parsed.timeout_s !== "number") return null;
      return parsed as WireEvent;
    }
    case "turn.end":
      return hasStrings(parsed, ["turn", "answer"]) &&
        hasNumbers(parsed, ["ms"]) &&
        (parsed.reason === undefined || typeof parsed.reason === "string")
        ? (parsed as WireEvent)
        : null;
    case "error":
      return hasStrings(parsed, ["where", "message"]) && typeof parsed.fatal === "boolean"
        ? (parsed as WireEvent)
        : null;
    case "budget":
      return hasStrings(parsed, ["kind"]) &&
        hasNumbers(parsed, ["count", "limit"]) &&
        (parsed.remaining === undefined || typeof parsed.remaining === "number")
        ? (parsed as WireEvent)
        : null;
    case "taint":
      return typeof parsed.on === "boolean" && hasStrings(parsed, ["tool", "call_id"])
        ? (parsed as WireEvent)
        : null;
    case "slash.result":
      return hasStrings(parsed, ["stdout", "stderr"]) &&
        typeof parsed.ok === "boolean" &&
        hasNumbers(parsed, ["code"])
        ? (parsed as WireEvent)
        : null;
    default:
      return null;
  }
}

export function serializeRequest(request: WireRequest): string {
  return JSON.stringify(request);
}
