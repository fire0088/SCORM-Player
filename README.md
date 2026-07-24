# scormplayer

A SCORM 1.2 player in Python. Parses a package, serves it, implements the
run-time API, and records what the learner did.

Pure standard library — no `pip install` required. Python 3.9+.

```bash
python -m scormplayer course.zip --open
```

---

## Why the API adapter is JavaScript

The SCORM run-time API is not an HTTP protocol. It is a JavaScript object
called `API` that the content locates by walking up `window.parent` from its
own frame, then calls synchronously:

```js
API.LMSInitialize("");
API.LMSSetValue("cmi.core.lesson_status", "completed");
API.LMSCommit("");
API.LMSFinish("");
```

So a Python player is necessarily two halves. `static/api.js` installs `window.API`
on the player window — the frame the content will find — and forwards every call
to Python. Python owns the data model, the validation, the error codes, and
storage. The JavaScript is a thin shim with no rules in it.

The calls use synchronous `XMLHttpRequest`, because the specification requires
`LMSGetValue` to *return* the value before the SCO's next statement runs.
Browsers log a deprecation warning for synchronous XHR on the main thread; it is
expected. The alternative — buffering writes locally and returning `"true"`
optimistically — would mean a SCO could never observe error `405` for a bad data
type, which is a conformance requirement.

---

## What it implements

**Manifest** (`manifest.py`) — organizations, nested items, resources,
dependencies, `xml:base` resolution, `adlcp:masteryscore`, `datafromlms`,
`maxtimeallowed`, `timelimitaction`, prerequisites. Reads SCORM 2004 manifests
well enough to list and launch their SCOs; the 2004 sequencing model is *not*
implemented.

**CMI data model** (`cmi.py`) — the part most players get wrong:

| Behaviour | Example |
|---|---|
| Read-only elements reject writes | `cmi.core.student_id` → error `403` |
| Write-only elements reject reads | `cmi.core.exit` → error `404` |
| Controlled vocabularies | `lesson_status = "finished"` → error `405` |
| Data-type validation | `session_time = "20 minutes"` → error `405` |
| Length limits | `suspend_data` over 4096 chars → error `405` |
| Keywords are not writable | `cmi.core._children` → error `402` |
| Unknown elements | `cmi.made.up` → error `401` |
| Calls before init | → error `301` |
| `_count` tracks array writes | `cmi.interactions._count` |
| `total_time` accumulates | `session_time` folded in on `LMSFinish` |
| `entry` reflects prior exit | `exit=suspend` → next `entry=resume` |

**Storage** (`package.py`) — SQLite. Attempts, CMI key/values, and an event log.
Use `--db progress.sqlite` to persist across restarts; the default is in-memory.

**Player UI** — activity tree with live status, prev/next navigation, a progress
report with per-interaction detail, and an **API console** that shows every
SCORM call as it happens. The console is the useful part when you are debugging
content: you see exactly which element a SCO asked for and which error code it
got back.

---

## Usage

```bash
# inspect a package without running it
python -m scormplayer course.zip --inspect

# run it, persisting progress
python -m scormplayer course.zip --db progress.sqlite --open

# an already-extracted directory works too
python -m scormplayer ./extracted-course/ --port 9000
```

| Option | Meaning |
|---|---|
| `--port` / `--host` | where to serve (default `127.0.0.1:8000`) |
| `--db FILE` | SQLite file; omit for in-memory |
| `--learner-id` / `--learner-name` | seeds `cmi.core.student_id` / `student_name` |
| `--inspect` | print manifest summary and activity tree, then exit |
| `--open` | open a browser window |
| `-v` | log HTTP requests |

### As a library

```python
from scormplayer import load, Store, Session, serve

pkg = load("course.zip")
session = Session(pkg, Store("progress.sqlite"), "u-42", "Reyes, Jordan")
serve(session, port=8080).serve_forever()
```

`session.report()` returns per-activity status, score, time, and every recorded
interaction as plain dictionaries.

---

## Testing

```bash
python -m unittest test_player -v   # 43 unit tests, stdlib only
python test_e2e.py                  # end-to-end, needs playwright
```

`test_e2e.py` starts the server against a real package, drives it with headless
Chromium, and asserts that a SCO discovers the API through the frame chain, that
answers reach SQLite, that error codes surface correctly, and that progress
survives a restart.

---

## Scope and limits

- **SCORM 1.2 only.** SCORM 2004 packages will list and launch, but
  `API_1484_11`, the 2004 data model, and sequencing/navigation are not
  implemented.
- **No sequencing rules.** SCORM 1.2 has none; navigation is free, and
  `prerequisites` strings are parsed and exposed but not enforced.
- **Single learner per process.** The store is multi-learner, but one running
  server serves one `Session`.
- **Local use.** It binds to loopback and has no authentication. It is a
  development and review tool, not a hosted LMS.
