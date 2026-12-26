# Release notes (draft)

Summary of changes from t131u to t154u, based on the git log. Draft for the upcoming release; edit freely.

## Data and performance

- **t141u**: three rollup tiers (5 min, 1 h, 6 h) for long plot ranges; history kept for 730 days;
  computed dashboard metrics stored in the database, with a "Recompute past data?" prompt when a formula changes.
- **t141u-c**: faster 7 d / 30 d loads (rollup cache, manifest cache, compact delta-encoded JSON), cached AC detector results,
  loading spinner on range buttons, newer range clicks cancel older requests.

## Download

- **t131u-t133u**: icon-only download buttons open a download popup with a time range (same picker as the sidebar),
  a checkbox tree of plots and axes, and CSV or TXT. Sidebar Export CSV kept.

## Dashboards (formerly "Pages")

- **t136u**: compact layout rows (name, cols, rows, icon, default, up, down, delete); duplicate cols × rows blocked;
  Sensor dependency under Metrics.
- **t137u / t138u**: plot and axis rows in the editor wrap on narrow screens.
- **t147u**: optional min-max **Band** in Plot settings, default off.
- **t148u**: Sensor dependency simplified to sensor name, interval and storage estimate.
- **t144u-t150u**: "charts" renamed to "plots" in labels and summaries.
- **t151u**: "Pages" renamed to **Dashboards** (labels only).

## Sensors

- **t146u**: Manage sensors redesigned like the dashboard editor: Back to Home, Delete sensor, Save changes, Cancel;
  numbered sections 1-7; Basic/Advanced switch removed; About popups; recoverable removal (folder moved to `drivers/_removed/`).
- **t148u**: no About on section 1; storage estimate muted and right-aligned; rounded inputs.
- **t151u**: 1. General with Sensor ID (read-only), Name and Description; Enabled moved to Home only; raw reading values in read-only boxes;
  wiring tables updated to the current wiring (IR on PA6, RF on PA1).

## Home and Controls

- **t141u / t141u-b / t144u / t145u**: Home Sensors and Dashboards rows with status, move up/down, show, download and a `>` link.
- **t150u**: Home Controls rows in the same style; Manage controls shell (`controllers.html`, `/hub/controllers`).
- **t151u**: "Controllers" renamed to **Controls**; control manifests shown in Manage controls; System & network always visible.
- **t152u**: hiding a control on Home also hides it in the top bar; the AC Remote page shows "Under development";
  "updated N sec ago" removed from System & network.
- **t153u**: control status shows "under dev".

## Documentation (t154u)

- About popups rewritten with bold subtitles and short bullet lists, and given short titles ("About sensors", ...).
- Section About popups added on Manage dashboards and Manage controls.
- New `docs/` folder with architecture, wiring, sensors, storage, dashboards, HTTP API, operations and these notes.

## Known limitations

- Controls (IR, RF) are wired but cannot transmit yet.
- The web app has no login.
- Some older Python tests still expect the old DHT11 setup and fail.
