// Wire codec (docs/04-wire.md): NDJSON lines validated against the same
// shapes the engine's wire module defines. A line that does not match is
// refused as data (null), never guessed at -- the same rule the engine
// applies to requests.

import { test } from "node:test";
import assert from "node:assert/strict";

import { parseEvent, serializeRequest } from "../src/wire.ts";

test("parseEvent accepts every engine event shape", () => {
  const lines = [
    '{"t":"ready","version":"0.1.0","model":"echo","session":"s1"}',
    '{"t":"turn.start","turn":"t1","prompt":"hi"}',
    '{"t":"delta","turn":"t1","text":"yo"}',
    '{"t":"tool.call","call_id":"c1","name":"read","summary":"read a","risk":"low"}',
    '{"t":"tool.result","call_id":"c1","ok":true,"text":"x","ms":3}',
    '{"t":"approval.request","call_id":"c1","summary":"run","reason":"risk"}',
    '{"t":"turn.end","turn":"t1","answer":"yo","ms":9}',
    '{"t":"error","where":"engine","message":"nope","fatal":false}',
    '{"t":"budget","kind":"turns","count":1,"limit":10}',
    '{"t":"slash.result","ok":true,"code":0,"stdout":"out","stderr":""}',
  ];
  for (const line of lines) {
    const event = parseEvent(line);
    assert.ok(event !== null, line);
    assert.equal(event.t, JSON.parse(line).t);
  }
});

test("delta accepts an optional channel and refuses a non-string one", () => {
  const reasoning = parseEvent('{"t":"delta","turn":"t1","text":"x","channel":"reasoning"}');
  assert.ok(reasoning !== null);
  assert.equal(reasoning.t === "delta" ? reasoning.channel : null, "reasoning");
  assert.equal(parseEvent('{"t":"delta","turn":"t1","text":"x","channel":7}'), null);
});

test("turn.end accepts a reason and refuses a non-string one", () => {
  const ended = parseEvent('{"t":"turn.end","turn":"t1","answer":"","ms":1,"reason":"cancelled"}');
  assert.ok(ended !== null);
  assert.equal(ended.t === "turn.end" ? ended.reason : null, "cancelled");
  assert.equal(
    parseEvent('{"t":"turn.end","turn":"t1","answer":"","ms":1,"reason":3}'),
    null,
  );
});

test("parseEvent refuses malformed and foreign lines", () => {
  assert.equal(parseEvent("not json"), null);
  assert.equal(parseEvent('{"t":"mystery","x":1}'), null);
  assert.equal(parseEvent('{"version":"0.1.0"}'), null); // no t at all
  assert.equal(parseEvent('{"t":"delta","turn":"t1"}'), null); // missing text
  assert.equal(parseEvent('{"t":"tool.result","call_id":"c1","ok":"yes","text":"x","ms":1}'), null);
  assert.equal(parseEvent("[1,2,3]"), null);
  assert.equal(parseEvent(""), null);
});

test("serializeRequest emits one NDJSON object per request kind", () => {
  assert.equal(serializeRequest({ t: "prompt", text: "hi" }), '{"t":"prompt","text":"hi"}');
  assert.deepEqual(JSON.parse(serializeRequest({ t: "slash", command: "model", args: "" })), {
    t: "slash",
    command: "model",
    args: "",
  });
  assert.deepEqual(JSON.parse(serializeRequest({ t: "approval", intent: "approve", call_id: "c1" })), {
    t: "approval",
    intent: "approve",
    call_id: "c1",
  });
  assert.deepEqual(JSON.parse(serializeRequest({ t: "cancel" })), { t: "cancel" });
  assert.deepEqual(JSON.parse(serializeRequest({ t: "shutdown" })), { t: "shutdown" });
});

test("parseEvent accepts a taint event and refuses one without the fields", () => {
  const tainted = parseEvent('{"t":"taint","on":true,"tool":"fetch","call_id":"c3"}');
  assert.deepEqual(tainted, { t: "taint", on: true, tool: "fetch", call_id: "c3" });
  assert.equal(parseEvent('{"t":"taint","on":"yes","tool":"fetch","call_id":"c3"}'), null);
  assert.equal(parseEvent('{"t":"taint","on":true}'), null);
});

test("parseEvent reads the status-line fields and refuses a wrong type", () => {
  const ready = parseEvent(
    '{"t":"ready","version":"0.1.0","model":"m","session":"s1","approval":"auto","isolation":"none"}',
  );
  assert.deepEqual(ready, {
    t: "ready",
    version: "0.1.0",
    model: "m",
    session: "s1",
    approval: "auto",
    isolation: "none",
  });
  // Absent fields stay acceptable: an older engine is still a valid engine.
  assert.notEqual(parseEvent('{"t":"ready","version":"0.1.0","model":"m","session":"s1"}'), null);
  assert.equal(
    parseEvent('{"t":"ready","version":"0.1.0","model":"m","session":"s1","approval":1}'),
    null,
  );

  const budget = parseEvent('{"t":"budget","kind":"tokens","count":120,"limit":1000,"remaining":880}');
  assert.deepEqual(budget, { t: "budget", kind: "tokens", count: 120, limit: 1000, remaining: 880 });
  assert.equal(
    parseEvent('{"t":"budget","kind":"tokens","count":120,"limit":1000,"remaining":"lots"}'),
    null,
  );
});

test("an approval request may carry a path and diff lines", () => {
  const line =
    '{"t":"approval.request","call_id":"c1","summary":"write x","reason":"outside_workspace","path":"x.txt","diff":["--- a/x.txt","+hi"]}';
  const event = parseEvent(line);
  assert.ok(event && event.t === "approval.request");
  const request = event as { path?: string; diff?: string[] };
  assert.equal(request.path, "x.txt");
  assert.deepEqual(request.diff, ["--- a/x.txt", "+hi"]);
  assert.equal(parseEvent('{"t":"approval.request","call_id":"c1","summary":"s","reason":"r","diff":[1]}'), null);
});

test("an approval request carries the timeout the engine enforces", () => {
  const event = parseEvent(
    '{"t":"approval.request","call_id":"c1","summary":"s","reason":"r","timeout_s":300}',
  );
  assert.ok(event && event.t === "approval.request");
  assert.equal((event as { timeout_s?: number }).timeout_s, 300);
  assert.equal(
    parseEvent('{"t":"approval.request","call_id":"c1","summary":"s","reason":"r","timeout_s":"5"}'),
    null,
  );
});
