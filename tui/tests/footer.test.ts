// The pi-style footer text shared by the frame painter and the Ink view.

import { test } from "node:test";
import assert from "node:assert/strict";

import { footerLines, formatTokens, type FooterFacts } from "../src/footer.ts";

function facts(overrides: Partial<FooterFacts> = {}): FooterFacts {
  return {
    cwd: "/home/u/proj",
    branch: "main",
    session: "s1",
    model: "deepseek-v4.1",
    thinking: "off",
    approval: "ask",
    isolation: "none",
    tokensLeft: 8000,
    tokensLimit: 10000,
    costIn: 3,
    costOut: 15,
    usage: { prompt: 1_000_000, completion: 100_000, cacheRead: 0, cacheWrite: 0, toolCalls: 1 },
    tainted: false,
    ...overrides,
  };
}

test("formatTokens rounds thousands and millions like pi", () => {
  assert.equal(formatTokens(340), "340");
  assert.equal(formatTokens(1200), "1.2k");
  assert.equal(formatTokens(1_500_000), "1.5M");
});

test("footerLines builds the cwd line and the stats line right-aligns the model", () => {
  const [cwdLine, stats] = footerLines(facts(), 100, "/home/u");
  assert.equal(cwdLine, "~/proj (main) \u2022 session s1");
  assert.ok(
    stats.startsWith("\u21911.0M \u00b7 \u2193100.0k \u00b7 20.0%/10.0k \u00b7 $4.500 \u00b7 approval ask \u00b7 isolation none"),
    stats,
  );
  assert.ok(stats.trimEnd().endsWith("deepseek-v4.1 \u2022 thinking off"), stats);
  assert.ok(stats.length <= 100, String(stats.length));
});

test("a narrow footer keeps the stats left and drops the model first", () => {
  const [, stats] = footerLines(facts(), 30, "/home/u");
  assert.equal(stats.includes("deepseek"), false);
  assert.ok(stats.length <= 30);
});

test("tainted text and an explicit thinking level show up", () => {
  const [line1, stats] = footerLines(facts({ tainted: true, thinking: "high", branch: "" }), 110, "/home/u");
  assert.equal(line1, "~/proj \u2022 session s1");
  assert.ok(stats.includes("TAINTED"), stats);
  assert.ok(stats.trimEnd().endsWith("deepseek-v4.1 \u2022 high"), stats);
});
