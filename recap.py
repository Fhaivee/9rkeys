#!/usr/bin/env python3
# EXSALA HERMES MOD · powered by Gienetic
"""9router recap -> WhatsApp.

  recap.py            # daily digest (7d per-key summary)
  recap.py --alerts   # hourly: only pings when a key crosses its daily budget
  recap.py --dry      # print, don't send

Config: ~/.config/9rkeys/config.json  {"owner":"628...@s.whatsapp.net",
        "alert_usd_per_day":0.25, "dashboard":"http://100.96.145.37:9200"}
Token:  ~/.config/9rkeys/wa.token   (from the whatsapp-bridge process env)
"""
import json, os, sys, sqlite3, urllib.request
from datetime import datetime, timedelta, timezone

# /etc/cron.d runs with HOME=/root — derive paths from this file instead of ~
BASE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.dirname(os.path.dirname(BASE))  # ~/.config/9rkeys -> ~
CFG = os.path.join(BASE, "config.json")
TOKEN = os.path.join(BASE, "wa.token")
STATE = os.path.join(BASE, "alert-state.json")
DB = os.environ.get("NINE_ROUTER_DB") or os.path.join(HOME, ".9router/db/data.sqlite")
BRIDGE = "http://127.0.0.1:3095/send"


def cfg():
    with open(CFG) as f:
        c = json.load(f)
    # the real chat id lives in local config only; WA_OWNER lets CI/deploy override
    c.setdefault("owner", os.environ.get("WA_OWNER", "628XXXXXXXXXX@s.whatsapp.net"))
    c.setdefault("alert_usd_per_day", 0.25)
    c.setdefault("dashboard", "")
    # --enforce: {"<apiKeys.name>": <tokens>} for the current budget_window ("month" | "day").
    # Empty map = enforcement off, so an old config can never disable a key.
    c.setdefault("budgets", {})
    c.setdefault("budget_window", "month")
    return c


def db():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    return c


def keydata(days):
    c = db()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    meta = {r["key"]: r for r in c.execute("select * from apiKeys")}
    agg = {r["k"]: r for r in c.execute(
        """select apiKey k, count(*) req, sum(promptTokens+completionTokens) tok,
                  coalesce(sum(cost),0) cost, max(timestamp) last
             from usageHistory where timestamp>=? group by apiKey""", (since,))}
    rows = []
    for k, m in meta.items():
        a = agg.get(k)
        rows.append(dict(name=m["name"] or "unnamed", key=k,
                         cost=round((a["cost"] if a else 0), 4),
                         req=(a["req"] if a else 0),
                         tok=(a["tok"] if a else 0),
                         last=(a["last"] if a else None),
                         active=bool(m["isActive"]),
                         restricted=bool(m["accessRestricted"])))
    total = sum(r["cost"] for r in rows) or 1
    for r in rows:
        r["share"] = 100 * r["cost"] / total
    rows.sort(key=lambda r: -r["cost"])
    return rows, total


def tok(n):
    for u in ("", "K", "M", "B"):
        if abs(n) < 1000:
            return f"{int(n)}{u}"
        n /= 1000
    return f"{n:.0f}T"


def money(v):
    return f"${v:,.2f}" if v >= 1 else f"${v:.3f}"


def flags(rows, total):
    out = []
    for r in rows:
        if r["cost"] < 0.05:
            continue
        if r["share"] >= 20 and r["cost"] >= 0.5:
            out.append(f"*{r['name']}* makan {r['share']:.0f}% budget ({money(r['cost'])})")
        per = r["cost"] / r["req"] if r["req"] else 0
        if per >= 0.02:
            out.append(f"*{r['name']}* mahal per request: {money(per)} x {r['req']} req")
    idle = [r["name"] for r in rows if r["req"] == 0 and r["active"]]
    if idle:
        out.append("nganggur (0 req): " + ", ".join(idle))
    return out


def digest():
    rows, total = keydata(7)
    now = datetime.now()
    L = [f"📊 *9router recap* · {now:%d %b %Y}",
         f"7 hari terakhir · total *{money(total)}* · {sum(r['req'] for r in rows):,} req", ""]
    for r in rows:
        if not r["req"]:
            continue
        tag = "*" if r["restricted"] else ""
        L.append(f"• {r['name']}{tag} — {money(r['cost'])} ({r['share']:.0f}%) · "
                 f"{r['req']:,} req · {tok(r['tok'])} tok")
    f = flags(rows, total)
    if f:
        L += ["", "⚠️ cek:"] + [f"- {x}" for x in f]
    if cfg()["dashboard"]:
        L += ["", cfg()["dashboard"]]
    return "\n".join(L)


def alerts():
    """Cheap hourly guard: per-key spend since local midnight."""
    c = cfg()
    limit = float(c["alert_usd_per_day"])
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    since = midnight.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    d = db()
    today = {}
    for r in d.execute(
        """select apiKey k, coalesce(sum(cost),0) cost from usageHistory
            where timestamp>=? group by apiKey""", (since,)):
        today[r["k"]] = r["cost"]
    names = {r["key"]: (r["name"] or "unnamed") for r in d.execute("select * from apiKeys")}
    try:
        state = json.load(open(STATE))
    except Exception:
        state = {}
    daykey = midnight.strftime("%Y-%m-%d")
    state = state if state.get("day") == daykey else {"day": daykey, "sent": []}

    hot = [(names.get(k, k[:10]), v) for k, v in today.items()
           if v >= limit and names.get(k, k) not in state["sent"]]
    if not hot:
        json.dump(state, open(STATE, "w"))
        return None
    hot.sort(key=lambda x: -x[1])
    L = [f"⚠️ *9router budget alert* · {datetime.now():%H:%M}",
         f"key lewat {money(limit)} hari ini:", ""]
    L += [f"• {n} — {money(v)}" for n, v in hot]
    if cfg()["dashboard"]:
        L += ["", cfg()["dashboard"]]
    for n, _ in hot:
        state["sent"].append(n)
    json.dump(state, open(STATE, "w"))
    return "\n".join(L)


def window_start(kind):
    now = datetime.now().astimezone()
    if kind == "day":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def enforce(dry=False):
    """Soft cap: flip isActive=0 for keys past their token budget.

    9router has no budget column, so flipping isActive is the only enforcement
    its schema can hold without a 402 proxy in front of :20128. This is the one
    path that opens the DB writable; every other reader stays mode=ro.
    Idempotent: a disabled key stops matching, so repeat runs stay silent until
    the window rolls over and someone re-enables the key.
    """
    c = cfg()
    budgets = {k: int(v) for k, v in (c["budgets"] or {}).items()}
    if not budgets:
        return None
    since = window_start(c["budget_window"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    d = sqlite3.connect(DB, timeout=10)  # rw: single-row flips only, never a schema change
    d.row_factory = sqlite3.Row
    used = {r["k"]: r["tok"] or 0 for r in d.execute(
        "select apiKey k, sum(promptTokens+completionTokens) tok from usageHistory "
        "where timestamp>=? group by apiKey", (since,))}
    hit = []
    for r in d.execute("select key, name, isActive from apiKeys"):
        name = r["name"] or "unnamed"
        if name not in budgets or not r["isActive"]:
            continue
        got = used.get(r["key"], 0)
        if got < budgets[name]:
            continue
        hit.append((name, got, budgets[name]))
        if not dry:
            d.execute("update apiKeys set isActive=0 where key=?", (r["key"],))
    if not dry:
        d.commit()
    d.close()
    if not hit:
        return None
    hit.sort(key=lambda x: -x[1])
    L = [f"🛑 *9router quota enforce* · {datetime.now():%H:%M} · {c['budget_window']}",
         ("key lewat budget, isActive dimatikan:" if not dry
          else "key lewat budget, dry run (tidak diubah):"), ""]
    L += [f"• {n} — {tok(u)} / {tok(b)} tok" for n, u, b in hit]
    if c["dashboard"]:
        L += ["", c["dashboard"]]
    return "\n".join(L)


def live_token():
    """Token as the running bridge actually sees it (it rotates on bridge restart)."""
    import glob
    for env in glob.glob("/proc/[0-9]*/environ"):
        try:
            for kv in open(env, "rb").read().split(b"\0"):
                if kv.startswith(b"HERMES_WHATSAPP_BRIDGE_TOKEN="):
                    return kv.split(b"=", 1)[1].decode()
        except OSError:
            continue
    return None


def token():
    """wa.token, but self-heals from the bridge process env when stale."""
    try:
        t = open(TOKEN).read().strip()
    except OSError:
        t = ""
    if not t:
        t = live_token() or ""
        if t:
            open(TOKEN, "w").write(t)
    return t


def _post(t, body):
    req = urllib.request.Request(BRIDGE, data=body, method="POST", headers={
        "Authorization": "Bearer " + t, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, r.read().decode()


def send(text):
    body = json.dumps({"chatId": cfg()["owner"], "message": text}).encode()
    t = token()
    try:
        return _post(t, body)
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        fresh = live_token()
        if not fresh or fresh == t:
            raise
        open(TOKEN, "w").write(fresh)  # heal the stale file for next run
        return _post(fresh, body)


def deliver(msg, note="pesan"):
    """Send, but never let a broken bridge hide a change that already happened.

    ponytail: exit 1 on delivery failure so cron/CI can notice; the DB write is
    already committed and must not be rolled back.
    """
    try:
        print(*send(msg))
        return 0
    except Exception as e:
        print(msg)
        print(f"warning: {note}, tapi notifikasi gagal: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__.strip()); sys.exit(0)
    if "--enforce" in sys.argv:
        dry = "--dry" in sys.argv
        msg = enforce(dry)
        if msg is None:
            print("no key over budget"); sys.exit(0)
        if dry:
            print(msg); sys.exit(0)
        sys.exit(deliver(msg, "key sudah dimatikan"))
    msg = alerts() if "--alerts" in sys.argv else digest()
    if msg is None:
        print("no alert"); sys.exit(0)
    if "--dry" in sys.argv:
        print(msg); sys.exit(0)
    sys.exit(deliver(msg))
