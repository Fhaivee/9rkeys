#!/usr/bin/env python3
# EXSALA HERMES MOD · powered by Gienetic
"""9router usage dashboard — read-only view over ~/.9router/db/data.sqlite.

    python3 server.py --host 100.96.145.37 --port 9200

ponytail: stdlib http.server, no auth — bound to the Tailscale IP only, so the
tailnet is the perimeter. Add a token check if it ever leaves 100.64.0.0/10.
"""
import argparse, json, os, sqlite3, sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# HOME-independent so cron/systemd/root all resolve the same DB
DB = os.environ.get("NINE_ROUTER_DB") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".9router/db/data.sqlite")
PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")
OK = ("ok", "success")

def con():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    return c

def mask(k):
    return k if len(k) < 14 else f"{k[:6]}...{k[-4:]}"

def iso(days):
    """Start of the window, floored to UTC midnight: "last N days including today".

    usageDaily/series are whole-day buckets, so a precise timestamp cutoff made the
    KPI totals disagree with the chart by however much of the boundary day it skipped.
    """
    return window_start(days).strftime("%Y-%m-%dT%H:%M:%S")


def window_start(days):
    today = datetime.now(timezone.utc).date()
    return datetime.combine(today - timedelta(days=int(days) - 1), datetime.min.time(), timezone.utc)

def payload(days):
    c = con()
    since = iso(days)
    meta = {}
    for r in c.execute("select * from apiKeys"):
        meta[r["key"]] = dict(name=r["name"] or "unnamed", active=bool(r["isActive"]),
                              restricted=bool(r["accessRestricted"]),
                              allow=json.loads(r["accessAllow"] or "[]"),
                              created=r["createdAt"])

    keys = {}
    for r in c.execute(
        """select apiKey k, count(*) req, sum(promptTokens) pin, sum(completionTokens) pout,
                  coalesce(sum(cost),0) cost, max(timestamp) last,
                  sum(case when status not in ('ok','success') then 1 else 0 end) err
             from usageHistory where timestamp >= ? group by apiKey""", (since,)):
        keys[r["k"]] = dict(requests=r["req"], prompt=r["pin"] or 0, completion=r["pout"] or 0,
                            cost=round(r["cost"], 6), last=r["last"], errors=r["err"])

    models = {}
    for r in c.execute(
        """select apiKey k, model, count(*) n, coalesce(sum(cost),0) cost
             from usageHistory where timestamp >= ? group by apiKey, model
             order by cost desc""", (since,)):
        models.setdefault(r["k"], []).append(dict(model=r["model"], requests=r["n"],
                                                  cost=round(r["cost"], 6)))

    # daily series from the rollup table (cheap, 1 row/day)
    daily, days_list = {}, []
    # window must be exactly `days` whole UTC days, ending today — the same span the
    # usageHistory cutoff covers after iso() floors it to midnight.
    start = window_start(days).date().isoformat()
    for r in c.execute("select dateKey, data from usageDaily where dateKey >= ? order by dateKey", (start,)):
        d = json.loads(r["data"])
        rows = {}
        for k, v in (d.get("byApiKey") or {}).items():
            name = k.split("|")[0]
            cur = rows.setdefault(name, dict(cost=0.0, requests=0, prompt=0, completion=0))
            cur["cost"] += v.get("cost", 0)
            cur["requests"] += v.get("requests", 0)
            cur["prompt"] += v.get("promptTokens", 0)
            cur["completion"] += v.get("completionTokens", 0)
        for v in rows.values():
            v["cost"] = round(v["cost"], 6)
        daily[r["dateKey"]] = rows

    # the axis must be continuous: a day with no rollup row still occupies its slot
    d0 = window_start(days).date()
    ndays = (datetime.now(timezone.utc).date() - d0).days + 1
    days_list = [(d0 + timedelta(days=i)).isoformat() for i in range(ndays)]

    out = []
    for k, m in meta.items():
        u = keys.get(k, dict(requests=0, prompt=0, completion=0, cost=0.0, last=None, errors=0))
        out.append(dict(key=k, masked=mask(k), **m, **u,
                        models=models.get(k, [])[:5],
                        series=[round(daily.get(d, {}).get(k, {}).get("cost", 0), 6) for d in days_list]))
    total = sum(o["cost"] for o in out)
    for o in out:
        o["share"] = round(100 * o["cost"] / total, 1) if total else 0.0
    out.sort(key=lambda x: (-x["cost"], x["name"].lower()))

    totals = dict(cost=round(total, 6),
                  requests=sum(o["requests"] for o in out),
                  prompt=sum(o["prompt"] for o in out),
                  completion=sum(o["completion"] for o in out),
                  errors=sum(o["errors"] for o in out))
    return dict(period=days, generated=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                days=days_list,
                daily_total=[round(sum(v.get("cost", 0) for v in daily.get(d, {}).values()), 6) for d in days_list],
                daily_requests=[sum(v.get("requests", 0) for v in daily.get(d, {}).values()) for d in days_list],
                totals=totals, keys=out)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path in ("/", "/index.html"):
                with open(PAGE_FILE, "rb") as f:  # per-request read: edits need no restart
                    return self.send(200, f.read(), "text/html")
            if u.path == "/api/data":
                d = float(parse_qs(u.query).get("d", ["7"])[0])
                return self.send(200, json.dumps(payload(d)))
            if u.path == "/api/health":
                return self.send(200, '{"ok":true}')
        except Exception as e:  # ponytail: surface the error in-page instead of dying
            return self.send(500, json.dumps({"error": str(e)}))
        self.send(404, '{"error":"not found"}')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9200)
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), H)
    print(f"9router dashboard on http://{a.host}:{a.port}", flush=True)
    srv.serve_forever()

if __name__ == "__main__":
    main()
