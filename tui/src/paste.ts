// Paste sections: a pasted block folds into one placeholder line in the
// draft so a long paste does not flood the editor, and on submit the
// placeholder is replaced by the text it stood for. Pure data, so the fold
// and the expansion are testable without a terminal.

export type PasteSection = { token: string; text: string };

// why: one Enter arrives as one newline, so a block is 3+ lines and enough
// characters that drawing it inline would take the whole screen; a single
// line only folds past 400 characters.
export const PASTE_MIN_LINES = 3;
export const PASTE_MIN_CHARS = 80;
export const PASTE_ONE_LINE_CHARS = 400;

export function looksLikePaste(text: string): boolean {
  // Escape sequences are keys (arrows, Ctrl chords), never a paste.
  if (text.includes("\x1b")) return false;
  const lines = text.split("\n").length;
  if (lines >= PASTE_MIN_LINES && text.length >= PASTE_MIN_CHARS) return true;
  return text.length >= PASTE_ONE_LINE_CHARS;
}

export function foldPaste(
  text: string,
  sections: PasteSection[],
): { token: string; sections: PasteSection[] } {
  const body = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const lines = body.split("\n").length;
  let number = sections.length + 1;
  let token = `[paste #${number}: ${lines} lines]`;
  while (sections.some((section) => section.token === token)) {
    number += 1;
    token = `[paste #${number}: ${lines} lines]`;
  }
  return { token, sections: [...sections, { token, text: body }] };
}

export function expandPastes(text: string, sections: PasteSection[]): string {
  let out = text;
  for (const section of sections) out = out.split(section.token).join(section.text);
  return out;
}
