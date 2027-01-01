// OSC 133 shell-integration zones: terminal markers pi wraps its messages in.
// A marks the prompt start, B the prompt end (command start), C the end of
// the output. Terminals that understand them (iTerm2, WezTerm, kitty,
// Ghostty) let the shell jump between prompts and know where output began.
//
// The frame client writes A when it sends a prompt and B+C when the turn
// ends; the Ink renderer cannot carry them inside <Text> (Ink strips
// control sequences that are not SGR), so they ride the client's own stdout
// writes around the frame instead.

export const OSC133_ZONE_START = "\x1b]133;A\x07";
export const OSC133_ZONE_END = "\x1b]133;B\x07";
export const OSC133_ZONE_FINAL = "\x1b]133;C\x07";

export function zoneStart(): string {
  return OSC133_ZONE_START;
}

export function zoneEnd(): string {
  return `${OSC133_ZONE_END}${OSC133_ZONE_FINAL}`;
}
