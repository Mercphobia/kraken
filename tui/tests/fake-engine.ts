// A wire-faithful stand-in engine for the e2e test.
//
// The real stdio server does not run turns yet (kraken/server.py says so
// itself: a prompt gets an honest "no provider configured" error), so the
// client's pipe contract -- answer in, journal written, no escapes -- is
// exercised against this engine, which speaks the same NDJSON shapes
// kraken/wire.py defines and journals each turn to $FAKE_JOURNAL as JSONL.

import { appendFileSync } from "node:fs";
import { createInterface } from "node:readline";

const journalPath = process.env.FAKE_JOURNAL ?? "";
let turnCount = 0;

function emit(event: Record<string, unknown>): void {
  process.stdout.write(JSON.stringify({ ...event }) + "\n");
}

emit({ t: "ready", version: "0.0.0-test", model: "fake", session: "e2e" });

const lines = createInterface({ input: process.stdin });
for await (const line of lines) {
  const request = JSON.parse(line) as { t: string; text?: string };
  if (request.t === "shutdown") break;
  if (request.t === "prompt") {
    turnCount++;
    const turn = `t${turnCount}`;
    const answer = `echo: ${request.text ?? ""}`;
    emit({ t: "turn.start", turn, prompt: request.text ?? "" });
    emit({ t: "delta", turn, text: answer });
    emit({ t: "turn.end", turn, answer, ms: 1 });
    if (journalPath !== "") {
      appendFileSync(journalPath, JSON.stringify({ turn, prompt: request.text ?? "", answer }) + "\n");
    }
  }
}
