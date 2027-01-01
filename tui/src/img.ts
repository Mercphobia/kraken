// Terminal thumbnails for attached images, drawn inside Ink with half
// blocks: one cell carries two vertical pixels (top pixel as the glyph's
// colour, bottom as its background), so no graphics protocol is needed and
// it works over ssh, tmux and Termux.
//
// Decoders are the pure-JS pngjs and jpeg-js packages, imported lazily: an
// install without them still attaches and sends images, it just shows no
// preview.

import { readFileSync } from "node:fs";

export type Pixels = { width: number; height: number; rgba: Uint8Array };
export type HalfBlock = { ch: string; fg: string; bg: string };
export type PreviewRows = HalfBlock[][];

export const PREVIEW_COLS = 32;
export const PREVIEW_ROWS = 10;

type PngReader = { sync: { read: (buffer: Buffer) => { width: number; height: number; data: Uint8Array } } };
type PngModule = { PNG: PngReader };
type JpegModule = {
  decode: (
    buffer: Buffer,
    options?: { useTArray?: boolean },
  ) => { width: number; height: number; data: Uint8Array | Uint8ClampedArray };
};

function hex(r: number, g: number, b: number): string {
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}

// Decode PNG or JPEG bytes to RGBA. Returns null for anything else (GIF,
// WebP, a broken file): a preview missing is not an error worth a dialog.
export async function decodeImage(path: string): Promise<Pixels | null> {
  let bytes: Buffer;
  try {
    bytes = readFileSync(path);
  } catch {
    return null;
  }
  try {
    if (bytes.length > 8 && bytes[0] === 0x89 && bytes[1] === 0x50) {
      const specifier = "pngjs";
      const png = (await import(specifier)) as unknown as PngModule;
      const image = png.PNG.sync.read(bytes);
      return { width: image.width, height: image.height, rgba: Uint8Array.from(image.data) };
    }
    if (bytes.length > 2 && bytes[0] === 0xff && bytes[1] === 0xd8) {
      const specifier = "jpeg-js";
      const jpeg = (await import(specifier)) as unknown as JpegModule;
      const image = jpeg.decode(bytes, { useTArray: true });
      return { width: image.width, height: image.height, rgba: Uint8Array.from(image.data) };
    }
  } catch {
    return null;
  }
  return null;
}

// Box-average downsample: each output pixel is the mean of the source area
// under it, so thumbnails of photos do not shimmer.
export function downsample(pixels: Pixels, width: number, height: number): Pixels {
  const out = new Uint8Array(width * height * 4);
  const { width: sw, height: sh, rgba } = pixels;
  for (let y = 0; y < height; y++) {
    const sy0 = Math.floor((y * sh) / height);
    const sy1 = Math.max(sy0 + 1, Math.floor(((y + 1) * sh) / height));
    for (let x = 0; x < width; x++) {
      const sx0 = Math.floor((x * sw) / width);
      const sx1 = Math.max(sx0 + 1, Math.floor(((x + 1) * sw) / width));
      let r = 0;
      let g = 0;
      let b = 0;
      let a = 0;
      let count = 0;
      for (let sy = sy0; sy < Math.min(sy1, sh); sy++) {
        for (let sx = sx0; sx < Math.min(sx1, sw); sx++) {
          const at = (sy * sw + sx) * 4;
          r += rgba[at] ?? 0;
          g += rgba[at + 1] ?? 0;
          b += rgba[at + 2] ?? 0;
          a += rgba[at + 3] ?? 0;
          count += 1;
        }
      }
      const o = (y * width + x) * 4;
      out[o] = Math.round(r / Math.max(1, count));
      out[o + 1] = Math.round(g / Math.max(1, count));
      out[o + 2] = Math.round(b / Math.max(1, count));
      out[o + 3] = Math.round(a / Math.max(1, count));
    }
  }
  return { width, height, rgba: out };
}

// Fit inside cols x rows terminal cells: a cell is twice as tall as wide, so
// the pixel box is cols x (rows * 2).
export function fitToCells(pixels: Pixels, cols: number, rows: number): Pixels {
  const scale = Math.min(cols / pixels.width, (rows * 2) / pixels.height);
  const width = Math.max(1, Math.round(pixels.width * scale));
  const height = Math.max(1, Math.round(pixels.height * scale));
  return downsample(pixels, width, height);
}

export function toHalfBlocks(pixels: Pixels): PreviewRows {
  const { width, height, rgba } = pixels;
  const rows: PreviewRows = [];
  for (let y = 0; y < height; y += 2) {
    const row: HalfBlock[] = [];
    for (let x = 0; x < width; x++) {
      const top = (y * width + x) * 4;
      const bottomAt = Math.min(y + 1, height - 1) * width * 4 + x * 4;
      row.push({
        ch: "\u2580",
        fg: hex(rgba[top] ?? 0, rgba[top + 1] ?? 0, rgba[top + 2] ?? 0),
        bg: hex(rgba[bottomAt] ?? 0, rgba[bottomAt + 1] ?? 0, rgba[bottomAt + 2] ?? 0),
      });
    }
    rows.push(row);
  }
  return rows;
}

export async function loadPreview(
  path: string,
  cols: number = PREVIEW_COLS,
  rows: number = PREVIEW_ROWS,
): Promise<PreviewRows | null> {
  const pixels = await decodeImage(path);
  if (pixels === null) return null;
  return toHalfBlocks(fitToCells(pixels, cols, rows));
}
