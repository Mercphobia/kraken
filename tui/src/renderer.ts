// Renderer selection: React + Ink is the default (Hermes shape);
// KRAKEN_TUI_RENDERER=frame (or cell / classic) keeps the built-in cell
// painter. Anything else -- including an unset variable -- means Ink.

export function inkRendererWanted(env: Record<string, string | undefined>): boolean {
  const value = (env.KRAKEN_TUI_RENDERER ?? "").trim().toLowerCase();
  return value !== "frame" && value !== "cell" && value !== "classic";
}
