#!/usr/bin/env python3
"""Malý Vlček hacker: a home-network check-up you play. Python 3.8+, no dependencies.

  python3 vlcek_hacker.py                      play in the browser
  python3 vlcek_hacker.py --demo               play against a made-up network
  python3 vlcek_hacker.py --no-game --i-own-this-network    plain scan
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import scanner as sc

VERSION = "0.4"
PAGE = Path(__file__).resolve().parent.parent / "assets" / "game.html"
OUT = Path.home() / ".maly-vlcek-hacker"
IDLE_LIMIT = 1800  # seconds without a sign of life from the page


def grade(score):
    return next(g for limit, g in ((95, "A"), (85, "B"), (70, "C"), (50, "D"), (0, "F")) if score >= limit)


def build_report(scan):
    results = sorted(scan.results.values(), key=lambda r: -sc.RANK[r["severity"]])
    network = hashlib.sha256(scan.gateway_mac.encode()).hexdigest()[:12] if scan.gateway_mac else None
    return {"tool": "maly-vlcek-hacker", "version": VERSION, "demo": scan.demo, "time": time.strftime("%Y-%m-%d %H:%M"),
            "network": network, "score": scan.score(), "grade": grade(scan.score()),
            "complete": scan.discovered and len(scan.results) == len(scan.plan),
            "tested": len(scan.results), "planned": len(scan.plan),
            "shots": scan.shots, "max_shots": sc.MAX_SHOTS, "short": scan.shots < sc.BASIC_SHOTS,
            "results": results, "checklist": sc.CHECKLIST}


def markdown(report, lang):
    cs = lang == "cs"
    lines = ["# %s%s" % ("Malý Vlček hacker – test domácí sítě" if cs else "Little Vlček Hacker – home network test", " (DEMO)" if report["demo"] else ""), "",
             "%s · %s %d/100 (%s)" % (report["time"], "skóre" if cs else "score", report["score"], report["grade"])]
    if not report["complete"]:
        lines.append(("Neúplný test: %d z %d." if cs else "Incomplete test: %d of %d.") % (report["tested"], report["planned"]))
    lines.append(("Rozsah: %d z %d výstřelů na level." if cs else "Scope: %d of %d shots per level.") % (report["shots"], report["max_shots"]))
    if report["short"]:
        lines.append("Zkrácený test: známka platí jen pro to, co se zkusilo." if cs else "Short test: the grade covers only what was tried.")
    lines.append("")
    for r in report["results"]:
        lines.append("- **%s** · %s · %s" % (r["label"][lang], r["severity"] if r["verdict"] != "unknown" else "unknown", r["detail"][lang]))
        if r["fix"]:
            lines.append("  - %s" % r["fix"][lang])
    lines += ["", "## " + ("Zkontroluj ručně" if cs else "Check by hand"), ""]
    lines += ["- [ ] " + c[lang] for c in report["checklist"]]
    return "\n".join(lines) + "\n"


def save_report(scan, lang):
    report = build_report(scan)
    prefix = "demo-" if scan.demo else ""
    OUT.mkdir(mode=0o700, exist_ok=True)
    path = OUT / (prefix + "report.json")
    if not hasattr(scan, "previous"):  # the report is saved more than once per game
        scan.previous = None
        try:
            old = json.loads(path.read_text("utf-8"))
            if old["network"] and old["network"] == report["network"] and old["complete"] and old.get("shots") == report["shots"]:
                scan.previous = old["score"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if scan.previous is not None:
        report["previous_score"] = scan.previous
    for target, text in ((path, json.dumps(report, ensure_ascii=False, indent=1)),
                         (OUT / (prefix + "report.md"), markdown(report, lang))):
        with open(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "w", encoding="utf-8") as f:
            f.write(text)
    return report


class NoConsent(Exception):
    pass


def start_command(lang):
    return '%s "%s" --lang %s' % ("py" if os.name == "nt" else "python3", Path(__file__).resolve(), lang)


class Game:
    def __init__(self, demo):
        self.make = sc.DemoScanner if demo else sc.Scanner
        self.token = secrets.token_urlsafe(24)
        self.scan = None
        self.saved = False
        self.consent = False
        self.seen = time.time()
        self.done = threading.Event()

    def call(self, action, data):
        if action == "ping":
            return {}
        if action == "quit":
            self.done.set()
            return {}
        if action == "hello":  # reads local settings only, sends no scan traffic
            self.consent = False
            self.scan = self.make()
            return dict(self.scan.info(), version=VERSION, command=start_command("cs" if data.get("lang") == "cs" else "en") + (" --demo" if self.scan.demo else ""))
        if action == "start":
            if data.get("own") is not True or not self.scan:
                raise NoConsent
            self.scan.choose_shots(data.get("shots", sc.BASIC_SHOTS))
            self.consent = True
            return {"plan": list(self.scan.plan.values())}
        if not self.consent:
            raise NoConsent
        if action == "shoot":
            res, wire = self.scan.recorded(self.scan.shoot, data["id"])
            return {"result": res, "score": self.scan.score(), "wire": wire}
        if action == "discover":
            plan, wire = self.scan.recorded(self.scan.discover)
            return {"plan": plan, "wire": wire}
        if action == "access":
            state, wire = self.scan.recorded(self.scan.access)
            return dict(state, wire=wire)
        if action == "report":
            self.saved = True
            return save_report(self.scan, "cs" if data.get("lang") == "cs" else "en")
        raise KeyError(action)


def make_handler(game):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):  # refuses DNS-rebinding requests
            return self.headers.get("Host") == "127.0.0.1:%d" % self.server.server_port

        def do_GET(self):
            if self.local() and self.path == "/":
                self.reply(200, PAGE.read_bytes(), "text/html")
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            token = self.headers.get("X-Token", "").encode("utf-8", "replace")
            if not self.local() or not secrets.compare_digest(token, game.token.encode()):
                return self.reply(403, b"{}")
            game.seen = time.time()
            try:
                size = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(size)) if 0 < size < 4096 else {}
                status, body = 200, game.call(self.path[len("/api/"):], data)
            except sc.NetError as e:
                status, body = 409, {"error": e.text}
            except NoConsent:
                status, body = 403, {}
            except (KeyError, ValueError, AttributeError, TypeError) as e:
                print("Bad request:", repr(e), file=sys.stderr)
                status, body = 400, {}
            except OSError as e:
                status, body = 500, {"error": sc.T("Chyba sítě: %s" % e, "Network error: %s" % e)}
            except Exception as e:  # keep the game alive and say what happened
                traceback.print_exc()
                status, body = 500, {"error": sc.T("Neočekávaná chyba: %r" % e, "Unexpected error: %r" % e)}
            self.reply(status, json.dumps(body, ensure_ascii=False).encode())
    return Handler


def play(args):
    game = Game(args.demo)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(game))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/#%s" % (server.server_port, game.token)
    print("Open the game: " + url, flush=True)
    print("Hru hraj v prohlížeči. Tohle okno nech otevřené." if args.lang == "cs" else
          "Play in the browser. Keep this window open.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        last = time.time()
        while not game.done.wait(1) and time.time() - game.seen < IDLE_LIMIT:
            if time.time() - last > 30:  # the computer was asleep; give the page time to come back
                game.seen = time.time()
            last = time.time()
    except KeyboardInterrupt:
        pass
    server.shutdown()
    if game.scan and game.scan.results:
        save_report(game.scan, args.lang)
        game.saved = True
    if game.saved:
        print("Report: %s" % (OUT / ("demo-report.md" if args.demo else "report.md")))
    else:
        print("Closed without testing anything.")


def plain(args):
    if not args.demo and not args.i_own_this_network:
        sys.exit("Only scan a network you own or have permission to test. Add --i-own-this-network to confirm.")
    scan = sc.DemoScanner() if args.demo else sc.Scanner()
    scan.choose_shots(args.shots)
    for cid in list(scan.plan):
        scan.shoot(cid)
    for check in scan.discover():
        scan.shoot(check["id"])
    print(markdown(save_report(scan, args.lang), args.lang))


def main():
    p = argparse.ArgumentParser(description="Malý Vlček hacker: a home-network check-up you play.")
    p.add_argument("--version", action="version", version="maly-vlcek-hacker " + VERSION)
    p.add_argument("--demo", action="store_true", help="made-up network, sends nothing")
    p.add_argument("--no-game", action="store_true", help="plain scan printed as text")
    p.add_argument("--i-own-this-network", action="store_true", help="confirm permission (needed with --no-game)")
    p.add_argument("--shots", type=int, choices=range(sc.MIN_SHOTS, sc.MAX_SHOTS + 1), default=sc.BASIC_SHOTS, metavar="3-15",
                   help="checks per level with --no-game; in the game the player chooses")
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--lang", choices=("cs", "en"), default="en", help="language of the saved report")
    args = p.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        (plain if args.no_game else play)(args)
    except sc.NetError as e:
        sys.exit(e.text[args.lang])


if __name__ == "__main__":
    main()
