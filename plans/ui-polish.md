# Plan — 9rkeys dashboard UI/UX polish (Apple design)

Repo: `~/.config/9rkeys` (branch `ui-polish`). Artifacts: page HTML, stdlib server,
CLI, WA recap. Only the **web dashboard** is in scope. `server.py`'s data layer,
`recap.py`, `9rkeys` CLI and `/etc/cron.d/9rkeys` must not change behavior.

Authority for taste: the `apple-design` skill (WWDC "Designing Fluid Interfaces",
"The Details of UI Typography", "Principles of Great Design"). Where this plan and
the skill disagree, the skill wins.

## Problem

The dashboard works but reads as a generic bootstrap-ish panel: no type scale, no
light mode, flat opaque header, an abrupt snap on row expand, a chart with a single
y label and no hover affordance, and a phone layout that just hides columns.

## Global Constraints (binding, verbatim — reviewers check these)

1. **No new dependencies.** Python stdlib + browser-native only. No CDN, no web
   fonts, no npm. The page must render fully offline (tailnet-only host).
2. **System font only**: `font: 100%/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`. No custom faces.
3. **Type is size-specific**: display/heading text gets negative tracking
   (`-0.02em` at ≥20px), body stays at `0`, all-caps micro labels get
   `+0.04em`–`+0.06em`. Never one fixed `letter-spacing` for everything.
4. **All numbers use `font-variant-numeric: tabular-nums`.**
5. **Two themes.** Dark is the default; light comes from
   `@media (prefers-color-scheme: light)`. Both token sets defined once in `:root`
   / media override. Body text contrast ≥ 4.5:1 and muted text ≥ 4.5:1 on its
   surface in BOTH themes.
6. **Reduced motion**: every transition/animation must be neutralized under
   `@media (prefers-reduced-motion: reduce)` → opacity/color only, `transform: none`,
   no springs, no height animation.
7. **Reduced transparency**: under `@media (prefers-reduced-transparency: reduce)`
   the translucent bars become solid and `backdrop-filter: none`.
8. **API contract unchanged**: `GET /api/data?d=<days>` returns the existing JSON
   shape; `GET /api/health`; `GET /` serves the page. Keys of the JSON payload are
   frozen (name, masked, allow, restricted, active, requests, prompt, completion,
   cost, errors, last, share, models[], series[], days[], daily_total[], totals{}).
9. **Auto-refresh must not disturb the reader**: every 60s the page refetches.
   Scroll position, which rows are expanded, and keyboard focus must survive.
   No flash of "loading", no layout jump. Only visibly change values that changed.
10. **Press feedback fires on pointer-down**, not on `click`. Any pressable row,
    pill, or button responds within one frame.
11. **Accessibility**: every interactive element reachable by Tab with a visible
    `:focus-visible` ring; expandable rows are `aria-expanded` and toggle on
    Enter/Space; charts have an accessible text alternative (`role="img"` +
    `aria-label` summarizing the series); no colour-only encoding of state
    (badges carry text, not just hue).
12. **Budget**: the served page stays under 24 KB and does zero network requests
    besides `/api/data`.
13. **Language**: all UI copy stays English; numbers/currency stay `$0.0000`
    (4 dp) / `$6.87` (2 dp) as they are now.
14. **Nothing regresses**: date-range pills (24h/7d/30d/90d), per-key table
    (key, req, in, out, cost, share, last seen), row expansion (top models +
    per-key daily cost), and the KPI cards all still work.

## Verification (every task)

```bash
cd ~/.config/9rkeys
python3 -c "import ast;ast.parse(open('server.py').read())"     # parses
node --check /tmp/page.js                                       # page JS valid (see task 1 helper)
curl -s -o /dev/null -w '%{http_code}\n' "http://100.96.145.37:9200/api/data?d=7"
python3 scripts/check-page.py                                   # written in Task 1
```

Screenshots for eyeballing: open `http://100.96.145.37:9200/` in the browser tool
at 1180×1200 and at 390×844.

---

## Task 1 — Extract the page to `page.html` + live reload

`PAGE = r"""..."""` currently lives inside `server.py` (about 9 KB of HTML/CSS/JS
with `{}` everywhere). Move it out so the UI can be edited as real HTML.

- Create `~/.config/9rkeys/page.html` containing exactly today's page markup,
  byte-identical behavior. Keep the `<script>` inline (no extra requests).
- `server.py`: delete the `PAGE` literal; in `do_GET` for `/` read
  `PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")`
  and serve its bytes as `text/html`. Read it per request (no caching) so edits
  need no restart. Add `X-Content-Type-Options: nosniff` on every response.
- Add `scripts/check-page.py` (stdlib): assert `page.html` exists, is < 24 KB, has
  balanced `<script>`/`<style>`, contains no `http://`/`https://` external URLs
  (regex on `src=`/`href=`/`url(`), and that the JS slice between `<script>` and
  `</script>` parses under `node --check` by writing it to a temp file and running
  `subprocess.run(["node","--check",tmp])` (skip that step with a warning if node
  is absent). Exit non-zero on failure.
- Commit.

Acceptance: `curl /` byte-matches `page.html`; `/api/data?d=7` unchanged; editing
`page.html` shows up on the next browser reload without `systemctl restart`.

## Task 2 — Design tokens, type scale, and materials

Rewrite the `<style>` block as a token system. No structural HTML changes yet.

- **Tokens** in `:root`: `--bg`, `--surface`, `--surface-2`, `--border`,
  `--fg`, `--muted`, `--accent`, `--warn`, `--bad`, `--ok`, plus a 4 px spacing
  scale (`--s1: 4px` … `--s8: 48px`), radii (`--r-sm: 6px`, `--r-md: 10px`,
  `--r-lg: 16px`), and one elevation ramp (`--e1`, `--e2`).
- **Light theme** via `@media (prefers-color-scheme: light)`: warm near-white
  background (`#fbfbfd`-ish), white surfaces, borders a shade darker than bg,
  fg `#1c1c1e`-ish, muted still ≥ 4.5:1. Keep the accent recognizably blue in both.
- **Type scale** (size/leading/tracking together, per skill §15):
  KPI value 28/1.05/-0.02em; section h1 20/1.2/-0.015em; table body 13/1.45/0;
  micro caps label 11/1.2/+0.05em; numeric cells 13/1.3/0 with tabular-nums.
  Thin the KPI values' weight to 600 (not 700+) — the big number is already loud.
- **Materials**: the page header (title + range pills) becomes a translucent
  sticky bar — `background: color-mix(in srgb, var(--bg) 72%, transparent)`,
  `backdrop-filter: blur(20px) saturate(180%)`, and a hairline bright top edge.
  Content scrolls under it. Add a scroll-edge fade (a 12px gradient mask below
  the bar) instead of a hard border. Under `prefers-reduced-transparency` it
  goes solid with `backdrop-filter: none`.
- **Grouping**: the 4 KPI cards get more space between groups and less within
  (proximity, per skill §16.7); cards lose their 1px border in favour of surface
  contrast + `--e1` shadow.
- No JS changes. Keep every selector the JS depends on (`.card .lab`, `.card .val`,
  `#tbl` wrappers, `tr.key`, `tr.detail`, `.bar`, `.track`, `.tag`, `.kk`, `.nm`,
  `#pills`, `#chart`, `#body`, `#cards`, `#meta`) — or update JS references in the
  same commit.

Acceptance: `scripts/check-page.py` passes; page has no hard-coded hex outside
`:root`/media token blocks; both themes screenshot correctly; `prefers-reduced-transparency`
flattens the header.

## Task 3 — Motion and interaction (fluid, interruptible)

- **Press feedback on pointer-down**: range pills and expandable rows use
  `:active` *plus* a `pointerdown` class toggle so feedback lands in the same
  frame; `transform: scale(0.985)` + a slight surface darken, released on
  `pointerup`/`pointercancel`/`pointerleave`.
- **Row expansion** animates instead of snapping: wrap the detail content in a
  grid wrapper (`display: grid; grid-template-rows: 0fr → 1fr`) with
  `transition: grid-template-rows 300ms cubic-bezier(0.32, 0.72, 0, 1)`. The
  reverse path uses the mirrored curve (`cubic-bezier(0.68, 0, 0.28, 1)`) per
  skill §7. The chevron rotates 90° on the same timing.
- **Chevron affordance**: every row gets a small chevron in a leading column so
  it is obvious rows open. Rows are `tabindex="0"`, `role="button"`,
  `aria-expanded`, toggled by click/Enter/Space.
- **Interruptible**: clicking the same row mid-transition must reverse from the
  current visual height — implement by switching the class (CSS transitions are
  interruptible for `grid-template-rows` since the computed value is read back).
- **Refresh without disturbance**: refetch must patch values in place — reuse the
  existing `<tr>` nodes when the key set is unchanged (update `textContent` only,
  no `innerHTML` rewrite), preserve expanded state and `document.activeElement`.
  If the key set changed, fall back to the current full re-render.
- **Reduced motion**: all of the above collapses to instant state changes with a
  150ms opacity fade.
- Also animate the KPI value change subtly (a 200ms opacity dip on the number
  that changed, no sliding counters).

Acceptance: expanding/collapsing a row mid-flight reverses smoothly; scroll
position and open rows survive two 60s refreshes (verify by holding the page ~2
min); `prefers-reduced-motion: reduce` removes height animation entirely.

## Task 4 — Data visualisation craft

- **Main bar chart**: add dashed y gridlines at 0 / 50% / 100% of max with tick
  labels on the left (`$0.00`, `$0.88`, `$1.76`), keep million-format ticks for
  large ranges (`$152`). Bars get a 2px top radius, a hover state (bar brightens +
  `<title>`-independent custom tooltip showing `date · $cost · n requests`), and a
  faint track behind each bar so empty days read as tracked zeros rather than gaps.
- **Hover tooltip**: one absolutely-positioned div, positioned from the hovered
  bar's bounding box, dismissed on pointerleave; keyboard users get the same text
  from each bar's `aria-label`.
- **X labels**: never collide — thin them out by available width
  (`Math.ceil(days / Math.floor(width / 64))`), show month-day, and mark today.
- **Per-key sparkline**: baseline + y-max label already exist; add a hover
  tooltip with date + cost, and dim (not hide) bars for days with no spend.
- **Tables in the detail panel**: models list gets a tiny inline share bar so the
  dominant model is obvious at a glance; numbers right-aligned and tabular.
- **Empty states**: "no requests in this window" for a key with zero usage, and a
  page-level empty state if the DB returns no keys.
- Charts keep `role="img"` + a summary `aria-label` (`"Cost per day, last 7 days,
  peak $1.76 on 28 Nov"`).

Acceptance: y ticks present in both themes; tooltip appears and disappears
correctly; labels never overlap at 24h/7d/30d/90d and at 390px; `aria-label` present.

## Task 5 — Responsive + accessibility pass

- **Sticky translucent header** works on scroll in both themes; no content hidden
  behind it (scroll-margin).
- **Phone (≤640px)**: the table becomes stacked cards — each key is a card with
  name + badges on line 1, `cost` large on the right, `req · tokens · share` as a
  muted metadata line, and `last seen` in the corner. Tapping the card expands
  the detail panel inside the card. No horizontal scroll anywhere, no clipping.
- **Tablet/desktop**: current layout, tightened grid; table header sticky under
  the page header.
- **A11y**: `:focus-visible` ring (2px accent, 2px offset) on pills, rows, and any
  new control; `aria-expanded` mirrors state; the range pills are a
  `role="tablist"`-free set of `aria-pressed` buttons; `prefers-contrast: more`
  gives solid surfaces with a defined border.
- **Safe areas**: respect `env(safe-area-inset-*)` on the phone layout.
- Full keyboard walkthrough: Tab reaches pills → rows; Enter expands; no focus trap.

Acceptance: at 390px no element is clipped (`document.documentElement.scrollWidth
=== clientWidth`), the card layout shows cost without scrolling; axe-core-style
manual check: every control focusable and labelled; both themes + reduced motion +
reduced transparency all screenshot clean.
