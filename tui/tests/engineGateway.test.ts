// gatewayEngine: the JSON-RPC transport (Hermes shape) mapped onto the wire
// events the UI reducer already knows.

import { test } from "node:test";
import assert from "node:assert/strict";

import { gatewayEngine, wireEventFromGateway } from "../src/engineGateway.ts";
import type { GatewayOptions, GatewayPayload, GatewayTransport } from "../src/gateway.ts";
import type { WireEvent } from "../src/wire.ts";

test("gateway notifications map to the wire events the reducer knows", () => {
  assert.deepEqual(
    wireEventFromGateway("session.info", {
      version: "0.1.0",
      model: "m",
      session: "s1",
      approval: "ask",
      isolation: "none",
      cwd: "/w",
    }),
    {
      t: "ready",
      version: "0.1.0",
      model: "m",
      session: "s1",
      approval: "ask",
      isolation: "none",
      cwd: "/w",
    },
  );
  assert.deepEqual(wireEventFromGateway("message.delta", { turn: "t1", text: "hi" }), {
    t: "delta",
    turn: "t1",
    text: "hi",
  });
  assert.deepEqual(wireEventFromGateway("thinking.delta", { turn: "t1", text: "why" }), {
    t: "delta",
    turn: "t1",
    text: "why",
    channel: "reasoning",
  });
  assert.deepEqual(
    wireEventFromGateway("tool.start", {
      call_id: "c1",
      name: "read",
      summary: "read a.txt",
      risk: "read",
    }),
    { t: "tool.call", call_id: "c1", name: "read", summary: "read a.txt", risk: "read" },
  );
  assert.deepEqual(wireEventFromGateway("tool.complete", { call_id: "c1", ok: true, text: "x", ms: 4 }), {
    t: "tool.result",
    call_id: "c1",
    ok: true,
    text: "x",
    ms: 4,
  });
  assert.deepEqual(wireEventFromGateway("message.complete", { turn: "t1", answer: "a", ms: 2, reason: "stop" }), {
    t: "turn.end",
    turn: "t1",
    answer: "a",
    ms: 2,
    reason: "stop",
  });
  assert.deepEqual(
    wireEventFromGateway("approval.request", {
      call_id: "c1",
      summary: "s",
      reason: "r",
      diff: ["+a"],
      timeout_s: 5,
    }),
    { t: "approval.request", call_id: "c1", summary: "s", reason: "r", diff: ["+a"], timeout_s: 5 },
  );
  assert.deepEqual(wireEventFromGateway("session.switched", { session: "s2", cleared: true }), {
    t: "session.switched",
    session: "s2",
    cleared: true,
  });
  assert.equal(wireEventFromGateway("something.else", {}), null);
});

type FakeGateway = {
  make: (options: GatewayOptions) => GatewayTransport;
  calls: Array<{ method: string; params: GatewayPayload }>;
  options: () => GatewayOptions | null;
  closed: () => boolean;
};

function fakeGateway(): FakeGateway {
  const calls: Array<{ method: string; params: GatewayPayload }> = [];
  let options: GatewayOptions | null = null;
  let closed = false;
  return {
    make: (opts) => {
      options = opts;
      return {
        request: (method, params = {}) => {
          calls.push({ method, params });
          return Promise.resolve({ ok: true, code: 0, stdout: "out", stderr: "" });
        },
        close: () => {
          closed = true;
        },
      };
    },
    calls,
    options: () => options,
    closed: () => closed,
  };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("prompt, slash, cancel and shutdown become gateway requests", async () => {
  const fake = fakeGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make);
  const events: WireEvent[] = [];
  engine.onEvent((event) => events.push(event));
  engine.send({ t: "prompt", text: "hi" });
  engine.send({ t: "slash", command: "verify", args: "" });
  engine.send({ t: "cancel" });
  await settle();
  assert.deepEqual(fake.calls[0], { method: "prompt.send", params: { text: "hi" } });
  assert.deepEqual(fake.calls[1], { method: "slash.exec", params: { command: "verify", args: "" } });
  assert.deepEqual(fake.calls[2], { method: "cancel", params: {} });
  const slash = events.find((event) => event.t === "slash.result");
  assert.ok(slash !== undefined && slash.stdout === "out" && slash.ok === true);
  engine.send({ t: "shutdown" });
  await settle();
  assert.deepEqual(fake.calls[3], { method: "shutdown", params: {} });
  assert.equal(fake.closed(), true);
});

test("the approval answer resolves the waiting server request", async () => {
  const fake = fakeGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make);
  const events: WireEvent[] = [];
  engine.onEvent((event) => events.push(event));
  const options = fake.options();
  assert.ok(options !== null);
  const pending = options.onRequest("srv-1", "approval", {
    call_id: "c1",
    summary: "write x",
    reason: "risk high",
    diff: ["+a"],
  });
  assert.equal(events.length, 1);
  assert.equal(events[0].t, "approval.request");
  engine.send({ t: "approval", intent: "session", call_id: "c1" });
  assert.deepEqual(await pending, { intent: "session" });
});

type RecoverableGateway = {
  make: (options: GatewayOptions) => GatewayTransport;
  clients: Array<{ options: GatewayOptions; transport: GatewayTransport }>;
};

function recoverableGateway(): RecoverableGateway {
  const clients: Array<{ options: GatewayOptions; transport: GatewayTransport }> = [];
  const make = (options: GatewayOptions): GatewayTransport => {
    const transport: GatewayTransport = {
      request: (method) => {
        if (method === "events.since") {
          return Promise.resolve({
            events: [
              { seq: 6, event: "message.delta", payload: { turn: "t1", text: "missed" } },
            ],
            seq: 6,
          });
        }
        return Promise.resolve({ ok: true, code: 0, stdout: "", stderr: "" });
      },
      close: () => {},
    };
    clients.push({ options, transport });
    return transport;
  };
  return { make, clients };
}

test("a dead gateway is respawned and the missed notifications are replayed", async () => {
  const fake = recoverableGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make, {
    attempts: 3,
    windowMs: 1000,
    delayMs: 5,
  });
  const events: WireEvent[] = [];
  const closes: Array<number | null> = [];
  engine.onEvent((event) => events.push(event));
  engine.onClose((code) => closes.push(code));
  const first = fake.clients[0];
  assert.ok(first !== undefined);
  first.options.onEvent("message.delta", { turn: "t1", text: "seen" }, 5);
  first.options.onClose(1);
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.equal(fake.clients.length, 2, "the engine respawned the gateway");
  assert.equal(closes.length, 0, "a recoverable close is not reported as fatal");
  const texts = events
    .filter((event): event is Extract<WireEvent, { t: "delta" }> => event.t === "delta")
    .map((event) => event.text);
  assert.deepEqual(texts, ["seen", "missed"]);
});

test("after the recovery budget is spent the close reaches the client", async () => {
  const fake = recoverableGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make, {
    attempts: 2,
    windowMs: 1000,
    delayMs: 2,
  });
  const closes: Array<number | null> = [];
  engine.onClose((code) => closes.push(code));
  const settle = () => new Promise((resolve) => setTimeout(resolve, 15));
  fake.clients[0]?.options.onClose(1);
  await settle();
  assert.equal(fake.clients.length, 2);
  fake.clients[1]?.options.onClose(2);
  await settle();
  assert.equal(fake.clients.length, 3);
  fake.clients[2]?.options.onClose(3);
  await settle();
  assert.equal(fake.clients.length, 3, "no respawn past the budget");
  assert.deepEqual(closes, [3]);
});
test("a clarify request emits a question event and the answer resolves it", async () => {
  const fake = fakeGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make);
  const events: WireEvent[] = [];
  engine.onEvent((event) => events.push(event));
  const options = fake.options();
  assert.ok(options !== null);
  const pending = options.onRequest("srv-7", "clarify", {
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
  });
  assert.equal(events.length, 1);
  assert.deepEqual(events[0], {
    t: "question.request",
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
  });
  engine.send({ t: "question", id: "q1", answer: "prod" });
  assert.deepEqual(await pending, { answer: "prod" });
});

test("a prompt with images sends them on prompt.send", () => {
  const fake = fakeGateway();
  const engine = gatewayEngine(["kraken", "gateway"], fake.make);
  engine.send({ t: "prompt", text: "what is this", images: ["shot.png"] });
  assert.deepEqual(fake.calls[0], {
    method: "prompt.send",
    params: { text: "what is this", images: ["shot.png"] },
  });
  engine.send({ t: "prompt", text: "plain" });
  assert.deepEqual(fake.calls[1], { method: "prompt.send", params: { text: "plain" } });
});
