// Themes (docs/08-tui.md): semantic roles normalized to the palette the
// terminal actually has, per Caps. A theme must stay readable with no
// color at all -- color is decoration, never the only signal.

import { test } from "node:test";
import assert from "node:assert/strict";

import { setTheme, styleFor, type Role } from "../src/themes.ts";
import type { Caps } from "../src/platform.ts";

function caps(colors: number): Caps {
  return {
    tier: "tty",
    width: 80,
    height: 24,
    colors,
    unicode: true,
    isTermux: false,
    isAndroid: false,
    clipboard: "none",
    opener: "none",
  };
}

const roles: Role[] = [
  "text",
  "dim",
  "accent",
  "error",
  "ok",
  "warn",
  "title",
  "border",
  "prompt",
  "code",
  "syntaxKeyword",
  "syntaxString",
  "syntaxNumber",
  "syntaxComment",
  "syntaxFunction",
  "syntaxType",
  "syntaxOperator",
  "statusBar",
  "selected",
];

test("every role resolves at every color depth", () => {
  for (const colors of [256, 16, 0]) {
    for (const role of roles) {
      const style = styleFor(role, caps(colors));
      assert.equal(typeof style, "object");
    }
  }
});

test("no color depth 0 carries no foreground", () => {
  for (const role of roles) {
    assert.equal(styleFor(role, caps(0)).fg, undefined, role);
  }
});

test("256 keeps the palette index, 16 lands inside the basic set", () => {
  const error256 = styleFor("error", caps(256));
  assert.ok(error256.fg !== undefined && error256.fg > 15);
  const error16 = styleFor("error", caps(16));
  assert.ok(error16.fg !== undefined && error16.fg >= 0 && error16.fg <= 15);
});

test("dim is an attribute, so it survives losing color", () => {
  assert.equal(styleFor("dim", caps(0)).dim, true);
});

test("warn and title keep an attribute when color is dropped", () => {
  assert.equal(styleFor("warn", caps(0)).bold, true);
  assert.equal(styleFor("title", caps(0)).bold, true);
  assert.equal(styleFor("prompt", caps(0)).bold, true);
});

test("title and prompt share the accent hue; warn has its own", () => {
  assert.equal(styleFor("title", caps(256)).fg, styleFor("accent", caps(256)).fg);
  assert.notEqual(styleFor("warn", caps(256)).fg, styleFor("error", caps(256)).fg);
});

test("theme presets switch the accent consistently and unknown names stay put", () => {
  for (const [name, hue] of [
    ["purple", 183],
    ["ocean", 117],
    ["ember", 209],
    ["forest", 114],
  ] as const) {
    assert.equal(setTheme(name), name);
    assert.equal(styleFor("accent", caps(256)).fg, hue);
    assert.equal(styleFor("title", caps(256)).fg, hue);
    assert.equal(styleFor("prompt", caps(256)).fg, hue);
  }
  assert.equal(setTheme("not-a-theme"), "forest");
  assert.equal(setTheme("purple"), "purple");
});
