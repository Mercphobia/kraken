// Status line text: the four facts docs/08-tui.md says must always be visible.
//
// Pure: state in, one line out. Each fact has a wire source (ready for the
// approval mode and the isolation, `taint` for TAINTED, `budget` for what is
// left), so nothing here is inferred from a config the client cannot read.

import type { UiState } from "./state/ui.ts";

// Footer text, pi-style: session, then the four facts docs/08 requires
// (approval with AUTO marked, isolation, tokens left, TAINTED), then the
// model. `sep` is the glyph table's separator ("|" in ASCII, a middle dot in
// UTF-8 terminals), so the same facts read the same on every tier.
export function statusLine(ui: UiState, sep = "|"): string {
  const parts: string[] = [];
  if (ui.session !== "") parts.push(ui.session);
  if (ui.approval !== "") {
    // `auto` is marked, not hidden: unattended runs must not look like the
    // mode that asks first.
    parts.push(ui.approval === "auto" ? "approval: AUTO (unattended)" : `approval: ${ui.approval}`);
  }
  if (ui.isolation !== "") parts.push(`isolation: ${ui.isolation}`);
  if (ui.tokensLeft !== null) parts.push(`tokens left: ${ui.tokensLeft}`);
  if (ui.tainted) parts.push("TAINTED");
  if (ui.model !== "") parts.push(ui.model);
  return parts.join(` ${sep} `);
}
