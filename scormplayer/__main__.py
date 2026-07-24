"""Command line entry point: python -m scormplayer <package> [options]."""
from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser

from . import __version__
from .manifest import describe, ManifestError
from .package import load, Store, PackageError
from .server import Session, serve


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="scormplayer",
        description="Run a SCORM 1.2 package locally with full run-time tracking.")
    ap.add_argument("package", help="path to a .zip package or an extracted directory")
    ap.add_argument("-p", "--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=None,
                    help="SQLite file for progress (default: in-memory, not persisted)")
    ap.add_argument("--learner-id", default="learner-001")
    ap.add_argument("--learner-name", default="Local, Learner")
    ap.add_argument("--open", action="store_true", help="open a browser window")
    ap.add_argument("--inspect", action="store_true",
                    help="print the manifest summary and activity tree, then exit")
    ap.add_argument("-v", "--verbose", action="store_true", help="log HTTP requests")
    ap.add_argument("--version", action="version", version="scormplayer " + __version__)
    args = ap.parse_args(argv)

    try:
        pkg = load(args.package)
    except (PackageError, ManifestError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.inspect:
        print(describe(pkg.manifest))
        print()
        for it in pkg.manifest.flatten():
            mark = "SCO " if it.is_sco else ("ast " if it.launchable else "    ")
            pad = "  " * it.depth
            extra = f"  -> {it.href}" if it.href else ""
            print(f"  {mark}{pad}{it.title or it.identifier}{extra}")
        pkg.cleanup()
        return 0

    store = Store(args.db or ":memory:")
    session = Session(pkg, store, args.learner_id, args.learner_name)
    httpd = serve(session, args.host, args.port, verbose=args.verbose)

    url = f"http://{args.host}:{args.port}/"
    print(f"scormplayer {__version__}")
    print(f"  course   : {pkg.title}")
    print(f"  manifest : SCORM {pkg.manifest.scorm_version}, "
          f"{len(pkg.manifest.launchable_items())} launchable activities")
    print(f"  storage  : {args.db or 'in-memory (progress is lost on exit)'}")
    print(f"  serving  : {url}")
    print("  Ctrl-C to stop")

    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        httpd.server_close()
        pkg.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
