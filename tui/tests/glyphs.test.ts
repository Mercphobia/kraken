// Glyphs (docs/08-tui.md): one table of non-ASCII marks, and an ASCII
// fallback for every terminal that cannot show it.

import { test } from "node:test";
import assert from "node:assert/strict";

import { ASCII_GLYPHS, UNICODE_GLYPHS, glyphsFor } from "../src/glyphs.ts";
import type { Caps } from "../src/platform.ts";

function caps(over: Partial<Caps> = {}): Caps {
  return {
    tier: "tty",
    width: 80,
    height: 24,
    colors: 256,
    unicode: true,
    isTermux: false,
    isAndroid: false,
    clipboard: "none",
    opener: "none",
    ...over,
  };
}

test("a utf-8 tty gets the unicode table", () => {
  assert.equal(glyphsFor(caps()), UNICODE_GLYPHS);
  assert.equal(glyphsFor(caps()).rule, "\u2500");
  assert.equal(glyphsFor(caps()).prompt, "\u276f");
});

test("a terminal without unicode gets the ascii table", () => {
  assert.equal(glyphsFor(caps({ unicode: false })), ASCII_GLYPHS);
  assert.equal(glyphsFor(caps({ unicode: false })).rule, "-");
});

test("the plain tier gets ascii even when the locale claims utf-8", () => {
  assert.equal(glyphsFor(caps({ tier: "plain" })), ASCII_GLYPHS);
});

test("every ascii fallback is ascii", () => {
  for (const [name, value] of Object.entries(ASCII_GLYPHS)) {
    const texts = Array.isArray(value) ? value : [value];
    for (const text of texts) assert.match(text, /^[\x20-\x7e]*$/, name);
  }
});

test("unicode carries its box and mark glyphs; ascii falls back cleanly", () => {
  assert.equal(UNICODE_GLYPHS.welcomeMark, "\u273b ");
  assert.equal(ASCII_GLYPHS.welcomeMark, "* ");
  assert.equal(UNICODE_GLYPHS.tl, "\u256d");
  assert.equal(ASCII_GLYPHS.tl, "+");
  assert.equal(UNICODE_GLYPHS.logo.length, 3);
  assert.equal(ASCII_GLYPHS.logo.length, 0);
  const widths = UNICODE_GLYPHS.logo.map((line) => Array.from(line).length);
  assert.equal(new Set(widths).size, 1, "mascot lines share one cell width");
});
