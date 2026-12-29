# Dashboards

Dashboards are called *pages* in the code. They are stored in `data/pages.json` (atomic write, previous version in `.bak`).
A dashboard is shown at `page.html?id=<id>` and edited in **Manage dashboards** (`page-editor.html`).

## Dashboard object

| Key | Contents |
|---|---|
| `id` | `^[a-z0-9][a-z0-9_-]{0,63}$` (hyphens allowed), used in the URL |
| `title`, `description`, `icon` | Shown in the top bar and on the dashboard |
| `nav` | Top-bar order and visibility |
| `metrics` | Metric list (see below) |
| `charts` | Plots: `{id, title, axes: [{name, ticks, y_min, y_max, color, metrics}], type?, style?, series_style?}` |
| `layouts` | `{id, name, cols, rows, cells}`; `default_layout` |
| `detectors` | Enabled detector ids |
| `highlights`, `plot_defaults` | Highlight rules and plot defaults |

Metric, plot and layout ids follow `^[A-Za-z_][A-Za-z0-9_]*$`.

Current dashboards: `temp-humidity`, `air-quality`, `light`, `aht21-combo`.

## Metric tiers

| Tier | Source | Example |
|---|---|---|
| `raw` | A sensor reading | `aht20.temp` |
| `derived` | Per-sensor `def derive(raw)` | `aht20.feels_like` |
| `computed` | Python `def compute(sensors)` over raw/derived readings | `too_hot`: `sensors["aht20.feels_like"] >= 31.5` |

- `compute(sensors)` gets the referenced readings. A key with a dot (`"bh1750.lux"`) is a raw/derived sensor metric. A bare key without a dot (`"light_on"`) is a computed metric of the same dashboard (t171u). Cycles are rejected on save, and computed metrics of other dashboards cannot be referenced.
- Output: a finite number, `bool`, a string of at most 64 characters, or `None`.
- Staleness: inputs must be close in time, `max_skew = max(180 s, 2 × largest sampling interval)`. Otherwise the value is empty.
- Computed metrics are stored (`computed_readings`, text in `computed_text`) and can be recomputed when the formula changes. A recompute also recomputes metrics that depend on the changed ones, dependencies first.

### History helpers (t171u)

Available inside Python `compute(sensors)`. `metric` is `"sensor.field"` or a bare computed key of the same dashboard. `condition` is `None` (truthiness of the value) or a lambda that depends only on its argument, e.g. `lambda v: v > 10`. Each sample counts until the next one, capped at 180 s, so outages are not counted; the newest sample counts until the sample time. Time is Taipei time; weeks start Monday. A period starts at the latest (`begin of day/week/month` + `offset_s`) that is <= the sample time.

- `last_trigger(metric, condition=None, edge="rising", hold_s=0)`: time of the most recent edge. `edge` is `"rising"` (False to True), `"falling"` (True to False) or `"both"`. With `hold_s`, the new state must last that many seconds; the returned time is when the state changed. If the latest change has not held long enough yet, the previous valid trigger is returned. `None` if there is none.
- `first_trigger_since(metric, condition=None, start="day", offset_s=0, edge="rising", hold_s=0)`: time of the first trigger of this period, same edge and hold rules. `None` if none yet. Resets at each period boundary.
  - Bedtime: `fmt_time(first_trigger_since("bh1750.lux", lambda v: v > 10, "day", 20*3600, "falling", 600))` (period from 20:00, ignoring offs shorter than 10 min).
  - Wake time: `fmt_time(first_trigger_since("bh1750.lux", lambda v: v > 10, "day", 4*3600, "rising"))`.
- `sec_last(metric, condition=None, window_s)`: seconds the condition was true in the sliding window (`t - window_s`, `t`]. `window_s` is required.
- `sec_since(metric, condition=None, start="day", offset_s=0)`: seconds the condition was true since the period start. `start` is `"day"`, `"week"` or `"month"`. Tuesday-start week: `start="week", offset_s=86400`.
- `n_triggers_since(metric, condition=None, edge="rising", start="week", offset_s=0)`: number of edges since the period start.
- `sample_ts()`, `fmt_time(ts, fmt="%H:%M")` (adds the date when not the same day), `history(metric)` (samples of the last 7 days up to the sample time).
- The t166u helpers `last_change`, `on_seconds_by_day` and `days_on_over` were removed.

Light dashboard examples:
- Light switched: `on = last_trigger("bh1750.lux", lambda v: v > 10, "rising")`, `off = last_trigger("bh1750.lux", lambda v: v > 10, "falling")`; `"On since " + fmt_time(on)` if `sensors["bh1750.lux"] > 10`, else `"Off at " + fmt_time(off)`.
- Home today (hidden bool): `return sec_since("bh1750.lux", lambda v: v > 10, "day") > 7200`.
- Home days this week: `return n_triggers_since("home_today", None, "rising", "week")`.

## Plots

- A plot has an id, a title and one or more Y axes; each axis lists metric ids and has tick side, min/max and color.
- The same metric can be on several plots.
- Plot settings on the dashboard: auto-scale Y, **Band** (min-max band, default off), legend, and more.
- Long ranges use rollups (see [data-storage.md](data-storage.md)).

## Plot types

Each plot picks its own type with the icons in its header in the dashboard editor. Only options for that
type are shown. `type` defaults to `line`; `type` and every `style` key are left out while they have their
default value, so existing plots are stored and drawn as before. Changing a plot never affects formulas or
asks for a recompute.

| `type` | `style` keys (default first) |
|---|---|
| `line` | `dash` solid/dashed/dotted/none, `width` 1.7 (0.5-8), `marker` none/circle/square/diamond/triangle/cross, `marker_size` 3 (1-10), `opacity` 1 (0.1-1), `fill` false |
| `bar` | `bucket` 0 (auto) or 300-86400 s, `agg` avg/min/max/last, `layout` group/stack/overlap, `opacity` 0.85, `zero` true |
| `candle` | `bucket` 0 (auto) or 300-86400 s |
| `pie` | `agg` avg/latest/min/max/time, `hole` 0 (up to 0.75), `labels` both/pct/value, `opacity` 1 |
| `text` | `text` (up to 4000 characters), `size` s/m/l/xl (default m), `align` left/center/right, `color` `#rrggbb`, `hide_title` false |

- **Line**: options open from the sliders button. `series_style` maps a metric id to the same keys and
  overrides `style` for that metric. Markers are thinned out on dense data. `dash: none` without a marker
  draws circles. The **Stock market style** switch on the dashboard still turns line plots into candles.
- **Bar**: buckets follow the browser's local clock. A fixed bucket is widened if it is finer than the
  loaded data or would give over 300 bars. Stacking is per axis.
- **Pie**: metrics are kept in `axes[0].metrics` so downloads keep working. Shares compare several numeric
  metrics; `latest` uses the live value when the view ends now. `time` shows how long one metric (text, bool
  or a few discrete numbers) spent in each state. Zero slices stay in the legend, negative and non-numeric
  values are skipped with a note, and with more than eight slices the smallest are grouped as Other. Pie slices ignore a fixed
  "never plot" setting but follow user toggles.
- Pie and bar averages are means of the loaded points, as in the plot captions.
- **Text**: `# ` to `### ` headings, `**bold**`, `*italic*`, code spans, `-` and `1.` lists, `---` rules and
  `[label](url)` links (http, https or same site). `{{id}}` inserts a live value; `{{id.avg}}`, `.min` and
  `.max` summarize the range in view. HTML is shown as plain text.

Everything is computed in the browser from data the dashboard already loads (`static/charttypes.js`).

Example:

```json
{"id": "share", "title": "Power", "type": "pie", "style": {"hole": 0.6},
 "axes": [{"metrics": ["ac_w", "pc_w"]}]}
```

## Layouts

- N×M grids, 1-4 columns × 1-4 rows; each cell shows one plot.
- Each cols × rows combination can be used once (checked in the UI and on the server).
- One layout is the default; the dashboard sidebar can switch layouts.

## Sensor dependency

Under 2. Metrics, Manage dashboards lists the sensors used by the dashboard's metrics, with each sensor's
sampling interval and a storage estimate. The interval is the same setting as on Manage sensors.

## Dependency graph

The **Graph** button beside *Sensor dependency* opens an advanced, read-only view of the saved setup
(`GET /hub/pages/<id>/graph`, `?scope=all` for every dashboard). Edges run from inputs to the metrics
that use them. Each computed metric shows its update mode. Phones get an indented tree by default;
select a node for details and links to its sensor or dashboard.

Hints are advisory and never change anything:

| Code | Level | Meaning |
|---|---|---|
| `missing_sensor`, `missing_ref` | error | An input sensor, reading or computed metric does not exist |
| `cycle`, `invalid_expr`, `derive_error` | error | Circular dependency or invalid formula |
| `remote_on_change` | warn | An on-change metric uses a remote (MQTT) input; a schedule is steadier |
| `disabled`, `no_recent_data` | warn | An input sensor is off or has stopped reporting |
| `stale_input` | warn | An upstream computed input can be older than `max_skew` allows |
| `mixed_rates` | info | On-change inputs whose rates differ 3x or more |
| `period_on_change` | info | A day/week/month helper reruns with every sample |
| `oversampled` | info | An interval schedule at least twice as fast as its inputs |

## Detectors

- Python files with `def detect(data, params=None)`, stored in `data/detectors/` (shared) or `data/detectors/<dashboard id>/`.
- `data` = `{"series": {metric_id: [[ts, value], ...]}, "metrics": [...], "from": ts, "to": ts}`.
- Returns `{"intervals": [{"start", "end", "label"}], "summary": "..."}`.
- Allowed imports: `math`, `statistics`, `datetime`.
- Enabled detectors appear in the dashboard's **Additional Info** sidebar. Example: `ac_on` on Temp & Humidity.

## Download

- The download button opens a popup: time range (same picker as the sidebar), a checkbox tree (plots and axes), TXT or CSV.
- Sidebar **Export CSV** is kept.
- Per sensor: `GET /hub/drivers/<id>/export`.

## Manage dashboards page

Top bar: Back to Home, View dashboard, Delete dashboard, Save changes, Cancel. Delete buttons ask for confirmation. Sections:
1. General, 2. Metrics (+ Sensor dependency), 3. Plots, 4. Layouts, 5. Detectors.
Changes stay a draft until **Save changes**.
