/* Player shell: activity tree, launching, status refresh, report, API console. */
(function () {
  "use strict";

  var course = null;
  var items = [];
  var launchable = [];
  var currentId = null;

  var $ = function (id) { return document.getElementById(id); };

  function api(path, opts) {
    return fetch(path, opts).then(function (r) { return r.json(); });
  }

  /* ---------------- status presentation ---------------- */
  var STATUS_LABEL = {
    "passed": "Passed", "completed": "Completed", "failed": "Failed",
    "incomplete": "In progress", "browsed": "Browsed",
    "not attempted": "Not started"
  };

  function statusClass(s) {
    if (s === "passed" || s === "completed") return "ok";
    if (s === "failed") return "bad";
    if (s === "incomplete" || s === "browsed") return "part";
    return "none";
  }

  /* ---------------- activity tree ---------------- */
  function renderTree() {
    var toc = $("toc");
    toc.innerHTML = "";
    items.forEach(function (it) {
      var el = document.createElement(it.launchable ? "button" : "div");
      el.className = "toc-item depth-" + Math.min(it.depth, 3) +
                     (it.launchable ? " launchable" : " cluster") +
                     (it.id === currentId ? " active" : "");
      if (!it.visible) el.classList.add("hidden-item");

      var dot = document.createElement("span");
      dot.className = "dot " + statusClass(it.status);
      el.appendChild(dot);

      var label = document.createElement("span");
      label.className = "toc-label";
      label.textContent = it.title;
      el.appendChild(label);

      if (it.launchable && it.score !== "" && it.score !== null &&
          it.score !== undefined) {
        var sc = document.createElement("span");
        sc.className = "toc-score";
        sc.textContent = it.score + "%";
        el.appendChild(sc);
      }

      if (it.launchable) {
        el.addEventListener("click", function () { launch(it.id); });
        el.title = STATUS_LABEL[it.status] || it.status;
      }
      toc.appendChild(el);
    });
  }

  function renderProgress() {
    var total = launchable.length;
    var done = launchable.filter(function (i) {
      return i.status === "completed" || i.status === "passed";
    }).length;
    var pct = total ? Math.round(100 * done / total) : 0;
    $("progress-fill").style.width = pct + "%";
    $("progress-label").textContent = done + " of " + total + " complete";
  }

  function refresh() {
    return api("/api/course").then(function (data) {
      course = data;
      items = data.items;
      launchable = items.filter(function (i) { return i.launchable; });
      $("course-title").textContent = data.title;
      $("course-meta").textContent =
        "SCORM " + data.scormVersion + " \u00B7 " + launchable.length +
        " activities \u00B7 " + data.learner.name;
      renderTree();
      renderProgress();
      updateNav();
    });
  }

  /* ---------------- launching ---------------- */
  function launch(id) {
    var it = items.filter(function (i) { return i.id === id; })[0];
    if (!it || !it.launchable) return;

    currentId = id;
    window.ScormRuntime.setItem(id);
    $("placeholder").style.display = "none";
    $("sco").style.display = "block";
    $("current-title").textContent = it.title;
    setStatusPill(it.status);
    $("sco").src = "/content/" + it.href;
    renderTree();
    updateNav();
  }

  function setStatusPill(status) {
    var pill = $("current-status");
    pill.textContent = STATUS_LABEL[status] || status;
    pill.className = "pill " + statusClass(status);
  }

  function indexOfCurrent() {
    for (var i = 0; i < launchable.length; i++) {
      if (launchable[i].id === currentId) return i;
    }
    return -1;
  }

  function updateNav() {
    var i = indexOfCurrent();
    $("btn-prev").disabled = i <= 0;
    $("btn-next").disabled = i < 0 || i >= launchable.length - 1;
  }

  function step(delta) {
    var i = indexOfCurrent();
    if (i < 0) { if (launchable.length) launch(launchable[0].id); return; }
    var j = i + delta;
    if (j >= 0 && j < launchable.length) launch(launchable[j].id);
  }

  /* A SCO calling LMSFinish means its data is final - refresh the tree. */
  window.ScormPlayer = {
    onFinish: function () { setTimeout(refresh, 60); }
  };

  /* ---------------- panels ---------------- */
  function openPanel(title, html) {
    $("panel-title").textContent = title;
    $("panel-body").innerHTML = html;
    $("panel").classList.remove("hidden");
  }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function showReport() {
    api("/api/report").then(function (rep) {
      var rows = rep.items.map(function (r) {
        var score = (r.score === null || r.score === undefined) ? "\u2014" : r.score;
        var mastery = r.mastery === null || r.mastery === undefined
          ? "\u2014" : r.mastery;
        return "<tr>" +
          "<td>" + esc(r.title) + "</td>" +
          '<td><span class="tag ' + statusClass(r.status) + '">' +
            esc(STATUS_LABEL[r.status] || r.status) + "</span></td>" +
          "<td>" + esc(score) + "</td>" +
          "<td>" + esc(mastery) + "</td>" +
          "<td>" + esc(r.time) + "</td>" +
          "<td>" + r.interactions.length + "</td>" +
        "</tr>";
      }).join("");

      var inter = [];
      rep.items.forEach(function (r) {
        r.interactions.forEach(function (x) {
          inter.push("<tr><td>" + esc(r.title) + "</td><td>" + esc(x.id || "") +
            "</td><td>" + esc(x.type || "") + "</td><td>" +
            esc(x.student_response || "") + '</td><td><span class="tag ' +
            (x.result === "correct" ? "ok" : "bad") + '">' +
            esc(x.result || "") + "</span></td></tr>");
        });
      });

      openPanel("Progress report",
        '<div class="summary">' +
          '<div><b>' + rep.summary.completed + " / " + rep.summary.total +
          "</b><span>activities complete</span></div>" +
          "<div><b>" + rep.summary.percent + "%</b><span>progress</span></div>" +
          "<div><b>" + esc(rep.summary.totalTime) +
          "</b><span>total time</span></div>" +
        "</div>" +
        "<table><thead><tr><th>Activity</th><th>Status</th><th>Score</th>" +
        "<th>Mastery</th><th>Time</th><th>Interactions</th></tr></thead>" +
        "<tbody>" + rows + "</tbody></table>" +
        (inter.length
          ? "<h3>Interactions</h3><table><thead><tr><th>Activity</th><th>ID</th>" +
            "<th>Type</th><th>Response</th><th>Result</th></tr></thead><tbody>" +
            inter.join("") + "</tbody></table>"
          : '<p class="muted">No interactions recorded yet.</p>'));
    });
  }

  function showConsole() {
    var entries = window.ScormRuntime.log();
    openPanel("API console",
      '<p class="muted">Every SCORM call this session, newest last. ' +
      "Errors other than 0 are highlighted.</p>" +
      '<div class="console" id="console-body">' + renderLog(entries) + "</div>");
    var body = $("console-body");
    if (body) body.scrollTop = body.scrollHeight;
  }

  function renderLog(entries) {
    if (!entries.length) return '<div class="muted">No calls yet.</div>';
    return entries.map(function (e) {
      var bad = e.error && e.error !== "0";
      var kv = e.key ? " " + esc(e.key) : "";
      if (e.value !== undefined && e.value !== null && e.value !== "") {
        kv += ' = "' + esc(String(e.value).slice(0, 70)) + '"';
      }
      return '<div class="line' + (bad ? " err" : "") + '">' +
        '<span class="m">' + esc(e.method) + "</span>" + esc(kv) +
        '<span class="r">' + esc(e.result) +
        (bad ? " err " + esc(e.error) : "") + "</span></div>";
    }).join("");
  }

  /* live-append to the console when it is open */
  window.ScormRuntime.onCall(function (entry) {
    var body = $("console-body");
    if (!body || $("panel").classList.contains("hidden")) return;
    body.insertAdjacentHTML("beforeend", renderLog([entry]));
    body.scrollTop = body.scrollHeight;
  });

  /* ---------------- wiring ---------------- */
  document.addEventListener("DOMContentLoaded", function () {
    refresh();

    $("btn-prev").addEventListener("click", function () { step(-1); });
    $("btn-next").addEventListener("click", function () { step(1); });
    $("btn-report").addEventListener("click", showReport);
    $("btn-console").addEventListener("click", showConsole);
    $("panel-close").addEventListener("click", function () {
      $("panel").classList.add("hidden");
    });
    $("btn-reset").addEventListener("click", function () {
      if (!window.confirm(
        "Clear all recorded progress for this learner and course?")) return;
      api("/api/reset", { method: "POST" }).then(function () {
        currentId = null;
        $("sco").src = "about:blank";
        $("sco").style.display = "none";
        $("placeholder").style.display = "";
        $("current-title").textContent = "Select an activity";
        $("current-status").textContent = "";
        $("current-status").className = "pill";
        window.ScormRuntime.clearLog();
        refresh();
      });
    });

    /* poll so status changes made by a SCO show up without a reload */
    setInterval(function () {
      if (document.hidden) return;
      refresh();
    }, 4000);
  });
})();
