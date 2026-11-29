import { test } from "node:test";
import assert from "node:assert/strict";
import { CITIES, cityOf, dailySeries, goalOf, hash32, normRegion } from "./stage.ts";

test("CITIES has the 22 globe cities", () => { assert.equal(CITIES.length, 22); });
test("cityOf uses persona.city when it names a known city", () => {
  assert.deepEqual(cityOf({ city: "London" }, "EU", "L0001"), { city: "Londra", inferred: false });
});
test("cityOf reads persona.location", () => {
  assert.deepEqual(cityOf({ location: "Munich, Germany" }, "US", "L1"), { city: "Münih", inferred: false });
});
test("cityOf reads persona.location.city from the organizer shape", () => {
  const p = { location: { city: "Zurich", state: "ZH", country: "Switzerland", time_zone: "Europe/Zurich" } };
  assert.deepEqual(cityOf(p, "US", "L1"), { city: "Zürih", inferred: false });
  assert.deepEqual(cityOf({ location: { city: "Houston" } }, "US", "L1"), { city: "Austin", inferred: false });
  assert.equal(cityOf({ location: { city: "Sydney" } }, "other", "L1").inferred, true);
  assert.deepEqual(cityOf({ city: "München" }, "EU", "L1"), { city: "Münih", inferred: false });
  assert.deepEqual(cityOf({ city: "Zürich" }, "EU", "L1"), { city: "Zürih", inferred: false });
});
test("cityOf is deterministic and stays in the region pool", () => {
  const a = cityOf({}, "US", "L0042"), b = cityOf({}, "US", "L0042");
  assert.deepEqual(a, b); assert.equal(a.inferred, true);
  assert.equal(CITIES.find(c => c.name === a.city)!.region, "US");
});
test("cityOf falls back to all cities for an unknown region and odd ids", () => {
  const r = cityOf({ location: 42 }, "Mars", "L/ü ?#1");
  assert.ok(CITIES.some(c => c.name === r.city));
});
test("normRegion and hash32", () => {
  assert.equal(normRegion("United States"), "US"); assert.equal(normRegion("uk"), "EU"); assert.equal(normRegion("Mars"), "other");
  assert.equal(hash32(""), 0x811c9dc5); assert.equal(hash32("a"), 0xe40c292c);
});
test("goalOf", () => { assert.equal(goalOf(0), 0); assert.equal(goalOf(1), 1); assert.equal(goalOf(120), 36); });
test("dailySeries empty and out of range", () => {
  assert.deepEqual(dailySeries([]), Array(21).fill(0));
  assert.deepEqual(dailySeries([{ sim_day: 0, v: 5 }, { sim_day: 22, v: 5 }, { sim_day: 2, v: 1 }, { sim_day: 2, v: 2 }]).slice(0, 3), [0, 3, 0]);
});
