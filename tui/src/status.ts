// Status line text: the four facts docs/08-tui.md says must always be visible.
//
// Pure: state in, one line out. Each fact has a wire source (ready for the
// approval mode and the isolation, `taint` for TAINTED, `budget` for what is
// left), so nothing here is inferred from a config the client cannot read.

import type { UiState } from "./state/ui.ts";

// The working line's label: "working" until the clock knows when the turn
// started, then "working | Ns" -- a long tool call reads as progress instead
// of a hang, the same elapsed count Hermes shows beside its spinner.
export function workingText(ui: UiState, sep = "|"): string {
  if (ui.busySince === null || ui.now < ui.busySince) return "working";
  const seconds = Math.floor((ui.now - ui.busySince) / 1000);
  return `working ${sep} ${seconds}s`;
}

// Footer text, pi-style: session, then the four facts docs/08 requires
// (approval with AUTO marked, isolation, tokens left, TAINTED), then the
// model. `sep` is the glyph table's separator ("|" in ASCII, a middle dot in
// UTF-8 terminals), so the same facts read the same on every tier.
export function statusLine(ui: UiState, sep = "|", width?: number): string {
  // drop: lower is dropped earlier when the terminal is too narrow. approval
  // and TAINTED are 100+: a phone screen loses the model name before it loses
  // the fact that a turn runs unattended or data from the network touched it.
  type Part = { text: string; drop: number };
  const parts: Part[] = [];
  if (ui.session !== "") parts.push({ text: ui.session, drop: 40 });
  if (ui.approval !== "") {
    // `auto` is marked, not hidden: unattended runs must not look like the
    // mode that asks first.
    parts.push({
      text: ui.approval === "auto" ? "approval: AUTO (unattended)" : `approval: ${ui.approval}`,
      drop: 100,
    });
  }
  if (ui.isolation !== "") parts.push({ text: `isolation: ${ui.isolation}`, drop: 30 });
  if (ui.tokensLeft !== null) parts.push({ text: `tokens left: ${ui.tokensLeft}`, drop: 20 });
  if (ui.scroll > 0) parts.push({ text: `scroll -${ui.scroll}`, drop: 50 });
  if (ui.tainted) parts.push({ text: "TAINTED", drop: 100 });
  if (ui.model !== "") parts.push({ text: ui.model, drop: 10 });
  const render = () => parts.map((part) => part.text).join(` ${sep} `);
  if (width !== undefined) {
    while (render().length > width) {
      let worst = -1;
      for (let i = 0; i < parts.length; i++) {
        if (parts[i].drop < 100 && (worst < 0 || parts[i].drop < parts[worst].drop)) worst = i;
      }
      if (worst < 0) break; // only the protected facts are left
      parts.splice(worst, 1);
    }
  }
  return render();
}
