// Message rendering: wire events in, transcript lines out.
//
// Field names mirror kraken/wire.py exactly, because the wire is the
// contract both sides are tested against. The reducer is pure and total:
// every event the engine can send has a rendering, and streamed deltas
// accumulate in `streaming` until turn.end commits them as lines -- a
// half-finished answer is not yet history.

import type { Role } from "./themes.ts";
import type { WireEvent } from "./wire.ts";

export type { WireEvent } from "./wire.ts";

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
    case "ready": {
      // The plain client has no status line, so the two modes the frame shows
      // on its status row (approval, isolation) ride on the ready line here.
      const marks: string[] = [];
      if (event.approval !== undefined && event.approval !== "") {
        marks.push(`approval: ${event.approval}`);
      }
      if (event.isolation !== undefined && event.isolation !== "") {
        marks.push(`isolation: ${event.isolation}`);
      }
      const base = `${event.version} | ${event.model} | ${event.session}`;
      const line = [base, ...marks].join(" | ");
      return { ...transcript, lines: pushLines(transcript, line, "dim") };
    }
    case "turn.start":
      // A new turn starts with an empty stream. Without this, a turn that died
      // halfway leaves its fragment in `streaming`, and the next turn's answer
      // is replaced by it.
      return {
        ...transcript,
        streaming: "",
        lines: pushLines(transcript, `> ${event.prompt}`, "accent"),
      };
    case "delta":
      return { ...transcript, streaming: transcript.streaming + event.text };
    case "turn.end": {
      // A turn that did not stop on its own did not finish its answer. Keeping
      // the streamed fragment would show a cancelled half-sentence as the
      // model's reply; the reason itself reaches the transcript as an event
      // from the engine (error/budget), so the text is dropped here.
      if (event.reason !== undefined && event.reason !== "stop") {
        return { ...transcript, streaming: "" };
      }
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
    case "error": {
      // `detail` is where the provider puts the fix (which variable is missing,
      // which URL refused). Dropping it left a fatal error as one vague line.
      const detail = event.detail ? ` [${event.detail}]` : "";
      return {
        ...transcript,
        lines: pushLines(transcript, `error (${event.where}): ${event.message}${detail}`, "error"),
      };
    }
    case "budget":
      return {
        ...transcript,
        lines: pushLines(transcript, `budget ${event.kind}: ${event.count}/${event.limit}`, "dim"),
      };
    case "taint": {
      // The status line shows the flag; the transcript keeps the reason it
      // flipped, so "why is this session tainted" is answerable.
      const text = event.on ? `taint: on via ${event.tool}` : "taint: off";
      return { ...transcript, lines: pushLines(transcript, text, "accent") };
    }
    case "slash.result": {
      const withOut = { ...transcript, lines: pushLines(transcript, event.stdout, "text") };
      return { ...withOut, lines: pushLines(withOut, event.stderr, "error") };
    }
  }
}
