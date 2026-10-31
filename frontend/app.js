(function () {
  "use strict";

  var el = function (id) {
    return document.getElementById(id);
  };
  var state = { busy: false, result: null, selected: [], acknowledged: false };
  var timer = null;

  function show(node, visible) {
    node.hidden = !visible;
  }

  function showError(message) {
    el("error").textContent = message;
    show(el("error"), true);
  }

  function clearError() {
    show(el("error"), false);
  }

  function setBusy(busy, text) {
    state.busy = busy;
    el("lookup-button").disabled = busy;
    el("url-button").disabled = busy;
    el("bill-number").disabled = busy;
    el("bill-url").disabled = busy;
    el("generate-button").disabled = busy || !currentEvaluation().canGenerate;
    show(el("progress"), busy && Boolean(text));
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (busy && text) {
      var started = Date.now();
      var tick = function () {
        el("progress-text").textContent =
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
    return { code: "unknown", message: "The local service returned an unexpected response (HTTP " + response.status + ")." };
  }

  function currentEvaluation() {
    if (!state.result) {
      return { canGenerate: false, omitted: [], needsAcknowledgment: false, blocker: null, chosen: [] };
    }
    return Checklist.evaluate(state.result.documents, state.selected, state.acknowledged);
  }

  function resetResults() {
    state.result = null;
    state.selected = [];
    state.acknowledged = false;
    show(el("results"), false);
    show(el("success"), false);
  }

  function renderDocuments() {
    var list = el("documents");
    list.textContent = "";
    state.result.documents.forEach(function (doc) {
      var item = document.createElement("li");
      var head = document.createElement("div");
      head.className = "doc-head";

      var title;
      if (doc.selectable) {
        title = document.createElement("label");
        var box = document.createElement("input");
        box.type = "checkbox";
        box.checked = state.selected.indexOf(doc.kind) !== -1;
        box.disabled = doc.required;
        box.addEventListener("change", function () {
          state.selected = box.checked
            ? state.selected.concat([doc.kind])
            : state.selected.filter(function (kind) { return kind !== doc.kind; });
          state.selected = Checklist.normalizeSelection(state.result.documents, state.selected);
          renderSummary();
        });
        title.appendChild(box);
        title.appendChild(document.createTextNode(doc.label + (doc.required ? " (required)" : "")));
      } else {
        title = document.createElement("strong");
        title.textContent = doc.label + (doc.required ? " (required)" : "");
      }
      var badge = document.createElement("span");
      badge.className = "badge " + doc.status;
      badge.textContent = doc.status_label;
      head.appendChild(title);
      head.appendChild(badge);
      item.appendChild(head);

      var reason = document.createElement("p");
      reason.className = "reason";
      reason.textContent = doc.reason + (doc.detail ? " Detail: " + doc.detail + "." : "");
      item.appendChild(reason);

      if (Checklist.isLegislatureUrl(doc.source_url)) {
        var link = document.createElement("a");
        link.href = doc.source_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = doc.status === "ready" ? "Source on nebraskalegislature.gov" : "Where it was looked for";
        item.appendChild(link);
      }
      list.appendChild(item);
    });
  }

  function renderSummary() {
    var evaluation = currentEvaluation();
    var omissions = el("omission-list");
    omissions.textContent = "";
    evaluation.omitted.forEach(function (entry) {
      var li = document.createElement("li");
      li.textContent = entry.label + " \u2014 " + entry.status_label + ". " + entry.why;
      omissions.appendChild(li);
    });
    show(el("omissions"), evaluation.needsAcknowledgment);
    el("ack").checked = state.acknowledged;
    el("blocker").textContent = evaluation.blocker || "";
    show(el("blocker"), Boolean(evaluation.blocker));
    el("generate-button").disabled = state.busy || !evaluation.canGenerate;
  }

  function renderResult(result) {
    state.result = result;
    state.selected = Checklist.defaultSelection(result.documents);
    state.acknowledged = false;
    el("bill-heading").textContent = result.bill.bill_number + " \u2014 " + Checklist.ordinal(result.bill.legislature) + " Legislature";
    var source = el("bill-source");
    source.textContent = "";
    if (Checklist.isLegislatureUrl(result.bill.source_url)) {
      var link = document.createElement("a");
      link.href = result.bill.source_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Open the bill page";
      source.appendChild(link);
    }
    el("expiry-note").textContent =
      "These results are kept in memory for about " + Math.round(result.expires_in_seconds / 60) +
      " minutes. Documents are not downloaded again when you create the packet.";
    renderDocuments();
    renderSummary();
    show(el("success"), false);
    show(el("results"), true);
  }

  async function lookup(payload) {
    if (state.busy) {
      return;
    }
    clearError();
    if (state.result) {
      fetch("/api/results/" + encodeURIComponent(state.result.result_id), { method: "DELETE" }).catch(function () {});
    }
    resetResults();
    setBusy(true, "Checking the Legislature's site. This can take up to a minute");
    try {
      var response = await fetch("/api/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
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

  function onBillSubmit(event) {
    event.preventDefault();
    var value = el("bill-number").value.trim();
    if (!value) {
      clearError();
      showError("Type a bill number first, such as 451.");
      return;
    }
    lookup({ bill: value });
  }

  function onUrlSubmit(event) {
    event.preventDefault();
    var value = el("bill-url").value.trim();
    if (!value) {
      clearError();
      showError("Paste a bill-page URL first.");
      return;
    }
    lookup({ url: value });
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
    show(el("success"), false);
    setBusy(true, "Merging the retained documents");
    try {
      var response = await fetch("/api/results/" + encodeURIComponent(state.result.result_id) + "/packet", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selected: evaluation.chosen, acknowledge_partial: state.acknowledged }),
      });
      if (!response.ok) {
        var failure = await readError(response);
        showError(failure.message);
        if (failure.code === "result_not_found") {
          resetResults();
        }
        return;
      }
      var blob = await response.blob();
      var head = await blob.slice(0, 5).text();
      if (blob.size === 0 || head !== "%PDF-") {
        showError("The merged file does not look like a PDF, so it was not saved. Try again.");
        return;
      }
      var filename = response.headers.get("X-Packet-Filename") || "bill_packet.pdf";
      var objectUrl = URL.createObjectURL(blob);
      var anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(function () { URL.revokeObjectURL(objectUrl); }, 60000);
      var labels = {};
      state.result.documents.forEach(function (doc) { labels[doc.kind] = doc.label; });
      var contents = (response.headers.get("X-Packet-Contents") || "").split(",").map(function (kind) {
        return labels[kind] || kind;
      });
      el("success").textContent =
        "Saved " + filename + " (" + response.headers.get("X-Packet-Pages") + " pages, " +
        Math.round(blob.size / 1024) + " KB). Order: " + contents.join(" \u2192 ") +
        ". Check your Downloads folder.";
      show(el("success"), true);
    } catch (error) {
      showError("Could not reach the local service. Is the launcher window still open?");
    } finally {
      setBusy(false);
      renderSummary();
    }
  }

  el("lookup-form").addEventListener("submit", onBillSubmit);
  el("url-form").addEventListener("submit", onUrlSubmit);
  el("generate-button").addEventListener("click", onGenerate);
  el("ack").addEventListener("change", function () {
    state.acknowledged = el("ack").checked;
    renderSummary();
  });
  el("bill-number").focus();
})();
