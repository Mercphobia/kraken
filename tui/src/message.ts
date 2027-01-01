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
import { stringWidth } from "./layout.ts";

export type { WireEvent } from "./wire.ts";

// `band` draws the line on a full-width tinted row; `prefix` puts a mark in
// front of the text ("> " for the user, a dot for an assistant block, an
// indented corner for a tool result) and hangs further wraps under it. The
// transcript uses prefixes now (Claude Code shape); bands remain for tinted
// rows elsewhere.
export type Line = {
  text: string;
  role: Role;
  band?: boolean;
  prefix?: string;
  code?: string;
  align?: "center";
  hero?: boolean;
};

export type Transcript = { lines: Line[]; streaming: string; thinking: string };

// why 12: the same count the approval dock shows collapsed -- enough of a
// result to judge it without scrolling, small enough that one `read` of a big
// file cannot push the answer it produced off a 40-column phone screen.
export const TOOL_RESULT_LINES = 12;

export function createTranscript(): Transcript {
  return { lines: [], streaming: "", thinking: "" };
}

// why 12: the same collapsed count the approval dock and tool results use --
// enough of the trace to judge it, small enough to survive a phone screen.
export const THINKING_LINES = 12;

function pushThinking(transcript: Transcript, text: string, glyphs: Glyphs): Line[] {
  const body = text.trim();
  if (body === "") return transcript.lines;
  const all = body.split("\n");
  const shown = all.slice(0, THINKING_LINES);
  const hidden = all.length - shown.length;
  const lines: Line[] = shown.map((line, index) => ({
    text: line,
    role: "dim",
    prefix: index === 0 ? "~ " : "  ",
  }));
  if (hidden > 0) {
    lines.push({
      text: `${glyphs.ellipsis} ${hidden} more thinking lines`,
      role: "dim",
      prefix: "  ",
    });
  }
  return [...transcript.lines, ...lines];
}

export function pushLines(
  transcript: Transcript,
  text: string,
  role: Role,
  style: { band?: boolean; prefix?: string } = {},
): Line[] {
  if (text === "") return transcript.lines;
  const prefix = style.prefix ?? "";
  const hang = " ".repeat(prefix.length);
  return [
    ...transcript.lines,
    ...text.split("\n").map((line, index) => {
      const base: Line = { text: line, role, ...(style.band ? { band: true } : {}) };
      if (prefix !== "") base.prefix = index === 0 ? prefix : hang;
      return base;
    }),
  ];
}

function tableCells(row: string): string[] {
  let text = row.trim();
  if (text.startsWith("|")) text = text.slice(1);
  if (text.endsWith("|")) text = text.slice(0, -1);
  return text.split("|").map((cell) => cell.trim());
}

// A separator row is the second line that makes a pipe block a table:
// every cell is dashes with optional alignment colons (`---`, `:---`,
// `---:`, `:---:`). Two pipe lines without it are just text with pipes.
function isTableSeparator(cells: string[]): boolean {
  return cells.length > 0 && cells.every((cell) => /^:?-{2,}:?$/.test(cell));
}

// The table becomes plain text lines aligned on string width: header in
// `section`, a rule under it, body in `text`. No new role and no box glyphs,
// so the same block reads the same at 16 colors and in ASCII -- the columns
// are the signal, not the paint.
function renderTable(rows: string[][], glyphs: Glyphs): Line[] {
  const cols = Math.max(...rows.map((row) => row.length));
  const widths = Array.from({ length: cols }, (_, c) =>
    Math.max(1, ...rows.map((row) => stringWidth(row[c] ?? ""))),
  );
  const padCell = (cell: string, width: number) =>
    cell + " ".repeat(Math.max(0, width - stringWidth(cell)));
  const format = (row: string[]): string =>
    Array.from({ length: cols }, (_, c) =>
      c === cols - 1 ? (row[c] ?? "") : padCell(row[c] ?? "", widths[c]),
    ).join(` ${glyphs.v} `);
  const header = format(rows[0] ?? []);
  const body = rows.slice(1).map(format);
  const width = Math.max(stringWidth(header), ...body.map(stringWidth));
  return [
    { text: header, role: "section" },
    { text: glyphs.rule.repeat(width), role: "dim" },
    ...body.map((text): Line => ({ text, role: "text" })),
  ];
}

function diffRole(text: string): Role {
  if (text.startsWith("@@")) return "accent";
  if (text.startsWith("+") && !text.startsWith("+++")) return "ok";
  if (text.startsWith("-") && !text.startsWith("---")) return "error";
  return "text";
}

function pushAnswer(transcript: Transcript, text: string, prefix: string, glyphs: Glyphs): Line[] {
  if (text === "") return transcript.lines;
  const hang = " ".repeat(prefix.length);
  const lines: Line[] = [];
  let inCode = false;
  let language = "text";
  const rawLines = text.split("\n");
  for (let index = 0; index < rawLines.length; index++) {
    const raw = rawLines[index];
    const mark = lines.length === 0 ? prefix : hang;
    const trimmed = raw.trim();
    if (trimmed.startsWith("```")) {
      if (!inCode) {
        inCode = true;
        language = trimmed.slice(3).trim() || "text";
        lines.push({ text: `-- ${language}`, role: "dim", prefix: mark });
      } else {
        inCode = false;
      }
      continue;
    }
    if (inCode) {
      // A ```diff block is a patch: additions, deletions and hunks carry
      // the same role colours the approval dock uses.
      if (language.toLowerCase() === "diff") {
        lines.push({ text: raw, role: diffRole(raw), prefix: mark });
      } else {
        lines.push({ text: raw, role: "code", prefix: mark, code: language });
      }
      continue;
    }
    if (/^#{1,6}\s/.test(raw)) {
      lines.push({ text: raw, role: "section", prefix: mark });
      continue;
    }
    if (/^\s*>\s?/.test(raw)) {
      // A block quote reads dim with the marker dropped.
      lines.push({ text: raw.replace(/^(\s*)>\s?/, "$1"), role: "dim", prefix: mark });
      continue;
    }
    if (trimmed.startsWith("|")) {
      let end = index;
      while (end < rawLines.length && rawLines[end].trim().startsWith("|")) end++;
      const run = rawLines.slice(index, end);
      if (run.length >= 2 && isTableSeparator(tableCells(run[1]))) {
        const rows = [tableCells(run[0]), ...run.slice(2).map(tableCells)];
        for (const line of renderTable(rows, glyphs)) {
          lines.push({ ...line, prefix: lines.length === 0 ? prefix : hang });
        }
        index = end - 1;
        continue;
      }
    }
    lines.push({ text: raw, role: "text", prefix: mark });
  }
  return [...transcript.lines, ...lines];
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
      // A welcome block in the shape Claude Code opens with: a starred
      // greeting, then the facts of this session on one dim line and the keys
      // on the next. Plain mode has no footer, so approval and isolation ride
      // in the facts for both clients.
      const sep = ` ${glyphs.sep} `;
      const primary: string[] = [`kraken v${event.version}`];
      if (event.session !== "") primary.push(`session ${event.session}`);
      const secondary: string[] = [];
      if (event.approval !== undefined && event.approval !== "") {
        secondary.push(`approval: ${event.approval}`);
      }
      if (event.isolation !== undefined && event.isolation !== "") {
        secondary.push(`isolation: ${event.isolation}`);
      }
      const factGroups = secondary.length > 0 ? [primary, secondary] : [primary];
      if (event.cwd !== undefined && event.cwd !== "") {
        let shown = event.cwd;
        const parts = shown.split("/").filter((part) => part !== "");
        while (shown.length > 34 && parts.length > 2) {
          parts.shift();
          shown = `\u2026/${parts.join("/")}`;
        }
        factGroups.push([`cwd ${glyphs.sep} ${shown}`]);
      }
      const keyGroups = [
        ["/ commands", "@ files", "! shell"],
        ["ctrl+p keys", "esc cancels"],
      ];
      const model = event.model !== "" ? event.model : "no model";
      const mascotRoles: Role[] = [
        "mascot1",
        "mascot2",
        "mascot3",
        "mascot4",
        "mascot5",
        "mascot6",
      ];
      const logoLines: Line[] =
        glyphs.logo.length > 0
          ? [
              { text: "", role: "dim", align: "center" as const, hero: true },
              ...glyphs.logo.map((text, index) => ({
                text,
                role: mascotRoles[index] ?? "mascot1",
                align: "center" as const,
                hero: true,
              })),
              { text: "", role: "dim", align: "center" as const, hero: true },
            ]
          : [];
      const lines: Line[] = [
        ...logoLines,
        {
          text: `${glyphs.welcomeMark}Kraken${sep}${model}`,
          role: "title",
          align: "center",
          hero: true,
        },
        ...factGroups.map((group): Line => ({
          text: group.join(sep),
          role: "dim",
          align: "center",
          hero: true,
        })),
        ...keyGroups.map((group): Line => ({
          text: group.join(sep),
          role: "dim",
          align: "center",
          hero: true,
        })),
        ...(glyphs.logo.length > 0
          ? [
              {
                text: glyphs.rule.repeat(25),
                role: "border" as const,
                align: "center" as const,
                hero: true,
              },
            ]
          : []),
      ];
      return { ...transcript, lines: [...transcript.lines, ...lines] };
    }
    case "turn.start": {
      // A new turn starts with an empty stream. Without this, a turn that died
      // halfway leaves its fragment in `streaming`, and the next turn's answer
      // is replaced by it. One blank line before the prompt keeps turns apart
      // the way Claude Code's transcript reads; the first turn has none.
      const previous = transcript.lines.at(-1);
      const spacer: Line[] =
        previous !== undefined && previous.text !== "" ? [{ text: "", role: "dim" }] : [];
      const withSpacer: Transcript = { ...transcript, lines: [...transcript.lines, ...spacer] };
      return {
        ...withSpacer,
        streaming: "",
        thinking: "",
        lines: pushLines(withSpacer, event.prompt, "userLine", { prefix: glyphs.userMark }),
      };
    }
    case "delta":
      // A delta with channel "reasoning" is the model's thinking trace, not
      // the answer: it accumulates apart and renders as a dim block at turn
      // end, never inside the reply text.
      if (event.channel === "reasoning") {
        return { ...transcript, thinking: transcript.thinking + event.text };
      }
      return { ...transcript, streaming: transcript.streaming + event.text };
    case "turn.end": {
      // A turn that did not stop on its own did not finish its answer. Keeping
      // the streamed fragment would show a cancelled half-sentence as the
      // model's reply; the reason itself reaches the transcript as an event
      // from the engine (error/budget), so the text is dropped here.
      if (event.reason !== undefined && event.reason !== "stop") {
        return { ...transcript, streaming: "", thinking: "" };
      }
      // Prefer what actually streamed; the answer field is the fallback
      // for engines that never stream.
      const text = transcript.streaming !== "" ? transcript.streaming : event.answer;
      const withThinking: Transcript = {
        ...transcript,
        lines: pushThinking(transcript, transcript.thinking, glyphs),
      };
      return {
        lines: pushAnswer(withThinking, text, glyphs.blockMark, glyphs),
        streaming: "",
        thinking: "",
      };
    }
    case "tool.call":
      return {
        ...transcript,
        lines: pushLines(transcript, toolLine(event.name, event.summary), "tool", {
          prefix: glyphs.blockMark,
        }),
      };
    case "tool.result": {
      // A long result drowns the answer it produced: keep the first
      // TOOL_RESULT_LINES lines and name what is hidden, the way the approval
      // dock does. The duration line is always drawn -- an empty result still
      // says how long the call took, so a silent tool is not a missing one.
      const all = event.text.split("\n");
      const shown = all.slice(0, TOOL_RESULT_LINES).join("\n");
      const hidden = Math.max(0, all.length - TOOL_RESULT_LINES);
      const withResult = {
        ...transcript,
        lines: pushLines(transcript, shown, event.ok ? "dim" : "toolError", {
          prefix: glyphs.resultMark,
        }),
      };
      const marker =
        hidden > 0
          ? `${glyphs.ellipsis} ${hidden} lines hidden ${glyphs.sep} ${event.ms}ms`
          : `${event.ms}ms`;
      return {
        ...withResult,
        lines: pushLines(withResult, marker, "dim", { prefix: glyphs.resultMark }),
      };
    }
    case "question.request": {
      const choices =
        event.choices !== undefined && event.choices.length > 0
          ? ` (${event.choices.join(" / ")})`
          : "";
      return {
        ...transcript,
        lines: pushLines(transcript, `? ${event.question}${choices}`, "dim"),
      };
    }
    case "settings":
      return transcript;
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
    case "session.switched": {
      // A cleared switch (clear/resume) starts a fresh transcript; the
      // session line says which one we are on now.
      const base = event.cleared === true ? createTranscript() : transcript;
      return {
        ...base,
        lines: pushLines(base, `session -> ${event.session}`, "dim"),
      };
    }
    case "slash.result": {
      const withOut = { ...transcript, lines: pushLines(transcript, event.stdout, "text") };
      return { ...withOut, lines: pushLines(withOut, event.stderr, "error") };
    }
  }
}
