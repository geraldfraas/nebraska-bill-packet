/* Committee-hearing screen. The selection rules are pure and exported for the Node tests. */
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.HearingRules = api;
    if (typeof document !== "undefined") {
      api.start(document);
    }
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var ORDER = ["introduced", "statement_of_intent", "committee_statement", "fiscal_note"];

  function bills(items) {
    return items.filter(function (item) {
      return item.is_bill && !item.duplicate;
    });
  }

  function kindMap(item) {
    var map = {};
    (item.documents || []).forEach(function (entry) {
      map[entry.kind] = entry;
    });
    return map;
  }

  // A bill can only be included when it was collected and its introduced bill is ready.
  function canInclude(item) {
    var intro = kindMap(item).introduced;
    return Boolean(item.retrieved && intro && intro.selectable);
  }

  // A committee statement is written after the hearing, so its absence is normal.
  function isExpectedAbsent(entry) {
    return entry.kind === "committee_statement" && entry.status_label === "Not available";
  }

  function readyKinds(item) {
    var map = kindMap(item);
    return ORDER.filter(function (kind) {
      return map[kind] && map[kind].selectable;
    });
  }

  // Always in packet order; the introduced bill cannot be deselected; empty means left out.
  function normalize(item, kinds) {
    if (!canInclude(item) || !kinds || kinds.length === 0) {
      return [];
    }
    var map = kindMap(item);
    return ORDER.filter(function (kind) {
      return map[kind] && map[kind].selectable && (kind === "introduced" || kinds.indexOf(kind) !== -1);
    });
  }

  function defaultSelection(items) {
    var selection = {};
    bills(items).forEach(function (item) {
      if (canInclude(item)) {
        selection[item.document_id] = readyKinds(item);
      }
    });
    return selection;
  }

  function copy(selection) {
    var next = {};
    Object.keys(selection).forEach(function (key) {
      next[key] = selection[key];
    });
    return next;
  }

  function withBill(item, selection, include) {
    var next = copy(selection);
    next[item.document_id] = include ? readyKinds(item) : [];
    return next;
  }

  function withKind(item, selection, kind, on) {
    var next = copy(selection);
    var current = (next[item.document_id] || []).filter(function (existing) {
      return existing !== kind;
    });
    if (on) {
      current.push(kind);
    }
    next[item.document_id] = normalize(item, current);
    return next;
  }

  function wholeBillReason(item) {
    if (!item.retrieved) {
      return item.problem || "It could not be collected.";
    }
    if (!canInclude(item)) {
      return "The introduced bill is not ready.";
    }
    return "You chose not to include it.";
  }

  function evaluate(items, selection, acknowledged) {
    var chosen = {};
    var omitted = [];
    var included = 0;
    bills(items).forEach(function (item) {
      var id = item.document_id;
      var kinds = normalize(item, selection[id]);
      if (kinds.length === 0) {
        omitted.push(item.label + " (whole bill): " + wholeBillReason(item));
        return;
      }
      chosen[id] = kinds;
      included += 1;
      var map = kindMap(item);
      ORDER.forEach(function (kind) {
        var entry = map[kind];
        if (!entry || kinds.indexOf(kind) !== -1 || isExpectedAbsent(entry)) {
          return;
        }
        var why = entry.selectable ? "You chose not to include it." : entry.reason;
        omitted.push(item.label + ": " + entry.label + " \u2014 " + entry.status_label + ". " + why);
      });
    });
    var needsAcknowledgment = included > 0 && omitted.length > 0;
    var blocker = null;
    if (included === 0) {
      blocker = "Choose at least one bill whose introduced bill is ready.";
    } else if (needsAcknowledgment && !acknowledged) {
      blocker = "Confirm that you accept a packet without the omitted items.";
    }
    return {
      chosen: chosen,
      omitted: omitted,
      includedBills: included,
      needsAcknowledgment: needsAcknowledgment,
      blocker: blocker,
      canGenerate: blocker === null,
    };
  }

  function formatDay(day) {
    var parts = day.split("-");
    var date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    return date.toLocaleDateString(undefined, {
      weekday: "long",
      year: "numeric",
      month: "long",
      day: "numeric",
    });
  }

  function start(doc) {
    var el = function (id) {
      return doc.getElementById(id);
    };
    if (!el("h-form")) {
      return;
    }
    var state = { busy: false, result: null, selection: {}, acknowledged: false };
    var timer = null;

    function show(node, visible) {
      node.hidden = !visible;
    }

    function showError(message) {
      el("h-error").textContent = message;
      show(el("h-error"), true);
    }

    function clearError() {
      show(el("h-error"), false);
    }

    function currentEvaluation() {
      if (!state.result) {
        return { canGenerate: false, omitted: [], needsAcknowledgment: false, blocker: null, chosen: {} };
      }
      return evaluate(state.result.items, state.selection, state.acknowledged);
    }

    function setBusy(busy, text) {
      state.busy = busy;
      el("h-day").disabled = busy;
      el("h-show-button").disabled = busy;
      Array.prototype.forEach.call(doc.querySelectorAll(".h-collect"), function (button) {
        button.disabled = busy || button.dataset.empty === "yes";
      });
      el("h-generate-button").disabled = busy || !currentEvaluation().canGenerate;
      show(el("h-progress"), busy && Boolean(text));
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
      if (busy && text) {
        var started = Date.now();
        var tick = function () {
          el("h-progress-text").textContent =
            text + " (" + Math.round((Date.now() - started) / 1000) + " s)";
        };
        tick();
        timer = setInterval(tick, 1000);
      }
    }

    async function readError(response) {
      try {
        var body = await response.json();
        if (body && body.error && body.error.message) {
          return { code: body.error.code, message: body.error.message };
        }
      } catch (ignored) {
        /* fall through */
      }
      return {
        code: "unknown",
        message: "The local service returned an unexpected response (HTTP " + response.status + ").",
      };
    }

    async function postJson(path, payload) {
      return fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }

    function discardResult() {
      if (state.result) {
        fetch("/api/results/" + encodeURIComponent(state.result.result_id), { method: "DELETE" }).catch(
          function () {}
        );
      }
      state.result = null;
      state.selection = {};
      state.acknowledged = false;
      show(el("h-results"), false);
      show(el("h-success"), false);
    }

    function renderSchedule(data) {
      var list = el("h-hearings");
      list.textContent = "";
      data.hearings.forEach(function (hearing) {
        var item = doc.createElement("li");
        item.className = "hearing-row";
        var info = doc.createElement("div");
        var name = doc.createElement("strong");
        name.textContent = hearing.committee;
        info.appendChild(name);
        var meta = doc.createElement("p");
        meta.className = "reason";
        var place = [hearing.location, hearing.time].filter(Boolean).join(" \u2014 ");
        var counts = hearing.bill_count + (hearing.bill_count === 1 ? " bill" : " bills");
        if (hearing.other_count > 0) {
          counts += ", " + hearing.other_count + " other " + (hearing.other_count === 1 ? "item" : "items");
        }
        meta.textContent = (place ? place + ". " : "") + counts + ".";
        info.appendChild(meta);
        var button = doc.createElement("button");
        button.type = "button";
        button.className = "h-collect";
        var empty = hearing.bill_count === 0;
        button.dataset.empty = empty ? "yes" : "no";
        button.disabled = empty;
        button.textContent = empty ? "No bills to collect" : "Collect these bills";
        button.addEventListener("click", function () {
          onCollect(data.day, hearing);
        });
        item.appendChild(info);
        item.appendChild(button);
        list.appendChild(item);
      });
      show(list, true);
    }

    function renderItems() {
      var list = el("h-items");
      list.textContent = "";
      state.result.items.forEach(function (item) {
        if (item.duplicate) {
          return;
        }
        var li = doc.createElement("li");
        var head = doc.createElement("div");
        head.className = "doc-head";
        var title = item.introducer ? item.label + " \u2014 " + item.introducer : item.label;
        var includeBox = null;
        var kindBoxes = [];

        var sync = function () {
          if (!includeBox) {
            return;
          }
          var chosen = normalize(item, state.selection[item.document_id]);
          includeBox.checked = chosen.length > 0;
          kindBoxes.forEach(function (entry) {
            entry.box.checked = chosen.indexOf(entry.kind) !== -1;
            entry.box.disabled = chosen.length === 0 || entry.kind === "introduced";
          });
        };

        if (item.is_bill && canInclude(item)) {
          var label = doc.createElement("label");
          includeBox = doc.createElement("input");
          includeBox.type = "checkbox";
          includeBox.addEventListener("change", function () {
            state.selection = withBill(item, state.selection, includeBox.checked);
            sync();
            renderSummary();
          });
          label.appendChild(includeBox);
          label.appendChild(doc.createTextNode(title));
          head.appendChild(label);
        } else {
          var strong = doc.createElement("strong");
          strong.textContent = title;
          head.appendChild(strong);
        }
        li.appendChild(head);

        var about = doc.createElement("p");
        about.className = "reason";
        var about_text = item.description || "";
        if (!item.is_bill) {
          about_text += " Not a bill: it appears on the agenda page only.";
        } else if (!item.retrieved) {
          about_text += " Could not be collected: " + (item.problem || "unknown problem");
        } else if (!canInclude(item)) {
          about_text += " The introduced bill is not ready, so this bill cannot be included.";
        }
        about.textContent = about_text.trim();
        li.appendChild(about);

        if (item.is_bill && item.retrieved) {
          var sub = doc.createElement("ul");
          sub.className = "sub-docs";
          item.documents.forEach(function (entry) {
            var row = doc.createElement("li");
            if (entry.selectable) {
              var kindLabel = doc.createElement("label");
              var box = doc.createElement("input");
              box.type = "checkbox";
              box.addEventListener("change", function () {
                state.selection = withKind(item, state.selection, entry.kind, box.checked);
                sync();
                renderSummary();
              });
              kindBoxes.push({ kind: entry.kind, box: box });
              kindLabel.appendChild(box);
              kindLabel.appendChild(doc.createTextNode(entry.label + (entry.required ? " (required)" : "")));
              row.appendChild(kindLabel);
            } else {
              var text = entry.label + " \u2014 " + entry.status_label + ". " + entry.reason;
              if (entry.kind === "committee_statement" && entry.status_label === "Not available") {
                text += " Committee statements are written after the hearing.";
              }
              row.textContent = text;
            }
            sub.appendChild(row);
          });
          li.appendChild(sub);
        }
        sync();
        list.appendChild(li);
      });
    }

    function renderSummary() {
      var evaluation = currentEvaluation();
      var omissions = el("h-omission-list");
      omissions.textContent = "";
      evaluation.omitted.forEach(function (text) {
        var li = doc.createElement("li");
        li.textContent = text;
        omissions.appendChild(li);
      });
      show(el("h-omissions"), evaluation.needsAcknowledgment);
      el("h-ack").checked = state.acknowledged;
      el("h-blocker").textContent = evaluation.blocker || "";
      show(el("h-blocker"), Boolean(evaluation.blocker));
      el("h-generate-button").disabled = state.busy || !evaluation.canGenerate;
    }

    function renderResult(result) {
      state.result = result;
      state.selection = defaultSelection(result.items);
      state.acknowledged = false;
      el("h-heading").textContent = result.hearing.committee + " \u2014 " + formatDay(result.day);
      el("h-expiry-note").textContent =
        "These results are kept in memory for about " + Math.round(result.expires_in_seconds / 60) +
        " minutes. Documents are not downloaded again when you create the packet.";
      renderItems();
      renderSummary();
      show(el("h-success"), false);
      show(el("h-results"), true);
    }

    async function onShow(event) {
      event.preventDefault();
      if (state.busy) {
        return;
      }
      var day = el("h-day").value;
      if (!day) {
        showError("Choose a hearing date first.");
        return;
      }
      clearError();
      discardResult();
      show(el("h-hearings"), false);
      setBusy(true, "Reading the hearing schedule");
      try {
        var response = await postJson("/api/hearings/schedule", { day: day });
        if (!response.ok) {
          showError((await readError(response)).message);
          return;
        }
        renderSchedule(await response.json());
      } catch (error) {
        showError("Could not reach the local service. Is the launcher window still open?");
      } finally {
        setBusy(false);
        renderSummary();
      }
    }

    async function onCollect(day, hearing) {
      if (state.busy) {
        return;
      }
      clearError();
      discardResult();
      setBusy(true, "Collecting " + hearing.committee + " bills one at a time. A large hearing can take several minutes");
      try {
        var response = await postJson("/api/hearings/collect", {
          day: day,
          block_index: hearing.index,
          committee: hearing.committee,
        });
        if (!response.ok) {
          showError((await readError(response)).message);
          return;
        }
        renderResult(await response.json());
      } catch (error) {
        showError("Could not reach the local service. Is the launcher window still open?");
      } finally {
        setBusy(false);
        renderSummary();
      }
    }

    async function onGenerate() {
      if (state.busy || !state.result) {
        return;
      }
      var evaluation = currentEvaluation();
      if (!evaluation.canGenerate) {
        return;
      }
      clearError();
      show(el("h-success"), false);
      setBusy(true, "Merging the retained documents");
      try {
        var response = await postJson(
          "/api/hearing-results/" + encodeURIComponent(state.result.result_id) + "/packet",
          { selected: evaluation.chosen, acknowledge_partial: state.acknowledged }
        );
        if (!response.ok) {
          var failure = await readError(response);
          showError(failure.message);
          if (failure.code === "result_not_found") {
            state.result = null;
            show(el("h-results"), false);
          }
          return;
        }
        var blob = await response.blob();
        var head = await blob.slice(0, 5).text();
        if (blob.size === 0 || head !== "%PDF-") {
          showError("The merged file does not look like a PDF, so it was not saved. Try again.");
          return;
        }
        var filename = response.headers.get("X-Packet-Filename") || "hearing_packet.pdf";
        var objectUrl = URL.createObjectURL(blob);
        var anchor = doc.createElement("a");
        anchor.href = objectUrl;
        anchor.download = filename;
        doc.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(function () {
          URL.revokeObjectURL(objectUrl);
        }, 60000);
        el("h-success").textContent =
          "Saved " + filename + " (" + response.headers.get("X-Packet-Pages") + " pages, " +
          response.headers.get("X-Packet-Bills") + " bills, " + Math.round(blob.size / 1024) +
          " KB). The agenda page comes first. Check your Downloads folder.";
        show(el("h-success"), true);
      } catch (error) {
        showError("Could not reach the local service. Is the launcher window still open?");
      } finally {
        setBusy(false);
        renderSummary();
      }
    }

    el("h-form").addEventListener("submit", onShow);
    el("h-generate-button").addEventListener("click", onGenerate);
    el("h-ack").addEventListener("change", function () {
      state.acknowledged = el("h-ack").checked;
      renderSummary();
    });
  }

  return {
    ORDER: ORDER,
    defaultSelection: defaultSelection,
    withBill: withBill,
    withKind: withKind,
    evaluate: evaluate,
    formatDay: formatDay,
    start: start,
  };
});
