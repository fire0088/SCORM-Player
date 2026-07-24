/* SCORM 1.2 API adapter.
 *
 * Lives on the player window so that a SCO's findAPI() walk up the frame chain
 * reaches it. Every call is proxied to the Python backend, which owns the CMI
 * data model, validation and error codes.
 *
 * The SCORM 1.2 API is defined as synchronous: LMSGetValue must return the
 * value, and LMSSetValue must return "true"/"false", before the SCO's next
 * statement runs. That forces synchronous XHR. Browsers log a deprecation
 * warning for this on the main thread; it is expected and harmless here, and
 * it is what conformant players do. The alternative - optimistic local writes
 * - would mean the SCO could not see error 405 for a bad data type.
 */
(function () {
  "use strict";

  var RPC = "/api/rpc";
  var currentItem = null;
  var lastError = "0";
  var log = [];
  var listeners = [];

  function notify(entry) {
    log.push(entry);
    if (log.length > 2000) log.shift();
    for (var i = 0; i < listeners.length; i++) {
      try { listeners[i](entry); } catch (e) { /* a broken listener must not
        break the run-time */ }
    }
  }

  function call(method, payload) {
    var body = JSON.stringify(Object.assign(
      { method: method, item: currentItem }, payload || {}));
    var xhr = new XMLHttpRequest();
    xhr.open("POST", RPC, false);            /* synchronous: see header note */
    xhr.setRequestHeader("Content-Type", "application/json");
    try {
      xhr.send(body);
    } catch (e) {
      lastError = "101";
      notify({ t: Date.now(), method: "LMS" + method, payload: payload,
               result: "false", error: "101", note: "transport failure" });
      return { result: "false", error: "101" };
    }
    var out;
    try {
      out = JSON.parse(xhr.responseText);
    } catch (e) {
      out = { result: "false", error: "101" };
    }
    lastError = out.error || "0";
    notify({ t: Date.now(), method: "LMS" + method,
             key: payload && payload.key,
             value: payload && payload.value,
             result: out.result, error: lastError });
    return out;
  }

  var API = {
    LMSInitialize: function (param) {
      if (param !== "" && param !== undefined) { lastError = "201"; return "false"; }
      if (!currentItem) { lastError = "101"; return "false"; }
      var r = call("Initialize", {});
      return r.result === "true" ? "true" : "false";
    },

    LMSFinish: function (param) {
      if (param !== "" && param !== undefined) { lastError = "201"; return "false"; }
      var r = call("Finish", {});
      if (typeof window.ScormPlayer === "object" && ScormPlayer.onFinish) {
        try { ScormPlayer.onFinish(currentItem); } catch (e) {}
      }
      return r.result === "true" ? "true" : "false";
    },

    LMSGetValue: function (key) {
      var r = call("GetValue", { key: String(key === undefined ? "" : key) });
      return r.result === undefined || r.result === null ? "" : String(r.result);
    },

    LMSSetValue: function (key, value) {
      var r = call("SetValue", {
        key: String(key === undefined ? "" : key),
        value: value === undefined || value === null ? "" : String(value)
      });
      return r.result === "true" ? "true" : "false";
    },

    LMSCommit: function (param) {
      if (param !== "" && param !== undefined) { lastError = "201"; return "false"; }
      var r = call("Commit", {});
      return r.result === "true" ? "true" : "false";
    },

    LMSGetLastError: function () { return String(lastError); },

    LMSGetErrorString: function (code) {
      return API._errors[String(code)] || "Unknown error";
    },

    LMSGetDiagnostic: function (code) {
      var c = String(code === undefined || code === "" ? lastError : code);
      return "scormplayer: " + (API._errors[c] || "no diagnostic") + " (" + c + ")";
    },

    _errors: {
      "0": "No error",
      "101": "General exception",
      "201": "Invalid argument error",
      "202": "Element cannot have children",
      "203": "Element not an array - cannot have count",
      "301": "Not initialized",
      "401": "Not implemented error",
      "402": "Invalid set value, element is a keyword",
      "403": "Element is read only",
      "404": "Element is write only",
      "405": "Incorrect data type"
    }
  };

  /* ---- control surface used by the player shell ---- */
  window.ScormRuntime = {
    setItem: function (id) { currentItem = id; lastError = "0"; },
    getItem: function () { return currentItem; },
    onCall: function (fn) { listeners.push(fn); },
    log: function () { return log.slice(); },
    clearLog: function () { log.length = 0; }
  };

  /* SCORM 1.2 discovery target */
  window.API = API;
})();
