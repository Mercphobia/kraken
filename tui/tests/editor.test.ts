// Editor (docs/08-tui.md): a pure key-driven state machine.
//
// Keys arrive as the raw byte sequences a terminal sends; the machine
// answers with new state plus, when relevant, a submission or an exit
// request. No terminal is involved, so every motion is testable.

import { test } from "node:test";
import assert from "node:assert/strict";

import { createEditor, applyKey, type EditorState } from "../src/editor.ts";

function type(state: EditorState, text: string): EditorState {
  let s = state;
  for (const ch of text) s = applyKey(s, ch).state;
  return s;
}

function key(state: EditorState, k: string) {
  return applyKey(state, k);
}

test("typing inserts at the cursor and motions move it", () => {
  let s = type(createEditor(), "hello");
  assert.equal(s.text, "hello");
  assert.equal(s.cursor, 5);
  s = key(s, "\x1b[D").state; // left
  s = key(s, "\x1b[D").state;
  assert.equal(s.cursor, 3);
  s = type(s, "X");
  assert.equal(s.text, "helXlo");
  s = key(s, "\x01").state; // ctrl+a, home
  assert.equal(s.cursor, 0);
  s = key(s, "\x05").state; // ctrl+e, end
  assert.equal(s.cursor, 6);
  s = key(s, "\x1b[H").state;
  assert.equal(s.cursor, 0);
  s = key(s, "\x1b[F").state;
  assert.equal(s.cursor, 6);
});

test("backspace and delete remove on their own sides", () => {
  let s = type(createEditor(), "abc");
  s = key(s, "\x7f").state;
  assert.equal(s.text, "ab");
  s = key(s, "\x1b[D").state;
  s = key(s, "\x1b[3~").state; // delete forward
  assert.equal(s.text, "a");
  assert.equal(s.cursor, 1);
});

test("ctrl+w and both ctrl+backspace forms delete the word behind", () => {
  for (const k of ["\x17", "\x08", "\x1b[3;5~"]) {
    let s = type(createEditor(), "foo bar baz");
    s = key(s, k).state;
    assert.equal(s.text, "foo bar ", `key ${JSON.stringify(k)}`);
    s = key(s, k).state;
    assert.equal(s.text, "foo ", `key ${JSON.stringify(k)} twice`);
  }
});

test("ctrl+u deletes to the start, ctrl+k to the end", () => {
  let s = type(createEditor(), "hello world");
  s = key(s, "\x1b[D").state;
  s = key(s, "\x1b[D").state;
  s = key(s, "\x1b[D").state;
  s = key(s, "\x1b[D").state;
  s = key(s, "\x1b[D").state; // cursor inside "world"
  const afterU = key(s, "\x15").state;
  assert.equal(afterU.text, "world");
  assert.equal(afterU.cursor, 0);
  const afterK = key(s, "\x0b").state;
  assert.equal(afterK.text, "hello ");
});

test("enter submits and records history; up and down walk it", () => {
  let s = type(createEditor(), "one");
  const first = key(s, "\r");
  assert.equal(first.submitted, "one");
  s = type(first.state, "two");
  s = key(s, "\r").state;
  assert.deepEqual(s.history, ["one", "two"]);
  s = key(s, "\x1b[A").state; // up
  assert.equal(s.text, "two");
  s = key(s, "\x1b[A").state;
  assert.equal(s.text, "one");
  s = key(s, "\x1b[B").state; // down
  assert.equal(s.text, "two");
  s = key(s, "\x1b[B").state;
  assert.equal(s.text, ""); // back to the empty draft
});

test("history navigation preserves the draft in progress", () => {
  let s = type(createEditor(), "cmd");
  s = key(s, "\r").state;
  s = type(s, "draft");
  s = key(s, "\x1b[A").state;
  assert.equal(s.text, "cmd");
  s = key(s, "\x1b[B").state;
  assert.equal(s.text, "draft");
});

test("a trailing backslash continues the input instead of submitting", () => {
  let s = type(createEditor(), "line\\");
  const continued = key(s, "\r");
  assert.equal(continued.submitted, null);
  assert.equal(continued.state.text, "line\n");
  s = type(continued.state, "more");
  const done = key(s, "\r");
  assert.equal(done.submitted, "line\nmore");
});

test("ctrl+c clears a draft first and only exits on an empty line", () => {
  let s = type(createEditor(), "draft");
  const cleared = key(s, "\x03");
  assert.equal(cleared.state.text, "");
  assert.equal(cleared.exitRequested, false);
  const exit = key(cleared.state, "\x03");
  assert.equal(exit.exitRequested, true);
});

test("shift+enter and alt+enter add a newline instead of submitting", () => {
  const s = type(createEditor(), "one");
  const shift = key(s, "\x1b[13;2u");
  assert.equal(shift.submitted, null);
  assert.equal(shift.state.text, "one\n");
  const alt = key(shift.state, "\x1b\r");
  assert.equal(alt.state.text, "one\n\n");
});

test("ctrl+d exits the client", () => {
  assert.equal(key(createEditor(), "\x04").exitRequested, true);
});

test("ctrl+z undoes and ctrl+y redoes a draft edit", () => {
  let s = type(createEditor(), "abc");
  s = key(s, "d").state;
  assert.equal(s.text, "abcd");
  s = key(s, "\x1a").state;
  assert.equal(s.text, "abc");
  s = key(s, "\x1a").state;
  assert.equal(s.text, "ab");
  s = key(s, "\x19").state;
  assert.equal(s.text, "abc");
});

test("word motion and word deletion use Ctrl+Arrow, Meta+B/F and Alt+Delete", () => {
  let s = type(createEditor(), "one two three");
  s = key(s, "\x1b[1;5D").state; // Ctrl+Left: start of "three"
  assert.equal(s.cursor, 8);
  s = key(s, "\x1bb").state; // Meta+B: start of "two"
  assert.equal(s.cursor, 4);
  s = key(s, "\x1b[1;5C").state; // Ctrl+Right: end of "two"
  assert.equal(s.cursor, 7);
  s = key(s, "\x1bf").state; // Meta+F: end of "three"
  assert.equal(s.cursor, 13);
  let del = type(createEditor(), "one two");
  del = key(del, "\x1b[H").state;
  del = key(del, "\x1b[3;3~").state; // Alt+Delete
  assert.equal(del.text, " two");
});
