# Pünktlich

Open-data pipeline on Swiss public transport punctuality (SBB / opentransportdata.swiss), with a dashboard of delays by line and hour of day.

*Pünktlich* is German for "punctual", which is what Switzerland is famous for. This project asks how true that is, line by line and hour by hour.

## What it does

1. **Fetches** the daily *Ist-Daten* (actual data) files: one row per stop of every journey, with scheduled vs. actual times, for trains, buses, trams and boats across Switzerland.
2. **Transforms** them into a clean table of stop events, then into a small aggregate of delays per day, line, hour and event type.
3. **Shows** them in a dashboard: punctuality by hour of day, ranking of lines, and a weekday × hour heatmap.

## Architecture

```mermaid
flowchart LR
    A[opentransportdata.swiss<br/>Ist-Daten v2 CSV, daily] -->|fetch| B[data/raw<br/>CSV]
    B -->|DuckDB: type, clean, unpivot| C[data/staging<br/>stop_events Parquet]
    C -->|DuckDB: aggregate| D[data/marts<br/>delays_by_line_hour Parquet]
    D --> E[Streamlit dashboard]
```

| Layer | Grain | Notes |
|---|---|---|
| raw | one row per stop of a journey | exactly as published, 400–600 MB per day |
| staging | one row per scheduled arrival or departure | typed timestamps, `delay_s`, flags; partitioned by operating day |
| mart | day × line × hour × event type | counts and sums only, so any filter gives a correct ratio |

## Quick start

```bash
pip install -e ".[dev]"

puenktlich fetch --last 3      # download the 3 most recent days (≈1.5 GB)
puenktlich build               # raw -> staging -> mart
puenktlich dashboard           # open the Streamlit app
```

To see the wiring work without downloading anything, `make sample` builds a tiny synthetic file from `tests/fixtures/` and opens the dashboard on it. The numbers there are made up for tests and mean nothing.

Older days are not offered by the daily listing. Download them from the portal's actual-data archive and run `puenktlich build --csv path/to/file.csv`.

Everything is stored under `data/` (override with `PUENKTLICH_DATA_DIR`). Re-running a day replaces it, so the pipeline is idempotent.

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
- **Counts in the mart, ratios at query time.** Storing `n_on_time` and `n_measured` rather than percentages means a dashboard filter (a product, an operator, a date range) never averages averages.
- **Staging kept separate from the mart.** If a metric definition changes, only the cheap mart step is rerun.
- **Schema check up front.** A file with missing columns fails immediately with a clear message instead of producing silent nulls.
- **Atomic downloads.** Files are written as `.part` and renamed, so an interrupted download is never mistaken for a complete one.

## Data source and attribution

Ist-Daten (actual data) v2 from [opentransportdata.swiss](https://opentransportdata.swiss), published by SBB and partners and listed on [opendata.swiss](https://opendata.swiss). Terms of use: open use, the source must be cited. Version 2 replaced the original dataset, which was discontinued on 30 June 2026.

This project is independent and not affiliated with SBB.

## Status and known limitations

- The code follows the documented v2 schema and is covered by tests on a small hand-made file. **It has not yet been run against a full real daily file.** The first thing to check on one is the distribution of `AN_PROGNOSE_STATUS` / `AB_PROGNOSE_STATUS`, since which values count as a measurement is the key assumption (see `ACTUAL_STATUSES` in `config.py`).
- Stop-level, not passenger-weighted: a delay at a quiet halt weighs as much as one at Zürich HB.
- Daylight-saving transitions are not handled specially.
- Journeys that are only partly cancelled or diverted have no flag in the source and are not distinguished.

## Roadmap

- Schedule the daily fetch + build (GitHub Actions cron or an orchestrator) and publish the small mart.
- Data-quality checks on each load (row counts, status distribution, share of measured events).
- Station-level view and a map.
- Compare with the published SBB punctuality figures as a sanity check.

## Development

```bash
make test    # pytest, including a Streamlit smoke test
make lint    # ruff
```
