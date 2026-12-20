// Message rendering: wire events in, transcript lines out.
//
// Field names mirror kraken/wire.py exactly, because the wire is the
// contract both sides are tested against. The reducer is pure and total:
// every event the engine can send has a rendering, and streamed deltas
// accumulate in `streaming` until turn.end commits them as lines -- a
// half-finished answer is not yet history.

import type { Role } from "./themes.ts";
import type { Glyphs } from "./glyphs.ts";
import { ASCII_GLYPHS } from "./glyphs.ts";
import type { WireEvent } from "./wire.ts";

export type { WireEvent } from "./wire.ts";

// `band` draws the line on a full-width tinted row (a user prompt, a tool
// call/result): the block is the marker, so no ">" prefix is needed.
export type Line = { text: string; role: Role; band?: boolean };

export type Transcript = { lines: Line[]; streaming: string };

export function createTranscript(): Transcript {
  return { lines: [], streaming: "" };
}

export function pushLines(transcript: Transcript, text: string, role: Role, band = false): Line[] {
  if (text === "") return transcript.lines;
  return [
    ...transcript.lines,
    ...text
      .split("\n")
      .map((line) => (band ? { text: line, role, band: true } : { text: line, role })),
  ];
}

// The engine's summary already starts with the tool name ("read: {...}"); a
// test's shorter summary ("read a.txt") gets the name kept in front, so the
// line always says which tool ran.
function toolLine(name: string, summary: string): string {
  if (summary.startsWith(`${name}:`) || summary.startsWith(`${name} `)) return summary;
  return `${name}: ${summary}`;
}

export function applyEvent(
  transcript: Transcript, event: WireEvent, glyphs: Glyphs = ASCII_GLYPHS
): Transcript {
  switch (event.t) {
    case "ready": {
      // A startup block instead of one line: version, the keys that matter
      // first, then the loaded facts in bracketed sections (the shape a Pi
      // session opens with). Plain mode has no footer, so approval and
      // isolation ride in the Harness section for both clients.
      const lines: Line[] = [
        ...glyphs.logo.map((text) => ({ text, role: "logo" as const })),
        { text: `kraken v${event.version}`, role: "title" },
        { text: "escape interrupt | ctrl+c clear/exit | / commands | ctrl+p keys", role: "dim" },
        { text: "", role: "dim" },
        { text: "[Session]", role: "section" },
        { text: `  ${event.session}`, role: "dim" },
        { text: "[Model]", role: "section" },
        { text: `  ${event.model}`, role: "dim" },
      ];
      const harness: string[] = [];
      if (event.approval !== undefined && event.approval !== "") {
        harness.push(`approval: ${event.approval}`);
      }
      if (event.isolation !== undefined && event.isolation !== "") {
        harness.push(`isolation: ${event.isolation}`);
      }
      if (harness.length > 0) {
        lines.push({ text: "[Harness]", role: "section" });
        lines.push({ text: `  ${harness.join(" | ")}`, role: "dim" });
      }
      return { ...transcript, lines: [...transcript.lines, ...lines] };
    }
    case "turn.start":
      // A new turn starts with an empty stream. Without this, a turn that died
      // halfway leaves its fragment in `streaming`, and the next turn's answer
      // is replaced by it.
      return {
        ...transcript,
        streaming: "",
        lines: pushLines(transcript, event.prompt, "user", true),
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
        lines: pushLines(transcript, toolLine(event.name, event.summary), "tool", true),
      };
    case "tool.result":
      return {
        ...transcript,
        lines: pushLines(transcript, event.text, event.ok ? "tool" : "toolError", true),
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
