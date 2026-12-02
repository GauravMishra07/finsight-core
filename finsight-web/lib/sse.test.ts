// Run: node --test lib/sse.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseSSE } from "./sse.ts";

test("parseSSE returns complete events, skips pings and keeps the partial tail", () => {
  const { events, rest } = parseSSE(': ping\n\ndata: {"a":1}\n\ndata: {"b":2}\r\n\r\ndata: {"c"');
  assert.deepEqual(events, [{ a: 1 }, { b: 2 }]);
  assert.equal(rest, 'data: {"c"');
  assert.deepEqual(parseSSE(rest + ":3}\n\n").events, [{ c: 3 }]);
});
