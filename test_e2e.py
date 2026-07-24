"""End-to-end: run the player against a real SCORM package in a real browser.

Verifies that a SCO can discover the API through the frame chain, that the CMI
conversation reaches SQLite, and that the spec's error codes surface to the SCO.
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from playwright.sync_api import sync_playwright  # noqa: E402

from scormplayer.package import load, Store  # noqa: E402
from scormplayer.server import Session, serve  # noqa: E402

PKG = os.environ.get(
    "SCORM_PKG", "/mnt/user-data/outputs/secure-coding-dotnet-scorm12.zip")
PORT = 8811
BASE = f"http://127.0.0.1:{PORT}"

failures = []


def check(cond, msg):
    print(("  [ok]   " if cond else "  [FAIL] ") + msg)
    if not cond:
        failures.append(msg)


def rpc(item, method, **kw):
    body = json.dumps(dict(method=method, item=item, **kw)).encode()
    req = urllib.request.Request(BASE + "/api/rpc", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.loads(r.read())


def main():
    dbfd, dbpath = tempfile.mkstemp(suffix=".sqlite")
    os.close(dbfd)

    pkg = load(PKG)
    store = Store(dbpath)
    session = Session(pkg, store, "L-100", "Test, Learner")
    httpd = serve(session, "127.0.0.1", PORT)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    try:
        print("\n1. Package and activity tree")
        tree = get("/api/course")
        check(tree["title"] == "Secure Coding for .NET",
              f"course title parsed ({tree['title']})")
        check(tree["scormVersion"] == "1.2",
              f"SCORM version detected ({tree['scormVersion']})")
        launch = [i for i in tree["items"] if i["launchable"]]
        check(len(launch) == 9, f"9 launchable activities ({len(launch)})")
        check(all(i["status"] == "not attempted" for i in launch),
              "all activities start as 'not attempted'")
        assess = [i for i in launch if i["id"] == "ITEM-ASSESS"][0]
        check(assess["mastery"] == 80.0,
              f"masteryscore read from the manifest ({assess['mastery']})")

        print("\n2. Content is served from inside the package")
        with urllib.request.urlopen(BASE + "/content/content/lesson01.html") as r:
            body = r.read().decode()
        check("scorm_api.js" in body, "SCO HTML served from the package")
        with urllib.request.urlopen(BASE + "/content/assets/cia.png") as r:
            check(r.status == 200 and r.headers["Content-Type"] == "image/png",
                  "binary asset served with the right content type")
        try:
            urllib.request.urlopen(BASE + "/content/../../../etc/passwd")
            check(False, "path traversal on /content/ is refused")
        except urllib.error.HTTPError as e:
            check(e.code == 404, f"path traversal on /content/ is refused ({e.code})")

        print("\n3. CMI conformance through the live RPC endpoint")
        item = "ITEM-L01"
        r = rpc(item, "Initialize")
        check(r["result"] == "true", "Initialize succeeds")
        r = rpc(item, "GetValue", key="cmi.core.student_name")
        check(r["result"] == "Test, Learner",
              f"student_name seeded by the LMS ({r['result']})")
        r = rpc(item, "GetValue", key="cmi.core.entry")
        check(r["result"] == "ab-initio", f"first attempt entry ({r['result']})")
        r = rpc(item, "SetValue", key="cmi.core.student_id", value="hacked")
        check(r["result"] == "false" and r["error"] == "403",
              f"writing a read-only element returns 403 ({r['error']})")
        r = rpc(item, "GetValue", key="cmi.core.exit")
        check(r["result"] == "" and r["error"] == "404",
              f"reading a write-only element returns 404 ({r['error']})")
        r = rpc(item, "SetValue", key="cmi.core.lesson_status", value="finished")
        check(r["result"] == "false" and r["error"] == "405",
              f"bad vocabulary value returns 405 ({r['error']})")
        r = rpc(item, "SetValue", key="cmi.core.session_time", value="20 minutes")
        check(r["result"] == "false" and r["error"] == "405",
              f"bad timespan returns 405 ({r['error']})")
        r = rpc(item, "GetValue", key="cmi.does.not.exist")
        check(r["error"] == "401", f"unknown element returns 401 ({r['error']})")
        r = rpc(item, "GetValue", key="cmi.core._children")
        check("lesson_status" in r["result"], "_children list returned")
        rpc(item, "Finish")

        print("\n4. total_time accumulates across attempts")
        rpc(item, "Initialize")
        rpc(item, "SetValue", key="cmi.core.session_time", value="0000:10:00.00")
        rpc(item, "Finish")
        rpc(item, "Initialize")
        r = rpc(item, "GetValue", key="cmi.core.total_time")
        check(r["result"] == "0000:10:00.00", f"first session recorded ({r['result']})")
        rpc(item, "SetValue", key="cmi.core.session_time", value="0000:05:30.00")
        rpc(item, "SetValue", key="cmi.core.exit", value="suspend")
        rpc(item, "Finish")
        rpc(item, "Initialize")
        r = rpc(item, "GetValue", key="cmi.core.total_time")
        check(r["result"] == "0000:15:30.00",
              f"second session accumulated ({r['result']})")
        r = rpc(item, "GetValue", key="cmi.core.entry")
        check(r["result"] == "resume",
              f"exit=suspend makes the next entry 'resume' ({r['result']})")
        rpc(item, "Finish")

        # ---------------- browser ----------------
        print("\n5. A real SCO discovers the API through the frame chain")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.goto(BASE + "/")
            page.wait_for_selector(".toc-item.launchable")

            n = page.locator(".toc-item.launchable").count()
            check(n == 9, f"player renders 9 activities ({n})")

            page.locator(".toc-item.launchable").nth(1).click()   # Lesson 2
            page.wait_for_timeout(900)
            sco = page.frame_locator("#sco")
            badge = sco.locator("#lms-state").inner_text()
            check("Connected to LMS" in badge,
                  f"SCO found window.API on the player window ({badge[:34]}...)")

            print("\n6. Learner activity reaches the database")
            for q in ("q1", "q2", "q3"):
                block = sco.locator(f'.question[data-qid="{q}"]')
                key = block.get_attribute("data-answer")
                idx = ["A", "B", "C", "D"].index(key)
                block.locator(".choice").nth(idx).click()
                page.wait_for_timeout(120)
            sco.locator("#complete-btn").click()
            page.wait_for_timeout(600)

            rep = get("/api/report")
            l2 = [r for r in rep["items"] if r["id"] == "ITEM-L02"][0]
            check(l2["status"] == "completed",
                  f"lesson_status persisted ({l2['status']})")
            check(l2["score"] == 100.0, f"score persisted ({l2['score']})")
            check(len(l2["interactions"]) == 3,
                  f"3 interactions persisted ({len(l2['interactions'])})")
            check(all(i["result"] == "correct" for i in l2["interactions"]),
                  "interaction results recorded")

            print("\n7. Player UI reflects the new status")
            page.wait_for_timeout(4200)          # tree polls every 4s
            cls = page.locator(".toc-item.launchable").nth(1).locator(".dot") \
                      .get_attribute("class")
            check("ok" in cls, f"activity marked complete in the tree ({cls})")
            label = page.locator("#progress-label").inner_text()
            check("1 of 9" in label, f"progress counter updated ({label})")

            print("\n8. API console captured the conversation")
            page.locator("#btn-console").click()
            page.wait_for_timeout(300)
            lines = page.locator(".console .line").count()
            check(lines > 10, f"API calls logged in the console ({lines} lines)")
            txt = page.locator(".console").inner_text()
            check("LMSInitialize" in txt and "LMSSetValue" in txt,
                  "console shows the SCORM method names")
            page.locator("#panel-close").click()

            print("\n9. Assessment scoring end to end")
            page.locator(".toc-item.launchable").nth(8).click()   # assessment
            page.wait_for_timeout(900)
            sco = page.frame_locator("#sco")
            count = sco.locator(".question").count()
            check(count == 20, f"assessment loaded ({count} questions)")
            for i in range(count):
                block = sco.locator(".question").nth(i)
                key = block.get_attribute("data-answer")
                idx = ["A", "B", "C", "D"].index(key)
                block.locator(".choice").nth(idx).click()
                page.wait_for_timeout(35)
            sco.locator("#complete-btn").click()
            page.wait_for_timeout(700)

            rep = get("/api/report")
            a = [r for r in rep["items"] if r["id"] == "ITEM-ASSESS"][0]
            check(a["status"] == "passed", f"assessment reports passed ({a['status']})")
            check(a["score"] == 100.0, f"assessment score recorded ({a['score']})")
            check(len(a["interactions"]) == 20,
                  f"20 interactions recorded ({len(a['interactions'])})")

            print("\n10. Progress report renders")
            page.locator("#btn-report").click()
            page.wait_for_timeout(400)
            body = page.locator("#panel-body").inner_text()
            check("Foundations" in body, "report lists activity titles")
            check("Passed" in body or "Completed" in body, "report shows statuses")
            rows = page.locator("#panel-body table").nth(1).locator("tbody tr").count()
            check(rows == 23, f"interaction table lists all interactions ({rows})")

            check(not errs, f"no uncaught JS errors in the player ({errs[:1]})")
            browser.close()

        print("\n11. Persistence survives a restart")
        httpd.shutdown()
        conn = sqlite3.connect(dbpath)
        n_attempts = conn.execute("SELECT COUNT(*) FROM attempt").fetchone()[0]
        n_cmi = conn.execute("SELECT COUNT(*) FROM cmi").fetchone()[0]
        n_int = conn.execute(
            "SELECT COUNT(*) FROM cmi WHERE key LIKE 'cmi.interactions.%.id'"
        ).fetchone()[0]
        conn.close()
        check(n_attempts >= 3, f"attempts written to SQLite ({n_attempts})")
        check(n_cmi > 60, f"CMI rows written ({n_cmi})")
        check(n_int == 23, f"interaction ids stored ({n_int})")

        store2 = Store(dbpath)
        session2 = Session(pkg, store2, "L-100", "Test, Learner")
        rep2 = session2.report()
        done = rep2["summary"]["completed"]
        check(done == 2, f"reloaded session sees prior completions ({done})")

    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        pkg.cleanup()
        os.unlink(dbpath)


if __name__ == "__main__":
    print("=" * 64)
    print("SCORM PLAYER - END TO END")
    print("=" * 64)
    main()
    print("-" * 64)
    if failures:
        print(f"  {len(failures)} FAILURES")
        for f in failures:
            print("   - " + f)
        sys.exit(1)
    print("  all end-to-end checks passed")
