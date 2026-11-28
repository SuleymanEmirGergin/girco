import { test } from "node:test";
import assert from "node:assert/strict";
import { heroMoney, levelOf, matchLabel, money, nextMilestone, pct } from "./format.ts";

test("money", () => { assert.equal(money(12450, "USD"), "12.450 USD"); });
test("heroMoney mixed currency never invents net", () => {
  const h = heroMoney({ net: null, byCur: [{ currency: "USD", revenue: 1000 }, { currency: "EUR", revenue: 500 }], spend: 12.5 });
  assert.equal(h.label, "Brüt gelir"); assert.match(h.value, /1\.000 USD \+ 500 EUR/); assert.match(h.sub, /12[.,]50/);
});
test("heroMoney net", () => { assert.equal(heroMoney({ net: 950, byCur: [{ currency: "USD", revenue: 1000 }], spend: 50 }).label, "Net kâr"); });
test("levelOf and nextMilestone", () => {
  assert.equal(levelOf(null), 1); assert.equal(levelOf(0.8), 1); assert.equal(levelOf(0.58), 5); assert.equal(levelOf(0), 10);
  assert.equal(nextMilestone(0), 10); assert.equal(nextMilestone(10), 20); assert.equal(nextMilestone(19), 20);
});
test("pct", () => { assert.equal(pct(null), "–"); assert.equal(pct(0.421), "42%"); });
test("matchLabel", () => {
  assert.equal(matchLabel("requested"), "Başvuruldu"); assert.equal(matchLabel("approved"), "Organizatör onayladı");
  assert.equal(matchLabel("rejected"), "Reddedildi"); assert.equal(matchLabel("failed"), null); assert.equal(matchLabel(undefined), null);
});
