// Status line text: the four facts docs/08-tui.md says must always be visible.
//
// Pure: state in, one line out. Each fact has a wire source (ready for the
// approval mode and the isolation, `taint` for TAINTED, `budget` for what is
// left), so nothing here is inferred from a config the client cannot read.

import type { UiState } from "./state/ui.ts";

// Top bar text: the wordmark, the session, the model. One line, only the
// parts the engine has named so far.
export function headerLine(ui: UiState): string {
  const parts = ["kraken"];
  if (ui.session !== "") parts.push(ui.session);
  if (ui.model !== "") parts.push(ui.model);
  return parts.join("  ");
}

export function statusLine(ui: UiState): string {
  const parts: string[] = [];
  if (ui.approval !== "") {
    // `auto` is marked, not hidden: unattended runs must not look like the
    // mode that asks first.
    parts.push(ui.approval === "auto" ? "approval: AUTO (unattended)" : `approval: ${ui.approval}`);
  }
  if (ui.isolation !== "") parts.push(`isolation: ${ui.isolation}`);
  if (ui.tokensLeft !== null) parts.push(`tokens left: ${ui.tokensLeft}`);
  if (ui.tainted) parts.push("TAINTED");
  return parts.join(" | ");
}
