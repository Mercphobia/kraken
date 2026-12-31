// Paste sections (paste.ts): a pasted block folds into one placeholder line
// in the draft and is expanded again on submit.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  PASTE_MIN_CHARS,
  expandPastes,
  foldPaste,
  looksLikePaste,
  type PasteSection,
} from "../src/paste.ts";

test("short typing and escape sequences are not pastes", () => {
  assert.equal(looksLikePaste("hello"), false);
  assert.equal(looksLikePaste("\x1b[A"), false);
  assert.equal(looksLikePaste("two\nlines"), false, "too short to fold");
  assert.equal(looksLikePaste("one long line"), false);
});

test("a multi-line block or a huge single line is a paste", () => {
  const block = `line one\nline two\n${"more of the block ".repeat(6)}`;
  assert.ok(block.length >= PASTE_MIN_CHARS);
  assert.equal(looksLikePaste(block), true);
  assert.equal(looksLikePaste("x".repeat(400)), true);
  assert.equal(looksLikePaste("x".repeat(399)), false);
});

test("a folded paste becomes one token and expands back to its text", () => {
  const body = "alpha\r\nbeta\r\ngamma\n";
  const folded = foldPaste(body, []);
  assert.equal(folded.token, "[paste #1: 4 lines]");
  const sections: PasteSection[] = folded.sections;
  assert.equal(expandPastes(`summarise ${folded.token} please`, sections), "summarise alpha\nbeta\ngamma\n please");
});

test("a second paste gets its own token and its own text", () => {
  const first = foldPaste("a\nb\nc\n", []);
  const second = foldPaste("x\ny\nz", first.sections);
  assert.equal(second.token, "[paste #2: 3 lines]");
  const draft = `${first.token} and ${second.token}`;
  assert.equal(expandPastes(draft, second.sections), "a\nb\nc\n and x\ny\nz");
});

test("a token the user deleted is not expanded", () => {
  const folded = foldPaste("a\nb\nc\n", []);
  assert.equal(expandPastes("only this", folded.sections), "only this");
});
