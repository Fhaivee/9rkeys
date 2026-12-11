# 9rkeys — 9router per-key usage monitor

Read-only monitoring on top of [9router](https://9router.com)'s own SQLite DB.
It answers one question: **which API key is spending my credits, and on what.**

No dependencies (Python stdlib + browser-native only), no schema changes, no writes
to 9router's database — it opens `data.sqlite` with `?mode=ro`.

**Live demo:** https://fhaivee.github.io/9rkeys/ — served from the exported snapshot
in `docs/`, so the chart, table, tooltips and both themes work in the browser.

| piece | path | what it does |
|---|---|---|
| CLI | `9rkeys` | per-key table in the terminal |
| web | `server.py` | dashboard on `:9200`, auto-refresh 60s |
| recap | `recap.py` | WhatsApp digest + per-key budget alerts |
| guard | `scripts/check-page.py` | validates the page (size, tags, no external URLs, JS parses) |

Data source: `~/.9router/db/data.sqlite`, opened read-only.

| table | gives |
|---|---|
| `usageHistory` | one row per request: masked `apiKey`, provider, model, tokens, cost, status |
| `usageDaily` | per-day rollup with a `byApiKey` breakdown (used for the charts) |
| `apiKeys` | names, `isActive`, `accessRestricted` + `accessAllow` (model whitelist) |

9router's HTTP API (`/api/usage`, `/api/keys`) answers 401 to an `sk-` key, so the
DB is the only reliable read path.

## Install

```bash
cp config.example.json config.json     # your own owner chat id + dashboard url
cp 9rkeys ~/.local/bin/                # CLI
systemctl --user enable --now 9rkeys-web.service
```

`config.json` is git-ignored: it holds your own WhatsApp chat id, which has no
business in a public repo. `config.example.json` shows the shape.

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
curl -s "http://127.0.0.1:9200/api/data?d=7" | jq .totals
```

Bound to the Tailscale IP only — the tailnet is the perimeter, no auth layer. If it
ever needs to be public, put Cloudflare + a token check in front first.

API: `/api/data?d=<days>` (1/7/30/90), `/api/health`.

- Range pills 24h / 7d / 30d / 90d; every window reconciles with the KPI totals
- Click a row (or Enter/Space on it) to expand top models + a 14-day sparkline
- Light and dark themes; `prefers-reduced-motion`, `-transparency` and `-contrast`
  are all honoured
- Charts carry `role="img"` with a summary label; every bar has its own `aria-label`
- The page is one file (`page.html`) served from disk per request, so a CSS/JS edit
  needs no restart. `scripts/check-page.py` guards it.

## WhatsApp recap

```bash
recap.py --dry           # print the digest
recap.py                 # send it now
recap.py --alerts --dry  # budget check only
```

- `config.json` — `owner` (chat id), `alert_usd_per_day`, `dashboard` url
- `wa.token` — Bearer token for the WhatsApp bridge at `127.0.0.1:3095`
  (lives in the bridge process env: `tr '\0' '\n' < /proc/<pid>/environ`)
- `alert-state.json` — names already alerted today, so the guard pings once per key

The guard only covers **today's** spend per key and stays silent unless a key
crosses `alert_usd_per_day`. The daily digest goes out at 08:00 WIB.

## Enforcing a quota (opt-in)

9router has no budget column, so the only cap its schema can hold is
`apiKeys.isActive`. `--enforce` flips it off once a key passes its token budget:

```bash
recap.py --enforce --dry   # show what would be disabled
recap.py --enforce         # disable those keys + one WhatsApp ping
```

```json
"budgets": {"Budi": 600000000, "Rina": 600000000},
"budget_window": "month"
```

- Budgets are keyed by `apiKeys.name` and counted as `promptTokens + completionTokens`
  since the start of the window (`month` = calendar month, `day` = local midnight).
- A key that is not in `budgets` is never touched. An empty map means enforcement
  is off, so a stale config can't disable anything.
- Idempotent: a disabled key stops matching, so repeat runs stay silent. Re-enable
  with `update apiKeys set isActive=1 where name='Budi'` (or the 9router UI) after
  the window rolls over.
- Block latency is the cron cadence (minutes), not per-request. For a hard 402 per
  request you still need a proxy in front of `:20128`.

`NINE_ROUTER_DB` overrides the DB path for all three entry points, which is what
makes a second, per-tenant instance possible:

```bash
NINE_ROUTER_DB=/home/abil/.9router/db/data.sqlite server.py --port 9210
```

## Changing the limits

```bash
$EDITOR config.json                  # alert_usd_per_day, budgets {name: tokens}, budget_window
sudo $EDITOR /etc/cron.d/9rkeys      # recap hour / guard cadence (server TZ is UTC)
```

## Known limits

- **It watches by default, and blocks softly if you ask.** `--enforce` flips
  `isActive` per key (minutes of lag, needs a writable DB). Hard per-request 402
  still needs a proxy in front of `:20128`.
- `usageHistory` grows forever (~36k rows after 5 months). Past ~1M rows, switch
  the CLI and `payload()` to read only `usageDaily`.
- Key names come from `apiKeys.name`; the masked key joins on the DB string.

## License

MIT
