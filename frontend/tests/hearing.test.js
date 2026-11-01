"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Rules = require("../hearing.js");

const LABELS = ["Introduced bill", "Statement of intent", "Committee statement", "Fiscal note (newest)"];
const KINDS = ["introduced", "statement_of_intent", "committee_statement", "fiscal_note"];

function documents(statuses) {
  return KINDS.map((kind, index) => ({
    kind,
    label: LABELS[index],
    status_label: statuses[index],
    selectable: statuses[index] === "Ready",
    required: kind === "introduced",
    reason: statuses[index] === "Ready" ? "ok" : "Not there.",
  }));
}

function bill(id, label, statuses) {
  return {
    label,
    document_id: id,
    is_bill: true,
    duplicate: false,
    retrieved: true,
    problem: "",
    documents: documents(statuses || ["Ready", "Ready", "Not available", "Ready"]),
  };
}

const FAILED = {
  label: "LB9",
  document_id: "9",
  is_bill: true,
  duplicate: false,
  retrieved: false,
  problem: "Could not read the bill: HTTP 503",
  documents: [],
};
const APPOINTMENT = { label: "Appointment", document_id: null, is_bill: false, duplicate: false, documents: [] };

test("everything ready, committee statement not yet written: no acknowledgment needed", () => {
  const items = [bill("1", "LB1"), APPOINTMENT, bill("2", "LB2")];
  const result = Rules.evaluate(items, Rules.defaultSelection(items), false);
  assert.deepEqual(result.chosen, {
    1: ["introduced", "statement_of_intent", "fiscal_note"],
    2: ["introduced", "statement_of_intent", "fiscal_note"],
  });
  assert.equal(result.needsAcknowledgment, false);
  assert.equal(result.canGenerate, true);
  assert.equal(result.includedBills, 2);
});

test("a missing fiscal note needs acknowledgment", () => {
  const items = [bill("1", "LB1", ["Ready", "Ready", "Not available", "Could not verify"])];
  const selection = Rules.defaultSelection(items);
  const blocked = Rules.evaluate(items, selection, false);
  assert.equal(blocked.canGenerate, false);
  assert.equal(blocked.needsAcknowledgment, true);
  assert.match(blocked.omitted[0], /LB1: Fiscal note \(newest\)/);
  assert.equal(Rules.evaluate(items, selection, true).canGenerate, true);
});

test("deselecting an optional document is an omission; the introduced bill cannot be deselected", () => {
  const items = [bill("1", "LB1")];
  let selection = Rules.defaultSelection(items);
  selection = Rules.withKind(items[0], selection, "statement_of_intent", false);
  selection = Rules.withKind(items[0], selection, "introduced", false);
  const result = Rules.evaluate(items, selection, false);
  assert.deepEqual(result.chosen["1"], ["introduced", "fiscal_note"]);
  assert.match(result.omitted[0], /You chose not to include it/);
  assert.equal(result.canGenerate, false);
});

test("leaving out a whole bill is disclosed and sends no selection for it", () => {
  const items = [bill("1", "LB1"), bill("2", "LB2")];
  const selection = Rules.withBill(items[1], Rules.defaultSelection(items), false);
  const result = Rules.evaluate(items, selection, true);
  assert.deepEqual(Object.keys(result.chosen), ["1"]);
  assert.match(result.omitted[0], /LB2 \(whole bill\)/);
  assert.equal(result.canGenerate, true);
});

test("a bill that failed to collect is disclosed with its reason and cannot be selected", () => {
  const items = [bill("1", "LB1"), FAILED];
  const selection = Rules.defaultSelection(items);
  assert.equal(selection["9"], undefined);
  const result = Rules.evaluate(items, selection, false);
  assert.equal(result.needsAcknowledgment, true);
  assert.match(result.omitted[0], /LB9 \(whole bill\): Could not read the bill: HTTP 503/);
  assert.deepEqual(Rules.withKind(FAILED, selection, "introduced", true)["9"], []);
});

test("nothing included blocks the download", () => {
  const items = [FAILED, APPOINTMENT];
  const result = Rules.evaluate(items, Rules.defaultSelection(items), true);
  assert.equal(result.canGenerate, false);
  assert.equal(result.includedBills, 0);
});

test("duplicate listings and non-bills are ignored", () => {
  const duplicate = Object.assign({}, bill("1", "LB1"), { duplicate: true });
  const items = [bill("1", "LB1"), duplicate, APPOINTMENT];
  const result = Rules.evaluate(items, Rules.defaultSelection(items), false);
  assert.equal(result.includedBills, 1);
  assert.equal(result.omitted.length, 0);
});
