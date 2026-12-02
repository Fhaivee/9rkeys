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
DB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".9router/db/data.sqlite")
OK = ("ok", "success")


def con():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    return c


def mask(k):
    return k if len(k) < 14 else f"{k[:6]}...{k[-4:]}"


def iso(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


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
    start = (datetime.now(timezone.utc) - timedelta(days=max(days, 30))).strftime("%Y-%m-%d")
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
        days_list.append(r["dateKey"])

    out = []
    for k, m in meta.items():
        u = keys.get(k, dict(requests=0, prompt=0, completion=0, cost=0.0, last=None, errors=0))
        out.append(dict(key=k, masked=mask(k), **m, **u,
                        models=models.get(k, [])[:5],
                        series=[round(daily.get(d, {}).get(k, {}).get("cost", 0), 6) for d in days_list]))
    total = sum(o["cost"] for o in out) or 1
    for o in out:
        o["share"] = round(100 * o["cost"] / total, 1)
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
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path in ("/", "/index.html"):
                return self.send(200, PAGE, "text/html")
            if u.path == "/api/data":
                d = float(parse_qs(u.query).get("d", ["7"])[0])
                return self.send(200, json.dumps(payload(d)))
            if u.path == "/api/health":
                return self.send(200, '{"ok":true}')
        except Exception as e:  # ponytail: surface the error in-page instead of dying
            return self.send(500, json.dumps({"error": str(e)}))
        self.send(404, '{"error":"not found"}')


PAGE = r"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>9router usage</title><style>
:root{--bg:#0b0d10;--card:#12151a;--bd:#22272f;--fg:#e6e9ee;--mut:#8b94a3;--acc:#4da3ff;--warn:#ffb020;--bad:#ff5c5c;--ok:#3ddc97}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:28px 20px 64px}
header{display:flex;flex-wrap:wrap;gap:12px;align-items:baseline;justify-content:space-between;margin-bottom:22px}
h1{font-size:19px;margin:0;font-weight:600;letter-spacing:-.01em}
.meta{color:var(--mut);font-size:12px}
.pills{display:flex;gap:6px;background:var(--card);border:1px solid var(--bd);border-radius:9px;padding:3px}
.pills button{background:none;border:0;color:var(--mut);padding:5px 12px;border-radius:7px;cursor:pointer;font:inherit;font-size:12.5px}
.pills button.on{background:#1e242d;color:var(--fg)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:13px 15px}
.card .lab{color:var(--mut);font-size:11px;text-transform:uppercase;letter-spacing:.05em}
.card .val{font-size:22px;font-weight:600;margin-top:5px;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.chart{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:14px 16px 12px;margin-bottom:20px}
.chart h2{font-size:12px;color:var(--mut);margin:0 0 10px;font-weight:500;text-transform:uppercase;letter-spacing:.05em}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--bd);border-radius:12px;overflow:hidden}
th{text-align:left;font-size:11px;color:var(--mut);font-weight:500;text-transform:uppercase;letter-spacing:.05em;padding:11px 12px;border-bottom:1px solid var(--bd);background:#0f1216}
th.r,td.r{text-align:right}
td{padding:11px 12px;border-bottom:1px solid var(--bd);vertical-align:middle}
tr:last-child td{border-bottom:0}
tr.key{cursor:pointer}
tr.key:hover td{background:#161b21}
.nm{font-weight:500}
.kk{font-family:ui-monospace,SFMono-Regular,monospace;font-size:11px;color:var(--mut)}
.tag{font-size:10px;border:1px solid var(--bd);color:var(--mut);border-radius:4px;padding:0 4px;margin-left:5px;vertical-align:1px;white-space:nowrap}
.tag.off{color:var(--bad);border-color:#40262a}
.tag.res{color:var(--warn);border-color:#403522}
.num{font-variant-numeric:tabular-nums}
.barcell{width:26%;min-width:130px}
.track{height:6px;background:#1a2028;border-radius:3px;overflow:hidden}
.bar{height:100%;background:var(--acc);border-radius:3px}
.share{font-size:11px;color:var(--mut);margin-top:4px;font-variant-numeric:tabular-nums}
.spark{display:block}
.detail{background:#0f1216;border:1px solid var(--bd);border-top:0}
.detail td{padding:0}
.inner{padding:14px 16px 18px;display:grid;grid-template-columns:1fr 260px;gap:22px}
@media(max-width:720px){.inner{grid-template-columns:1fr}}
/* phone: key + req + cost only, swipe not needed */
@media(max-width:640px){table{min-width:0}
 th:nth-child(3),td:nth-child(3),th:nth-child(4),td:nth-child(4),th:nth-child(6),td:nth-child(6),th:nth-child(7),td:nth-child(7){display:none}
 .allow{display:none}.kk{font-size:10px}
 .barcell{width:auto;min-width:88px}td{padding:10px 8px}th{padding:10px 8px}
 .card{padding:11px 12px}.card .val{font-size:19px}}
.inner h3{font-size:11px;color:var(--mut);margin:0 0 8px;text-transform:uppercase;letter-spacing:.05em;font-weight:500}
.mrow{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px solid #1a1f26;font-size:12.5px}
.mrow:last-child{border:0}
.mrow .mm{color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mrow .mv{color:var(--mut);white-space:nowrap;font-variant-numeric:tabular-nums}
.empty{color:var(--mut);padding:26px;text-align:center}
.tbl{overflow-x:auto;border-radius:12px}
@media(min-width:641px){table{min-width:640px}}
b.c{color:var(--acc)} b.w{color:var(--warn)}
</style></head><body><div class=wrap>
<header>
  <div><h1>9router · usage per key</h1>
  <div class=meta id=meta>loading…</div></div>
  <div class=pills id=pills>
    <button data-d=1>24h</button><button data-d=7 class=on>7d</button>
    <button data-d=30>30d</button><button data-d=90>90d</button>
  </div>
</header>
<div class=cards id=cards></div>
<div class=chart><h2>cost per day · all keys</h2><div id=chart></div></div>
<div class=tbl><table><thead><tr>
  <th>key</th><th class=r>req</th><th class=r>input</th><th class=r>output</th>
  <th class=r>cost</th><th class=barcell>share</th><th class=r>last seen</th>
</tr></thead><tbody id=body><tr><td colspan=7 class=empty>loading…</td></tr></tbody></table></div>
</div><script>
const $=s=>document.querySelector(s);
let d=7, open=new Set(), DAYS=[];
const h=n=>{n=+n||0;const u=['','K','M','B','T'];let i=0;while(Math.abs(n)>=1000&&i<4){n/=1000;i++}
  return (i?n.toFixed(1):Math.round(n).toLocaleString())+u[i]};
const ago=t=>{if(!t)return '—';const s=(Date.now()-Date.parse(t))/1000;
  for(const [w,l] of [[86400,'d'],[3600,'h'],[60,'m']]) if(s>=w) return Math.floor(s/w)+l+' ago';
  return 'just now'};
function spark(vals,w=110,ht=26,labels){
  if(!vals.length) return '';
  const mx=Math.max(...vals,1e-9), st=Math.max(1,Math.floor(w/vals.length)), lh=labels?14:0;
  const bars=vals.map((v,i)=>{
    const bh=Math.max(v>0?1.5:0,v/mx*ht);
    return `<rect x=${i*st} y=${ht-bh} width=${Math.max(1,st-1)} height=${bh} fill="${v>0?'#4da3ff':'#22272f'}" rx=1><title>${labels?labels[i]+': $'+v.toFixed(4):''}</title></rect>`}).join('');
  const first=labels?`<text x=0 y=${ht+lh-2} fill="#8b94a3" font-size=9>${labels[0].slice(5)}</text>`:'';
  const last=labels?`<text x=${w} y=${ht+lh-2} fill="#8b94a3" font-size=9 text-anchor=end>${labels[labels.length-1].slice(5)}</text>`:'';
  const ymax=`<text x=0 y=8 fill="#5c6472" font-size=9>$${mx.toFixed(2)}</text>`;
  return `<svg class=spark width=${w} height=${ht+lh}>${bars}${ymax}${first}${last}</svg>`}
function chart(vals,labels){
  const w=$('#chart').clientWidth||600, ht=118, mx=Math.max(...vals,1e-9), base=ht-16;
  if(!vals.length) return '<div class=empty>no data</div>';
  const step=Math.max(w/vals.length,16), bw=Math.min(step-4,42);
  const bars=vals.map((v,i)=>{const bh=Math.max(v>0?2:0,v/mx*(base-16));
    return `<rect x=${i*step+2} y=${base-bh} width=${bw} height=${bh} fill="${v>0?'#4da3ff':'#1a2028'}" rx=2><title>${labels[i]}: $${v.toFixed(4)}</title></rect>`}).join('');
  const every=Math.ceil(labels.length/8);
  const xs=labels.map((l,i)=>i%every===0?`<text x=${i*step+2} y=${ht-3} fill="#8b94a3" font-size=9>${l.slice(5)}</text>`:'').join('');
  const top=`<text x=0 y=9 fill="#8b94a3" font-size=9>$${mx.toFixed(2)}</text>`
    +`<text x=0 y=${base-3} fill="#5c6472" font-size=9>$0</text>`;
  const line=`<rect x=0 y=${base} width=${w} height=1 fill="#22272f"/>`;
  return `<svg width="100%" height=${ht} viewBox="0 0 ${w} ${ht}">${line}${bars}${xs}${top}</svg>`;
}
function row(k){
  const pct=Math.min(100,k.share*(k.cost>0?1:0));
  const main=`<tr class=key data-k="${k.key}">
    <td><span class=nm>${esc(k.name)}</span>
      ${k.active?'':'<span class="tag off">off</span>'}
      ${k.restricted?'<span class="tag res">restricted</span>':''}
      <div class=kk>${esc(k.masked)}</div>${k.allow.length?'<div class="kk allow">allow: '+esc(k.allow.join(', '))+'</div>':''}</td>
    <td class="r num">${k.requests.toLocaleString()}</td>
    <td class="r num">${h(k.prompt)}</td>
    <td class="r num">${h(k.completion)}</td>
    <td class="r num">$${k.cost.toFixed(4)}</td>
    <td class=barcell><div class=track><div class=bar style="width:${pct}%"></div></div>
      <div class=share>${k.share}%${k.errors?' · <b class=w>'+k.errors+' err</b>':''}</div></td>
    <td class="r num" style="color:var(--mut)">${ago(k.last)}</td></tr>`;
  if(!open.has(k.key)) return main;
  const models=k.models.length?k.models.map(m=>`<div class=mrow><span class=mm>${esc(m.model)}</span>
    <span class=mv>${m.requests} · $${m.cost.toFixed(4)}</span></div>`).join(''):'<div class=empty style="padding:8px">no requests</div>';
  return main+`<tr class=detail><td colspan=7><div class=inner>
    <div><h3>top models</h3>${models}</div>
    <div><h3>cost · last 14 days</h3>${spark(k.series.slice(-14),240,34,DAYS.slice(-14))}
      <div class=share style="margin-top:8px">tokens: ${h(k.prompt)} in / ${h(k.completion)} out</div></div>
  </div></td></tr>`;
}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load(){
  const r=await fetch('/api/data?d='+d); const j=await r.json();
  if(j.error){$('#body').innerHTML=`<tr><td colspan=7 class=empty>${esc(j.error)}</td></tr>`;return}
  const t=j.totals; DAYS=j.days;
  $('#meta').textContent=`last ${j.period}d · updated ${new Date(j.generated).toLocaleTimeString()} · auto-refresh 60s`;
  $('#cards').innerHTML=[['total cost','$'+t.cost.toFixed(4)],['requests',t.requests.toLocaleString()],
    ['tokens',h(t.prompt+t.completion)],['cost / request','$'+(t.requests?(t.cost/t.requests).toFixed(4):'0.0000')]].map(([a,b])=>`<div class=card><div class=lab>${a}</div><div class=val>${b}</div></div>`).join('');
  const n=Math.min(j.days.length,j.daily_total.length);
  $('#chart').innerHTML=chart(j.daily_total.slice(-Math.min(d===1?2:d,30)),j.days.slice(-Math.min(d===1?2:d,30)));
  $('#body').innerHTML=j.keys.map(row).join('');
}
document.addEventListener('click',e=>{
  const p=e.target.closest('#pills button');
  if(p){d=+p.dataset.d;[...$('#pills').children].forEach(b=>b.classList.toggle('on',b===p));load();return}
  const tr=e.target.closest('tr.key');
  if(tr){const k=tr.dataset.k;open.has(k)?open.delete(k):open.add(k);load()}
});
load(); setInterval(load,60000); addEventListener('resize',load);
</script></body></html>"""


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
