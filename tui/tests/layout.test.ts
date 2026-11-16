// Layout (docs/08-tui.md): widths, wrap, split, boxes.
// allow-non-ascii: CJK and accented fixtures are the width test data.
//
// The properties the milestone pins down: split is never negative even at
// 40 columns, wrap never drops the space between words, and a CJK
// character occupies two columns. Everything here is pure arithmetic on
// strings, tested without a terminal.

import { test } from "node:test";
import assert from "node:assert/strict";

import { charWidth, stringWidth, wrap, pad, split, rect } from "../src/layout.ts";

test("character widths: latin 1, CJK and fullwidth 2", () => {
  assert.equal(charWidth("a"), 1);
  assert.equal(charWidth("é"), 1);
  assert.equal(charWidth("あ"), 2);
  assert.equal(charWidth("한"), 2);
  assert.equal(charWidth("Ａ"), 2); // fullwidth A, U+FF21
  assert.equal(stringWidth("aあb"), 4);
  assert.equal(stringWidth(""), 0);
});

test("wrap keeps the space between words", () => {
  const { rows, widths } = wrap("the quick brown fox", 10);
  assert.deepEqual(rows, ["the quick ", "brown fox"]);
  assert.deepEqual(widths, [10, 9]);
  assert.equal(rows.join(""), "the quick brown fox");
});

test("wrap hard-breaks a word wider than the row", () => {
  assert.deepEqual(wrap("abcdefghij", 4).rows, ["abcd", "efgh", "ij"]);
  const mixed = wrap("abc defghij", 4);
  assert.deepEqual(mixed.rows, ["abc ", "defg", "hij"]);
  assert.equal(mixed.rows.join(""), "abc defghij");
});

test("wrap of empty and exact-fit text", () => {
  assert.deepEqual(wrap("", 8).rows, [""]);
  assert.deepEqual(wrap("12345678", 8).rows, ["12345678"]);
});

test("wrap measures CJK in columns, not characters", () => {
  const { rows, widths } = wrap("あいうえお", 4);
  assert.deepEqual(rows, ["あい", "うえ", "お"]);
  assert.deepEqual(widths, [4, 4, 2]);
});

test("pad grows to width on the requested side", () => {
  assert.equal(pad("ab", 5), "ab   ");
  assert.equal(pad("ab", 5, "right"), "   ab");
  assert.equal(pad("ab", 5, "center"), " ab  ");
  assert.equal(pad("abcde", 3), "abcde"); // never truncates
});

test("split never goes negative, even at 40 columns and below", () => {
  assert.deepEqual(split(40, [{ fixed: 10 }, { flex: 1 }, { flex: 1 }]), [10, 15, 15]);
  assert.deepEqual(split(5, [{ fixed: 10 }, { flex: 1 }]), [5, 0]);
  assert.deepEqual(split(0, [{ fixed: 3 }, { flex: 1 }]), [0, 0]);
  for (const total of [0, 1, 7, 40]) {
    const parts = split(total, [{ fixed: 12 }, { flex: 2 }, { flex: 1 }, { fixed: 4 }]);
    assert.ok(parts.every((part) => part >= 0), `total ${total}: ${parts}`);
    assert.ok(parts.reduce((a, b) => a + b, 0) <= total);
  }
});

test("split shares by weight and gives the rounding rest to the last flex", () => {
  assert.deepEqual(split(30, [{ flex: 2 }, { flex: 1 }]), [20, 10]);
  assert.deepEqual(split(41, [{ fixed: 10 }, { flex: 1 }, { flex: 1 }]), [10, 15, 16]);
});

test("rect pads text rows and fills the rest", () => {
  assert.deepEqual(rect("hi", 4, 3), ["hi  ", "    ", "    "]);
  assert.deepEqual(rect("hi", 4, 2, "."), ["hi..", "...."]);
  assert.deepEqual(rect("a\nb", 3, 2), ["a  ", "b  "]);
});
