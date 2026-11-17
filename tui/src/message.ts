// Message rendering: wire events in, transcript lines out.
//
// Field names mirror kraken/wire.py exactly, because the wire is the
// contract both sides are tested against. The reducer is pure and total:
// every event the engine can send has a rendering, and streamed deltas
// accumulate in `streaming` until turn.end commits them as lines -- a
// half-finished answer is not yet history.

import type { Role } from "./themes.ts";

export type WireEvent =
  | { t: "ready"; version: string; model: string; session: string }
  | { t: "turn.start"; turn: string; prompt: string }
  | { t: "delta"; turn: string; text: string }
  | { t: "tool.call"; call_id: string; name: string; summary: string; risk: string }
  | { t: "tool.result"; call_id: string; ok: boolean; text: string; ms: number }
  | { t: "approval.request"; call_id: string; summary: string; reason: string }
  | { t: "turn.end"; turn: string; answer: string; ms: number }
  | { t: "error"; where: string; message: string; fatal: boolean }
  | { t: "budget"; kind: string; count: number; limit: number }
  | { t: "slash.result"; ok: boolean; code: number; stdout: string; stderr: string };

export type Line = { text: string; role: Role };

export type Transcript = { lines: Line[]; streaming: string };

export function createTranscript(): Transcript {
  return { lines: [], streaming: "" };
}

function pushLines(transcript: Transcript, text: string, role: Role): Line[] {
  if (text === "") return transcript.lines;
  return [...transcript.lines, ...text.split("\n").map((line) => ({ text: line, role }))];
}

export function applyEvent(transcript: Transcript, event: WireEvent): Transcript {
  switch (event.t) {
    case "ready":
      return {
        ...transcript,
        lines: pushLines(transcript, `${event.version} | ${event.model} | ${event.session}`, "dim"),
      };
    case "turn.start":
      return { ...transcript, lines: pushLines(transcript, `> ${event.prompt}`, "accent") };
    case "delta":
      return { ...transcript, streaming: transcript.streaming + event.text };
    case "turn.end": {
      // Prefer what actually streamed; the answer field is the fallback
      // for engines that never stream.
      const text = transcript.streaming !== "" ? transcript.streaming : event.answer;
      return { lines: pushLines(transcript, text, "text"), streaming: "" };
    }
    case "tool.call":
      return {
        ...transcript,
        lines: pushLines(transcript, `tool ${event.name}: ${event.summary}`, "dim"),
      };
    case "tool.result":
      return {
        ...transcript,
        lines: pushLines(transcript, event.text, event.ok ? "ok" : "error"),
      };
    case "approval.request":
      return {
        ...transcript,
        lines: pushLines(transcript, `approval needed: ${event.summary} (${event.reason})`, "accent"),
      };
    case "error":
      return {
        ...transcript,
        lines: pushLines(transcript, `error (${event.where}): ${event.message}`, "error"),
      };
    case "budget":
      return {
        ...transcript,
        lines: pushLines(transcript, `budget ${event.kind}: ${event.count}/${event.limit}`, "dim"),
      };
    case "slash.result": {
      const withOut = { ...transcript, lines: pushLines(transcript, event.stdout, "text") };
      return { ...withOut, lines: pushLines(withOut, event.stderr, "error") };
    }
  }
}
