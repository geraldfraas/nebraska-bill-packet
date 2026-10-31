"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Checklist = require("../checklist.js");

function doc(kind, ready, extra) {
  return Object.assign(
    {
      kind: kind,
      label: kind,
      status_label: ready ? "Ready" : "Not available",
      reason: ready ? "ok" : "gone",
      selectable: ready,
    },
    extra || {}
  );
}
const full = [
  doc("introduced", true),
  doc("statement_of_intent", true),
  doc("committee_statement", true),
  doc("fiscal_note", true),
];
const partial = [
  doc("introduced", true),
  doc("statement_of_intent", true),
  doc("committee_statement", false),
  doc("fiscal_note", false, { status_label: "Could not verify", reason: "timed out" }),
];

test("default selection is every ready document", () => {
  assert.deepEqual(Checklist.defaultSelection(partial), ["introduced", "statement_of_intent"]);
});

test("selection is returned in packet order regardless of click order", () => {
  const chosen = Checklist.normalizeSelection(full, ["fiscal_note", "introduced", "committee_statement"]);
  assert.deepEqual(chosen, ["introduced", "committee_statement", "fiscal_note"]);
});

test("introduced bill cannot be deselected and invalid kinds are dropped", () => {
  const chosen = Checklist.normalizeSelection(partial, ["fiscal_note", "bogus", "committee_statement"]);
  assert.deepEqual(chosen, ["introduced"]);
  assert.deepEqual(Checklist.normalizeSelection(full, []), ["introduced"]);
});

test("complete packet needs no acknowledgment", () => {
  const result = Checklist.evaluate(full, Checklist.defaultSelection(full), false);
  assert.equal(result.needsAcknowledgment, false);
  assert.equal(result.canGenerate, true);
  assert.deepEqual(result.omitted, []);
});

test("partial packet is blocked until acknowledged and lists reasons", () => {
  const selection = Checklist.defaultSelection(partial);
  const blocked = Checklist.evaluate(partial, selection, false);
  assert.equal(blocked.canGenerate, false);
  assert.equal(blocked.needsAcknowledgment, true);
  assert.deepEqual(blocked.omitted.map((o) => o.kind), ["committee_statement", "fiscal_note"]);
  assert.equal(blocked.omitted[1].why, "timed out");
  assert.equal(blocked.omitted[1].status_label, "Could not verify");
  assert.equal(Checklist.evaluate(partial, selection, true).canGenerate, true);
});

test("deselecting a ready optional document counts as an omission", () => {
  const result = Checklist.evaluate(full, ["introduced"], false);
  assert.equal(result.canGenerate, false);
  assert.equal(result.omitted.length, 3);
  assert.equal(result.omitted[0].why, "You chose not to include it.");
});

test("missing introduced bill blocks generation even when acknowledged", () => {
  const docs = [doc("introduced", false), doc("statement_of_intent", true)];
  const result = Checklist.evaluate(docs, ["statement_of_intent"], true);
  assert.equal(result.canGenerate, false);
  assert.deepEqual(result.chosen, ["statement_of_intent"]);
  assert.match(result.blocker, /introduced bill/);
});

test("only Legislature https links are linkable", () => {
  assert.equal(Checklist.isLegislatureUrl("https://nebraskalegislature.gov/FloorDocs/109/PDF/Intro/LB966.pdf"), true);
  assert.equal(Checklist.isLegislatureUrl("javascript:alert(1)"), false);
  assert.equal(Checklist.isLegislatureUrl("https://nebraskalegislature.gov.evil.test/x"), false);
  assert.equal(Checklist.isLegislatureUrl(null), false);
});

test("ordinals match the packet filename rules", () => {
  const names = ["101", "102", "103", "109", "111", "112", "113", "121"].map(Checklist.ordinal);
  assert.deepEqual(names, ["101st", "102nd", "103rd", "109th", "111th", "112th", "113th", "121st"]);
});
