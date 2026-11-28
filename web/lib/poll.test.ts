import { test } from "node:test";
import assert from "node:assert/strict";
import { newSignals, nextPollDelay, prefersStill } from "./poll.ts";

test("nextPollDelay backs off from 5 s to a 60 s cap", () => {
  assert.equal(nextPollDelay(0), 5000);
  assert.equal(nextPollDelay(1), 10000);
  assert.equal(nextPollDelay(9), 60000);
});
test("prefersStill: no WebGL -> static, reduced motion -> still, else live", () => {
  assert.equal(prefersStill(false, false), "static");
  assert.equal(prefersStill(true, true), "still");
  assert.equal(prefersStill(false, true), "live");
});
test("newSignals keeps only unseen ids, oldest first", () => {
  assert.deepEqual(newSignals(new Set(["a"]), [{ id: "b", kind: "out" }, { id: "a", kind: "sale" }]), [{ id: "b", kind: "out" }]);
  assert.deepEqual(newSignals(new Set(), [{ id: "c", kind: "in" }, { id: "b", kind: "out" }]).map((s) => s.id), ["b", "c"]);
});
