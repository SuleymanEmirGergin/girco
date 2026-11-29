import { test } from "node:test";
import assert from "node:assert/strict";
import { ageLabel, isStale, pctLabel, scoreLabel, trendPoints } from "./skor.ts";

const NOW = Date.parse("2026-11-29T12:00:00Z");
const ago = (ms: number) => new Date(NOW - ms).toISOString();

test("ageLabel", () => {
  assert.equal(ageLabel(ago(30_000), NOW), "az önce");
  assert.equal(ageLabel(ago(12 * 60_000), NOW), "12 dk önce");
  assert.equal(ageLabel(ago(3 * 3_600_000), NOW), "3 sa önce");
  assert.equal(ageLabel("bozuk", NOW), "–");
  assert.equal(ageLabel(undefined, NOW), "–");
});
test("isStale", () => {
  assert.equal(isStale(ago(34 * 60_000), NOW), false);
  assert.equal(isStale(ago(36 * 60_000), NOW), true);
  assert.equal(isStale(undefined, NOW), true);
});
test("pctLabel and scoreLabel", () => {
  assert.equal(pctLabel(null), "–"); assert.equal(pctLabel(0), "0%"); assert.equal(pctLabel(70), "70%");
  assert.equal(scoreLabel(null), "–"); assert.equal(scoreLabel(0), "0"); assert.equal(scoreLabel(66.666), "66.67"); assert.equal(scoreLabel(1), "1");
});
test("trendPoints", () => {
  assert.equal(trendPoints([{ passed: 1, total: 2 }], 100, 50), "");
  assert.equal(trendPoints([{ passed: 0, total: 10 }, { passed: 10, total: 10 }], 100, 50), "0,50 100,0");
  assert.doesNotMatch(trendPoints([{ passed: 0, total: 0 }, { passed: 0, total: 0 }], 100, 50), /NaN|Infinity/);
});
