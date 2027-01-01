// Half-block image previews (img.ts): fit math, downsample averaging, and a
// real PNG decoded through pngjs (skipped when the optional package is not
// installed).

import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { downsample, fitToCells, loadPreview, toHalfBlocks } from "../src/img.ts";

test("downsample averages the source pixels under each output pixel", () => {
  // 2x1: red and blue -> one grey-ish pixel with r=g=... 128, b=128.
  const rgba = new Uint8Array([255, 0, 0, 255, 0, 0, 255, 255]);
  const out = downsample({ width: 2, height: 1, rgba }, 1, 1);
  assert.equal(out.width, 1);
  assert.equal(out.rgba[0], 128);
  assert.equal(out.rgba[2], 128);
});

test("toHalfBlocks pairs two pixel rows into one cell: fg top, bg bottom", () => {
  const rgba = new Uint8Array([255, 0, 0, 255, 0, 255, 0, 255]);
  const rows = toHalfBlocks({ width: 1, height: 2, rgba });
  assert.equal(rows.length, 1);
  assert.deepEqual(rows[0][0], { ch: "\u2580", fg: "#ff0000", bg: "#00ff00" });
});

test("fitToCells keeps the aspect ratio inside the cell budget", () => {
  const rgba = new Uint8Array(100 * 50 * 4);
  const fitted = fitToCells({ width: 100, height: 50, rgba }, 30, 10);
  // box is 30 x 20 pixels; scale = min(0.3, 0.4) = 0.3 -> 30 x 15 pixels.
  assert.equal(fitted.width, 30);
  assert.equal(fitted.height, 15);
});

test("loadPreview decodes a real PNG and fits it inside the budget", async (t: TestContext) => {
  let pngModule: {
    PNG: { new (options: { width: number; height: number }): { data: Uint8Array }; sync: { write: (png: unknown) => Buffer } };
  };
  try {
    const specifier = "pngjs";
    pngModule = (await import(specifier)) as unknown as typeof pngModule;
  } catch {
    return t.skip("pngjs not installed (cd tui && npm install)");
  }
  const png = new pngModule.PNG({ width: 4, height: 4 });
  for (let at = 0; at < 16; at++) {
    png.data[at * 4] = 255;
    png.data[at * 4 + 3] = 255;
  }
  const dir = mkdtempSync(join(tmpdir(), "kraken-img-"));
  const path = join(dir, "red.png");
  writeFileSync(path, pngModule.PNG.sync.write(png));
  const rows = await loadPreview(path, 10, 4);
  assert.ok(rows !== null);
  assert.ok(rows.length <= 4, String(rows.length));
  assert.ok(rows[0].length <= 10, String(rows[0].length));
  assert.equal(rows[0][0].fg, "#ff0000");
  assert.equal(await loadPreview(join(dir, "missing.png")), null);
});
