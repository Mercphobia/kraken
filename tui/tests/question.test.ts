// The clarify question bar: question, numbered choices, and the hint.

import { test } from "node:test";
import assert from "node:assert/strict";

import { renderQuestion } from "../src/question.ts";

test("renderQuestion shows the question, numbered choices and a hint", () => {
  const lines = renderQuestion({
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
    secret: false,
  });
  const texts = lines.map((line) => line.text);
  assert.ok(texts[0].includes("Which env?"), texts.join("|"));
  assert.equal(lines[0].role, "warn");
  assert.ok(texts.includes("  1. dev"), texts.join("|"));
  assert.ok(texts.includes("  2. prod"), texts.join("|"));
  assert.ok(texts[texts.length - 1].includes("Enter"), texts.join("|"));
});

test("a secret question hides that choices are not listed and masks the hint", () => {
  const lines = renderQuestion({ id: "q2", question: "Token?", choices: [], secret: true });
  const texts = lines.map((line) => line.text);
  assert.equal(texts.length, 2, texts.join("|"));
  assert.ok(!texts[1].includes("number"), texts[1]);
});
