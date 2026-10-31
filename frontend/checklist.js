/* Pure selection rules, shared by the page and the Node tests. No DOM access. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.Checklist = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var ORDER = ["introduced", "statement_of_intent", "committee_statement", "fiscal_note"];

  function byKind(documents) {
    var map = {};
    documents.forEach(function (doc) {
      map[doc.kind] = doc;
    });
    return map;
  }

  // Every ready document starts selected; the user may deselect optional ones.
  function defaultSelection(documents) {
    return documents
      .filter(function (doc) {
        return doc.selectable;
      })
      .map(function (doc) {
        return doc.kind;
      });
  }

  // Unknown, duplicate and not-ready kinds are dropped; the introduced bill cannot be
  // deselected; the result is always in packet order, regardless of click order.
  function normalizeSelection(documents, selected) {
    var docs = byKind(documents);
    var wanted = {};
    (selected || []).forEach(function (kind) {
      wanted[kind] = true;
    });
    if (docs.introduced && docs.introduced.selectable) {
      wanted.introduced = true;
    }
    return ORDER.filter(function (kind) {
      return wanted[kind] && docs[kind] && docs[kind].selectable;
    });
  }

  function evaluate(documents, selected, acknowledged) {
    var docs = byKind(documents);
    var chosen = normalizeSelection(documents, selected);
    var omitted = ORDER.filter(function (kind) {
      return docs[kind] && chosen.indexOf(kind) === -1;
    }).map(function (kind) {
      var doc = docs[kind];
      return {
        kind: kind,
        label: doc.label,
        status_label: doc.status_label,
        why: doc.selectable ? "You chose not to include it." : doc.reason,
      };
    });
    var introducedReady = Boolean(docs.introduced && docs.introduced.selectable);
    var needsAcknowledgment = introducedReady && omitted.length > 0;
    var blocker = null;
    if (!introducedReady) {
      blocker = "The introduced bill is not ready, so a packet cannot be created.";
    } else if (needsAcknowledgment && !acknowledged) {
      blocker = "Confirm that you accept a packet without the omitted documents.";
    }
    return {
      chosen: chosen,
      omitted: omitted,
      needsAcknowledgment: needsAcknowledgment,
      canGenerate: blocker === null,
      blocker: blocker,
    };
  }

  function isLegislatureUrl(url) {
    return typeof url === "string" && url.indexOf("https://nebraskalegislature.gov/") === 0;
  }

  function ordinal(value) {
    var n = parseInt(value, 10);
    var tail = n % 100;
    var suffix = "th";
    if (tail < 11 || tail > 13) {
      suffix = { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th";
    }
    return n + suffix;
  }

  return {
    ordinal: ordinal,
    ORDER: ORDER,
    defaultSelection: defaultSelection,
    normalizeSelection: normalizeSelection,
    evaluate: evaluate,
    isLegislatureUrl: isLegislatureUrl,
  };
});
