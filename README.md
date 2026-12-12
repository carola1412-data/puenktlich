# Pünktlich

Open-data pipeline on Swiss public transport punctuality (SBB / opentransportdata.swiss), with a dashboard of delays by line and hour of day.

**Live page: <https://carola1412-data.github.io/puenktlich/>** (rebuilt every day by GitHub Actions)

*Pünktlich* is German for "punctual", which is what Switzerland is famous for. This project asks how true that is, line by line and hour by hour.

## What it does

1. **Fetches** the daily *Ist-Daten* (actual data) files: one row per stop of every journey, with scheduled vs. actual times, for trains, buses, trams and boats across Switzerland.
2. **Transforms** them into a clean table of stop events, then into a small aggregate of delays per day, line, hour and event type.
3. **Publishes** a static page (plain HTML, CSS and SVG, no framework) with punctuality by hour of day, a ranking of lines, a weekday × hour heatmap and a comparison of transport types; every figure and table follows the transport-type filter. Every chart has a table view, and the page follows the light or dark setting of the device.

A Streamlit dashboard is included as well, for exploring the full data locally.

## Architecture

```mermaid
flowchart LR
    A[opentransportdata.swiss<br/>Ist-Daten v2 CSV, daily] -->|update| B[raw CSV<br/>one day at a time]
    B -->|DuckDB: type, clean, unpivot| C[staging<br/>stop_events Parquet]
    C -->|DuckDB: aggregate| D[marts<br/>delays_by_line_hour Parquet<br/>rolling 30 days]
    D -->|export| E[site/data/dashboard.json<br/>counts only]
    E --> F[GitHub Pages<br/>static page]
    D --> G[Streamlit<br/>local exploration]
```

| Layer | Grain | Notes |
|---|---|---|
| raw | one row per stop of a journey | exactly as published, 400–600 MB per day; deleted as soon as it is processed in CI |
| staging | one row per scheduled arrival or departure | typed timestamps, `delay_s`, flags; partitioned by operating day |
| mart | day × line × hour × event type | counts and sums only, so any filter gives a correct ratio |
| site data | three small tables (by hour, by line, line profiles) | one JSON file the page reads; the browser does the last aggregation |

The daily workflow (`.github/workflows/pages.yml`) keeps the mart for the last 30 days in a cache, adds the new day, exports the JSON and deploys `site/`. A normal run downloads one day. To publish, set *Settings → Pages → Source* to "GitHub Actions" once.

## Quick start

```bash
pip install -e ".[dev]"

# preview the page with synthetic demo data (nothing is downloaded)
puenktlich demo
python -m http.server -d site 8000      # then open http://localhost:8000

# real data
puenktlich update --days 30 --max-new 3   # newest days first, one at a time
puenktlich export                         # writes site/data/dashboard.json
puenktlich dashboard                      # optional: the Streamlit explorer
```

`puenktlich fetch --last 3` plus `puenktlich build` do the same in two explicit steps and keep the raw files, and `puenktlich build --csv file.csv` processes a file you downloaded yourself (older days come from the portal's actual-data archive).

Everything is stored under `data/` (override with `PUENKTLICH_DATA_DIR`). Re-running a day replaces it, so the pipeline is idempotent.

**About the demo data.** `puenktlich demo` generates invented journeys for a fictional operator ("DEMO") in the same CSV format and runs them through the real pipeline. It is how the page is tested and previewed, and the page shows a banner while it is displaying demo data. It says nothing about the real network. The committed `site/data/dashboard.json` is demo data until the first successful daily run replaces it.

## Metric definitions

- **Delay** of a stop event = actual time − scheduled time, per arrival or departure.
- **Measured** = not cancelled, has an actual time, and the forecast status is `REAL` or `ESTIMATED` (older files call it `GESCHAETZT`; both are accepted). Pure forecasts are not counted as measurements.
- **On time** = delay under 3 minutes. **Late** = 6 minutes or more. Both thresholds live in `src/puenktlich/config.py`.
- **Mean delay** treats early arrivals as 0, so earliness does not offset lateness.
- **Cancelled %** = cancelled stop events / all scheduled stop events. It counts stops, not journeys.
- **Hour of day** = hour of the *scheduled* time, in local time as published.
- Pass-through stops (the vehicle does not halt) are excluded.

## Design choices

- **DuckDB + Parquet instead of a database server.** The data is columnar, append-only by day and analysed in bulk, and a single machine handles it. DuckDB reads the CSV directly and writes partitioned Parquet, with no infrastructure to run.
- **Counts in the mart and in the JSON, ratios at query time.** Storing `n_on_time` and `n_measured` rather than percentages means a filter (a product, an operator, a date range) never averages averages. The static page relies on this: it recomputes every figure in the browser from counts.
- **A static page instead of a server.** The aggregate is a few MB, so there is nothing to host but files, and the page is free to serve, fast, and cannot go down because a server did.
- **A rolling window in CI.** Only the mart (a few MB per day) survives between runs. Raw CSVs and staging are deleted per day, and at most 10 new days are processed per run, so an empty cache fills over several runs instead of one very long one.
- **Staging kept separate from the mart.** If a metric definition changes, only the cheap mart step is rerun.
- **Schema check up front.** A file with missing columns fails immediately with a clear message instead of producing silent nulls.
- **Atomic downloads.** Files are written as `.part` and renamed, so an interrupted download is never mistaken for a complete one.

## Data source and attribution

Ist-Daten (actual data) v2 from [opentransportdata.swiss](https://opentransportdata.swiss), published by SBB and partners and listed on [opendata.swiss](https://opendata.swiss). Terms of use: open use, the source must be cited. Version 2 replaced the original dataset, which was discontinued on 30 June 2026.

This project is independent and not affiliated with SBB.

## Status and known limitations

- The code follows the documented v2 schema and is covered by tests on a small hand-made file and on the synthetic demo data. **It has not yet been run against a full real daily file, and the daily workflow has not yet run on GitHub.** The first things to check on real data are the distribution of `AN_PROGNOSE_STATUS` / `AB_PROGNOSE_STATUS` (which values count as a measurement is the key assumption; see `ACTUAL_STATUSES` in `config.py`), the way the catalog lists the daily files, and how long a day takes to process on a CI runner. The first automated run on GitHub was answered with `403 Forbidden` by the portal's API. The downloader now identifies itself with a proper user agent and falls back to the opendata.swiss catalog, which lists the same files; whether that is enough is not yet confirmed, and if it fails the error names what each catalog answered.
- Stop-level, not passenger-weighted: a delay at a quiet halt weighs as much as one at Zürich HB.
- The static page shows the last 30 days as a whole, with filters for transport type (one, several or all together) and arrival/departure, plus a table that compares the transport types side by side. Each transport type keeps one fixed colour everywhere (buttons, tables, bars and one line per type in the hour chart), chosen in the order of a palette checked for colour-blind readers. Hour-by-hour profiles are exported for the 400 busiest lines only.
- Daylight-saving transitions are not handled specially.
- Journeys that are only partly cancelled or diverted have no flag in the source and are not distinguished.

## Roadmap

- Data-quality checks on each load (row counts, status distribution, share of measured events), shown on the page.
- Station-level view and a map.
- Compare with the published SBB punctuality figures as a sanity check.

## Development

```bash
make test    # pytest, including Streamlit and pipeline tests
make lint    # ruff
make site    # build the demo data and serve the page locally
```
