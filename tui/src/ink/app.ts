// React + Ink view of the TUI state (Hermes shape: components render a pure
// state, the client owns transitions).
//
// Written with createElement instead of JSX so Node's type stripping runs
// it with no build step. Styling comes from the same role palette the frame
// renderer uses (themes.ts), converted to hex for Ink, so both renderers
// read the same: themed accents, diff colours, syntax highlighting, a
// bordered overlay and dock, and a status bar.

import { createElement as h, type ComponentProps, type ReactElement } from "react";
import { Box, Text } from "ink";

import { ASCII_GLYPHS } from "../glyphs.ts";
import { fitFramed, wrapped, type FrameInput } from "../frame.ts";
import type { Line } from "../message.ts";
import type { Caps } from "../platform.ts";
import type { Style } from "../screen.ts";
import { highlightLine } from "../syntax.ts";
import { styleForColors, type Role } from "../themes.ts";

export type InkView = FrameInput & { width: number; height: number; caps?: Caps };

type TextProps = ComponentProps<typeof Text>;

const BASE16 = [
  "#000000", "#800000", "#008000", "#808000", "#000080", "#800080", "#008080", "#c0c0c0",
  "#808080", "#ff0000", "#00ff00", "#ffff00", "#0000ff", "#ff00ff", "#00ffff", "#ffffff",
];

// The xterm-256 palette as hex, so a theme role's index can colour Ink text
// (Ink's color prop takes a hex/name string through chalk).
export function xterm256Hex(index: number): string {
  if (index < 16) return BASE16[index] ?? "#ffffff";
  if (index >= 232) {
    const level = 8 + (index - 232) * 10;
    const hex = level.toString(16).padStart(2, "0");
    return `#${hex}${hex}${hex}`;
  }
  const v = index - 16;
  const steps = [0, 95, 135, 175, 215, 255];
  const part = (channel: number): string => steps[channel].toString(16).padStart(2, "0");
  return `#${part(Math.floor(v / 36))}${part(Math.floor((v % 36) / 6))}${part(v % 6)}`;
}

function styleProps(style: Style): TextProps {
  return {
    ...(style.fg !== undefined ? { color: xterm256Hex(style.fg) } : {}),
    ...(style.bg !== undefined ? { backgroundColor: xterm256Hex(style.bg) } : {}),
    ...(style.bold === true ? { bold: true } : {}),
    ...(style.dim === true ? { dimColor: true } : {}),
    ...(style.italic === true ? { italic: true } : {}),
    ...(style.underline === true ? { underline: true } : {}),
  };
}

function roleProps(role: Role, colors: number): TextProps {
  return styleProps(styleForColors(role, colors));
}

// The same prefix role the frame renderer puts on the marker column.
const PREFIX_ROLE: Partial<Record<Role, Role>> = {
  userLine: "prompt",
  text: "accent",
  section: "accent",
  tool: "section",
};

// The same cleanup the frame renderer applies to a plain transcript line.
function displayText(line: Line, unicode: boolean): string {
  let text = line.text;
  if (line.role === "section") {
    text = text.replace(/^(\s*)#{1,6}\s+/, "$1");
  } else if (line.role === "text") {
    text = text
      .replace(/^(\s*)[-*]\s+/, `$1${unicode ? "\u2022" : "-"} `)
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)");
  }
  return text;
}

function renderLine(line: Line, index: number, colors: number, unicode: boolean): ReactElement {
  const body = displayText(line, unicode);
  if (line.code !== undefined) {
    // Fenced code keeps its tinted block; each syntax segment is coloured.
    const code = styleForColors("code", colors);
    const block: TextProps = styleProps(code);
    const segments = highlightLine(line.text, line.code);
    const codeBg = code.bg !== undefined ? { backgroundColor: xterm256Hex(code.bg) } : {};
    const spans = segments.map((segment, at) =>
      h(
        Text,
        { key: `s${at}`, ...roleProps(segment.role, colors), ...codeBg },
        segment.text,
      ),
    );
    const prefix = line.prefix ?? "";
    return h(Text, { key: `l${index}`, wrap: "truncate-end", ...block },
      prefix !== "" ? h(Text, { key: "p", ...roleProps("accent", colors) }, prefix) : null,
      ...spans,
    );
  }
  const prefix = line.prefix ?? "";
  return h(Text, { key: `l${index}`, wrap: "truncate-end" },
    prefix !== ""
      ? h(Text, { key: "p", ...roleProps(PREFIX_ROLE[line.role] ?? line.role, colors) }, prefix)
      : null,
    h(Text, { key: "t", ...roleProps(line.role, colors) }, body),
  );
}

function transcriptLines(view: InkView): Line[] {
  const rows: Line[] = [...view.lines];
  if (view.thinking !== undefined && view.thinking !== "") {
    view.thinking.split("\n").forEach((part, index) => {
      rows.push({ text: `${index === 0 ? "~ " : "  "}${part}`, role: "dim" });
    });
  }
  if (view.streaming !== undefined && view.streaming !== "") {
    const parts = view.streaming.split("\n");
    parts.forEach((part, index) => {
      const suffix = index === parts.length - 1 ? (view.streamingCursor ?? "") : "";
      rows.push({
        text: `${index === 0 ? (view.streamingPrefix ?? "") : "  "}${part}${suffix}`,
        role: "working",
      });
    });
  }
  return rows;
}

function editorRow(view: InkView, colors: number): ReactElement {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const prompt = `${view.prompt ?? glyphs.prompt} `;
  const promptSpan = h(Text, { key: "prompt", ...roleProps("prompt", colors) }, prompt);
  const chars = Array.from(view.input);
  const cursor = Math.min(Math.max(view.cursor, 0), chars.length);
  if (chars.length === 0 && view.placeholder !== undefined) {
    return h(
      Text,
      { wrap: "truncate-end" },
      promptSpan,
      h(Text, { key: "ph", ...roleProps("dim", colors) }, view.placeholder),
      h(Text, { key: "cur", inverse: true }, " "),
    );
  }
  const before = chars.slice(0, cursor).join("");
  const at = chars[cursor] ?? " ";
  const after = chars.slice(cursor + 1).join("");
  return h(
    Text,
    { wrap: "truncate-end" },
    promptSpan,
    before,
    h(Text, { key: "cur", inverse: true }, at),
    after,
  );
}

export function App({ view }: { view: InkView }): ReactElement {
  const colors = view.caps?.colors ?? 256;
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const unicode = view.caps?.unicode ?? glyphs !== ASCII_GLYPHS;
  const width = Math.max(10, view.width);
  const height = Math.max(3, view.height);
  const dockLines = view.dockLines ?? [];
  const statusRows = view.status !== undefined && view.status !== "" ? 1 : 0;
  const workingRows = view.working !== undefined && view.working !== "" ? 1 : 0;
  const available = Math.max(1, height - 1 - statusRows - workingRows);
  const dockWanted = dockLines.length > 0;
  const dockRows = dockWanted
    ? Math.min(dockLines.length + 2, Math.max(4, Math.floor(available / 2)))
    : 0;
  const transcriptRows = Math.max(1, available - dockRows);
  const borderColor = xterm256Hex(styleForColors("border", colors).fg ?? 240);
  const dockColor = xterm256Hex(styleForColors("warn", colors).fg ?? 214);

  const children: ReactElement[] = [];

  if (view.overlayLines !== undefined) {
    const fitted = fitFramed(view.overlayLines, Math.max(8, width - 4), Math.max(1, transcriptRows - 2));
    children.push(
      h(
        Box,
        {
          key: "overlay",
          flexDirection: "column",
          height: transcriptRows,
          borderStyle: "round",
          borderColor,
          paddingX: 1,
          overflow: "hidden",
        },
        ...fitted.map((line, at) => renderLine(line, at, colors, unicode)),
      ),
    );
  } else {
    const streaming = view.streaming !== undefined && view.streaming !== "";
    const heroOnly =
      view.lines.length > 0 && view.lines.every((line) => line.hero === true) && !streaming;
    if (heroOnly && !dockWanted) {
      children.push(
        h(
          Box,
          {
            key: "hero",
            flexDirection: "column",
            height: transcriptRows,
            alignItems: "center",
            justifyContent: "center",
            overflow: "hidden",
          },
          ...view.lines.map((line, at) => renderLine(line, at, colors, unicode)),
        ),
      );
    } else {
      const rows = wrapped(transcriptLines(view), width);
      const visible = rows.slice(-transcriptRows);
      children.push(
        h(
          Box,
          {
            key: "transcript",
            flexDirection: "column",
            height: transcriptRows,
            justifyContent: "flex-end",
            overflow: "hidden",
          },
          ...visible.map((line, at) => renderLine(line, at, colors, unicode)),
        ),
      );
    }
  }

  if (dockWanted) {
    const fitted = fitFramed(dockLines, Math.max(8, width - 4), Math.max(1, dockRows - 2));
    children.push(
      h(
        Box,
        {
          key: "dock",
          flexDirection: "column",
          height: dockRows,
          borderStyle: "round",
          borderColor: dockColor,
          paddingX: 1,
          overflow: "hidden",
        },
        ...fitted.map((line, at) => renderLine(line, at, colors, unicode)),
      ),
    );
  }

  if (view.working !== undefined && view.working !== "") {
    children.push(
      h(
        Text,
        { key: "working", wrap: "truncate-end" },
        h(Text, { ...roleProps("prompt", colors) }, `${view.spinner ?? glyphs.spinner} `),
        h(Text, { ...roleProps("working", colors) }, view.working),
      ),
    );
  }

  children.push(h(Box, { key: "editor", height: 1 }, editorRow(view, colors)));

  if (view.status !== undefined && view.status !== "") {
    const bar = styleForColors("statusBar", colors);
    const fg = bar.fg !== undefined ? { color: xterm256Hex(bar.fg) } : {};
    const bg = bar.bg !== undefined ? { backgroundColor: xterm256Hex(bar.bg) } : {};
    children.push(
      h(
        Box,
        { key: "status", width, height: 1, ...bg },
        h(Text, { wrap: "truncate-end", ...fg, ...bg }, ` ${view.status}`),
      ),
    );
  }

  return h(Box, { flexDirection: "column", width, height }, ...children);
}
