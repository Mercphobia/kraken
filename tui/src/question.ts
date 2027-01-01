// The clarify question bar: a tool asked the person something and the dock
// area shows the question, the numbered choices, and how to answer. The
// editor is the answer box while the question is open.

import { ASCII_GLYPHS, type Glyphs } from "./glyphs.ts";
import type { Line } from "./message.ts";

export type Question = { id: string; question: string; choices: string[]; secret: boolean };

export function renderQuestion(question: Question, glyphs: Glyphs = ASCII_GLYPHS): Line[] {
  const header: Line = { text: `question: ${question.question}`, role: "warn" };
  const lines: Line[] = [header];
  question.choices.forEach((choice, index) => {
    lines.push({ text: `  ${index + 1}. ${choice}`, role: "text" });
  });
  const hint =
    question.secret
      ? "type the answer, then Enter"
      : question.choices.length > 0
        ? `answer with a number or text, then Enter  ${glyphs.sep}  type into the editor`
        : "type the answer, then Enter";
  lines.push({ text: hint, role: "dim" });
  return lines;
}
