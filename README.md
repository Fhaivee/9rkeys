# 9rkeys — 9router per-key usage monitor

Read-only monitoring on top of 9router's own SQLite DB. No changes to 9router,
no new deps (stdlib only).

| piece | path | what it does |
|---|---|---|
| CLI | `~/.local/bin/9rkeys` | per-key table in the terminal |
| web | `~/.config/9rkeys/server.py` | dashboard, `http://100.96.145.37:9200` (tailnet only) |
| recap | `~/.config/9rkeys/recap.py` | WhatsApp digest + budget alerts |
| service | `9rkeys-web.service` (user unit) | keeps the web up, enabled |
| cron | `/etc/cron.d/9rkeys` | daily recap 08:00 WIB, guard every 2h |

Data source: `~/.9router/db/data.sqlite`
- `usageHistory` — one row per request, has `apiKey` (masked), provider, model, tokens, cost
- `usageDaily` — per-day rollup with `byApiKey` breakdown (used for the charts)
- `apiKeys` — names, `isActive`, `accessRestricted` + `accessAllow` (model whitelist)

The 9router HTTP API (`/api/usage`, `/api/keys`) answers 401 to an sk- key, so the
DB is the only reliable read path. Open it with `?mode=ro` — never write.

## CLI

```bash
9rkeys                   # last 7 days
9rkeys -d 1              # today
9rkeys -d 30 --models    # + top models per key
9rkeys --json            # machine readable
```

`*` after a name = restricted key (model whitelist), `(off)` = inactive.

## Web

```bash
systemctl --user status 9rkeys-web
curl -s "http://100.96.145.37:9200/api/data?d=7" | jq .totals
```

Bound to the Tailscale IP only — the tailnet is the perimeter, no auth layer.
If it ever needs to be public, put Cloudflare + a token check in front first.
Auto-refreshes every 60s. Click a row to expand top models + 14-day cost spark.

API: `/api/data?d=<days>` (1/7/30/90), `/api/health`.

## WhatsApp recap

```bash
~/.config/9rkeys/recap.py --dry          # print the digest
~/.config/9rkeys/recap.py               # send it now
~/.config/9rkeys/recap.py --alerts --dry # budget check only
```

- `config.json` — `owner` (chatId), `alert_usd_per_day` (default 0.25), `dashboard` url
- `wa.token` — Bearer token for the bridge at `127.0.0.1:3095`
  (lives in the bridge process env: `tr '\0' '\n' < /proc/<pid>/environ`)
- `alert-state.json` — names already alerted today, so the guard pings once per key per day

The guard only covers **today's** spend per key (cheap query, no LLM involved).
An alerted key is silenced until local midnight.

## Changing the limits

```bash
# per-key daily budget ping
$EDITOR ~/.config/9rkeys/config.json     # alert_usd_per_day

# recap hour / guard cadence (server TZ is UTC; WIB = UTC+7)
sudo $EDITOR /etc/cron.d/9rkeys
```

## Known limits (ponytail)

- No hard quota enforcement. 9router has no per-key budget field, so this watches
  and warns; it does not block. A 402-returning proxy in front of :20128 would,
  if it's ever needed.
- Storage accounting: `usageHistory` keeps everything (36k rows after ~5 months).
  Swap the CLI/`payload()` to read only `usageDaily` past ~1M rows.
- Key names come from `apiKeys.name`; the masked key joins on the DB string.
