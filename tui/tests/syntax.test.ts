// Syntax highlighting: line tokenizer keeps every character and classifies
// the shapes a coding agent actually prints in fenced blocks.

import { test } from "node:test";
import assert from "node:assert/strict";

import { highlightLine, normalizeLanguage } from "../src/syntax.ts";

test("segments always rejoin to the original line", () => {
  const line = "const x = call(\"hi\") // note";
  const segments = highlightLine(line, "ts");
  assert.equal(segments.map((s) => s.text).join(""), line);
});

test("keywords, strings, numbers, calls, and comments get syntax roles", () => {
  const segments = highlightLine("def run(n=42): return \"ok\" # done", "python");
  const roleOf = (text: string) => segments.find((s) => s.text === text)?.role;
  assert.equal(roleOf("def"), "syntaxKeyword");
  assert.equal(roleOf("run"), "syntaxFunction");
  assert.equal(roleOf("42"), "syntaxNumber");
  assert.equal(roleOf('"ok"'), "syntaxString");
  assert.equal(roleOf("# done"), "syntaxComment");
});

test("languages normalize to one spelling", () => {
  assert.equal(normalizeLanguage("py"), "python");
  assert.equal(normalizeLanguage("TS"), "typescript");
  assert.equal(normalizeLanguage("rs"), "rust");
});

test("slashes and comments with no language still preserve text", () => {
  const line = "plain text 123";
  const segments = highlightLine(line, "text");
  assert.equal(segments.map((s) => s.text).join(""), line);
  assert.equal(highlightLine("// note", "js")[0].role, "syntaxComment");
});
