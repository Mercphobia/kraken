// The pi-style two-line footer as plain text (cwd line + stats line), for
// the frame painter. The Ink renderer draws the same content with colours
// from its own palette.

export type FooterFacts = {
  cwd: string;
  branch: string;
  session: string;
  model: string;
  thinking: string;
  approval: string;
  isolation: string;
  tokensLeft: number | null;
  tokensLimit: number | null;
  costIn: number;
  costOut: number;
  usage: { prompt: number; completion: number; cacheRead: number; cacheWrite: number; toolCalls: number };
  tainted: boolean;
};

export function formatTokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

export function footerLines(info: FooterFacts, width: number, home: string): [string, string] {
  const shorten = (path: string): string => {
    if (home !== "" && path.startsWith(home)) return `~${path.slice(home.length)}`;
    return path;
  };
  const where = info.branch !== "" ? `${shorten(info.cwd)} (${info.branch})` : shorten(info.cwd);
  const cwdLine = info.session !== "" ? `${where} \u2022 session ${info.session}` : where;
  const parts: string[] = [];
  if (info.usage.prompt > 0) parts.push(`\u2191${formatTokens(info.usage.prompt)}`);
  if (info.usage.completion > 0) parts.push(`\u2193${formatTokens(info.usage.completion)}`);
  if (info.usage.cacheRead > 0) parts.push(`R${formatTokens(info.usage.cacheRead)}`);
  if (info.usage.cacheWrite > 0) parts.push(`W${formatTokens(info.usage.cacheWrite)}`);
  if (info.tokensLimit !== null && info.tokensLeft !== null && info.tokensLimit > 0) {
    const used = Math.max(0, info.tokensLimit - info.tokensLeft);
    parts.push(`${((used / info.tokensLimit) * 100).toFixed(1)}%/${formatTokens(info.tokensLimit)}`);
  } else if (info.tokensLeft !== null) {
    parts.push(`\u2193 ${info.tokensLeft} left`);
  }
  if (info.costIn > 0 || info.costOut > 0) {
    const cost =
      (info.usage.prompt / 1_000_000) * info.costIn +
      (info.usage.completion / 1_000_000) * info.costOut;
    parts.push(`$${cost.toFixed(3)}`);
  }
  if (info.approval !== "") parts.push(`approval ${info.approval}`);
  if (info.isolation !== "") parts.push(`isolation ${info.isolation}`);
  if (info.tainted) parts.push("TAINTED");
  const left = parts.join(" \u00b7 ");
  const model = info.model !== "" ? info.model : "no model";
  const level = info.thinking !== "" ? info.thinking : "off";
  const right = level === "off" ? `${model} \u2022 thinking off` : `${model} \u2022 ${level}`;
  const stats =
    left.length + right.length + 2 <= width
      ? `${left}${" ".repeat(Math.max(1, width - left.length - right.length))}${right}`
      : left !== ""
        ? left
        : right;
  return [cwdLine.slice(0, Math.max(0, width)), stats.slice(0, Math.max(0, width))];
}
