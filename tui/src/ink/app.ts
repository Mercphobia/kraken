// React + Ink view of the TUI state (Hermes shape: components render a pure
// state, the client owns transitions).
//
// Written with createElement instead of JSX so Node's type stripping runs
// it with no build step (Termux node, node --test). The state it renders is
// the same UiState the frame renderer draws; role names decide colour so
// the two renderers read the same transcript.

import { createElement as h, type ReactElement } from "react";
import { Box, Text } from "ink";

import { ASCII_GLYPHS } from "../glyphs.ts";
import type { Line } from "../message.ts";
import type { FrameInput } from "../frame.ts";

export type InkView = FrameInput & { width: number; height: number };

type TextStyle = { color?: string; bold?: boolean; dimColor?: boolean };

function roleStyle(role: string): TextStyle {
  switch (role) {
    case "error":
    case "toolError":
      return { color: "red" };
    case "ok":
      return { color: "green" };
    case "warn":
      return { color: "yellow" };
    case "accent":
      return { color: "cyan" };
    case "section":
      return { color: "cyan", bold: true };
    case "title":
      return { bold: true };
    case "dim":
      return { dimColor: true };
    case "userLine":
      return { bold: true };
    case "prompt":
      return { color: "green" };
    case "working":
      return { color: "yellow" };
    case "tool":
      return { color: "cyan" };
    default:
      return {};
  }
}

// The same cleanup the frame renderer applies to a plain transcript line.
function displayText(line: Line): string {
  let text = line.text;
  if (line.role === "section") {
    text = text.replace(/^(\s*)#{1,6}\s+/, "$1");
  } else if (line.role === "text") {
    text = text
      .replace(/^(\s*)[-*]\s+/, "$1- ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)");
  }
  return `${line.prefix ?? ""}${text}`;
}

function rowsFor(view: InkView): Line[] {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const dock = view.dockLines ?? [];
  const statusRows = view.status !== undefined && view.status !== "" ? 1 : 0;
  const workingRows = view.working !== undefined && view.working !== "" ? 1 : 0;
  const budget = Math.max(1, view.height - 1 - statusRows - workingRows - dock.length);
  let rows: Line[];
  if (view.overlayLines !== undefined) {
    rows = view.overlayLines;
  } else {
    rows = [...view.lines];
    if (view.thinking !== undefined && view.thinking !== "") {
      view.thinking.split("\n").forEach((part, index) => {
        rows.push({ text: `${index === 0 ? "~ " : "  "}${part}`, role: "dim" });
      });
    }
    if (view.streaming !== undefined && view.streaming !== "") {
      const parts = view.streaming.split("\n");
      parts.forEach((part, index) => {
        const suffix =
          index === parts.length - 1 ? (view.streamingCursor ?? "") : "";
        rows.push({
          text: `${index === 0 ? (view.streamingPrefix ?? "") : "  "}${part}${suffix}`,
          role: "working",
        });
      });
    }
  }
  return rows.slice(-budget);
}

function editorRow(view: InkView): ReactElement {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const chars = Array.from(view.input);
  const cursor = Math.min(Math.max(view.cursor, 0), chars.length);
  const before = chars.slice(0, cursor).join("");
  const at = chars[cursor] ?? " ";
  const after = chars.slice(cursor + 1).join("");
  const shown = chars.length === 0 && view.placeholder !== undefined ? view.placeholder : null;
  if (shown !== null) {
    return h(
      Text,
      { wrap: "truncate-end" },
      h(Text, { color: "green" }, `${view.prompt ?? glyphs.prompt} `),
      h(Text, { dimColor: true }, shown),
      h(Text, { inverse: true }, " "),
    );
  }
  return h(
    Text,
    { wrap: "truncate-end" },
    h(Text, { color: "green" }, `${view.prompt ?? glyphs.prompt} `),
    before,
    h(Text, { inverse: true }, at),
    after,
  );
}

export function App({ view }: { view: InkView }): ReactElement {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const rows = rowsFor(view);
  const children: ReactElement[] = rows.map((line, index) =>
    h(
      Text,
      { key: `row-${index}`, wrap: "truncate-end", ...roleStyle(line.role) },
      displayText(line),
    ),
  );
  for (const [index, line] of (view.dockLines ?? []).entries()) {
    children.push(
      h(
        Text,
        { key: `dock-${index}`, wrap: "truncate-end", ...roleStyle(line.role) },
        displayText(line),
      ),
    );
  }
  if (view.working !== undefined && view.working !== "") {
    children.push(
      h(
        Text,
        { key: "working", wrap: "truncate-end" },
        h(Text, { color: "yellow" }, `${view.spinner ?? glyphs.spinner} `),
        h(Text, { color: "yellow" }, view.working),
      ),
    );
  }
  children.push(h(Box, { key: "editor" }, editorRow(view)));
  if (view.status !== undefined && view.status !== "") {
    children.push(
      h(Text, { key: "status", wrap: "truncate-end", dimColor: true }, view.status),
    );
  }
  return h(
    Box,
    { flexDirection: "column", width: view.width, height: view.height },
    ...children,
  );
}
