<h1>
      <img src="assets/icon.png" alt="" width="36" align="absmiddle">
      Music listening pipeline
</h1>

[![CI](https://github.com/kubaamarczak/music-elt-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/kubaamarczak/music-elt-pipeline/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-3.3-017CEE?logo=apacheairflow&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?logo=duckdb&logoColor=black)
![dbt](https://img.shields.io/badge/dbt-FF694B?logo=dbt&logoColor=white)
![Last.fm](https://img.shields.io/badge/Last.fm-D51007?logo=lastdotfm&logoColor=white)

A personal ELT pipeline that collects my music listening history from **Last.fm** and **Spotify**, cleans and enriches it, forecasts the next seven days and shows the result in a public dashboard. It runs once a day.

You can run it without any account: [the setup](#setup) includes made-up sample data.

I built it to learn data engineering by running a small pipeline for real. This page follows the data from start to finish and explains why each tool is there.

> <p align="left">
>   <a href="https://kubaamarczak-music-elt-pipeline-dashboard.streamlit.app">
>     <img src="assets/badge-dashboard.png" alt="Open dashboard" width="200">
>   </a>
> </p>

**On this page:** [Dashboard](#dashboard) · [How the data flows](#how-the-data-flows) · [Why these tools](#why-these-tools) · [Concepts in the code](#concepts-in-the-code) · [Known limits](#known-limits) · [Project structure](#project-structure) · [Setup](#setup)

---

## Dashboard

![Dashboard overview with totals, top artists and top tracks](assets/dashboard_main.jpg)

![Heatmap of plays by weekday and hour](assets/heatmap.jpg)

Screenshots on this page are from 28 December 2026. The app sleeps when nobody uses it, so the first visit may need a click and a short wait.

---

## How the data flows

```mermaid
flowchart TD
    lastfm([Last.fm API])
    spotify([Spotify export<br/>JSON files])
    deezer([Deezer API])

    subgraph dag [Airflow DAG, daily at 08:00 UTC]
        extract[extract.py<br/>new scrobbles only]
        load[load_to_duckdb.py]
        dbt[dbt run<br/>staging, then marts]
        forecast[forecast.py<br/>next 7 days]
        export[export_parquet.py]
        upload[upload_db_to_hf.py]
        extract --> load --> dbt --> forecast
        forecast --> export
        forecast --> upload
    end

    subgraph manual [Run by hand]
        loadsp[load_spotify.py<br/>once]
        enrich[enrich.py<br/>when there are new tracks]
    end

    db[(music_pipeline.duckdb<br/>raw, staging, marts, forecast)]
    hf[(Hugging Face<br/>private dataset)]
    files[(Parquet files)]
    app[Streamlit dashboard]
    pbi[Power BI]

    lastfm --> extract
    spotify --> loadsp
    deezer --> enrich
    load & dbt & forecast <-.-> db
    loadsp -.-> db
    enrich <-.-> db
    db -.-> export & upload
    upload --> hf --> app
    export --> files --> pbi
```

Solid arrows show the order of the steps and where the data goes. Dotted arrows show reads and writes on the database.

| Step | Script | Reads | Writes |
|---|---|---|---|
| 1. Extract | `extract.py` | Last.fm API, from the newest stored play onwards | `raw_scrobbles.json` |
| 2. Load | `load_to_duckdb.py` | `raw_scrobbles.json` | `raw_scrobbles` |
| 2b. Load history (once) | `load_spotify.py` | Spotify export files | `raw_spotify` |
| 3. Transform | `dbt run` | Raw tables, `track_metadata`, `album_covers` | `stg_scrobbles` and five marts |
| 3b. Enrich (by hand) | `enrich.py` | Tracks in `stg_scrobbles` without metadata, Deezer API | `track_metadata` |
| 4. Forecast | `forecast.py` | `stg_scrobbles` | `forecast_daily` |
| 5. Publish | `upload_db_to_hf.py` | The whole DuckDB file | Private Hugging Face dataset |
| 5b. Export | `export_parquet.py` | Five result tables | `exports/*.parquet` |
| 6. Show | `dashboard.py` | Local DuckDB file, or the copy on Hugging Face | Nothing, it opens the file read-only |

Enrichment sits beside the main path. It needs `stg_scrobbles` to know which tracks exist, and its result reaches the marts on the next `dbt run`. The models themselves are described in [music_transform/README.md](music_transform/README.md).

---

## Why these tools

| Tool | Job here | Why this one | What it costs |
|---|---|---|---|
| **Python + requests** | Extract | One paginated API does not need an extraction framework. Retries with backoff cover rate limits and server errors. <!-- inferred --> | Paging, retries and the incremental start are my own code to maintain. |
| **DuckDB** | Store and query | The data is tens of thousands of rows read by analytical queries. DuckDB does that in one file, with no server to run or pay for. <!-- inferred --> | One process can write at a time, so the DAG runs its writing steps in sequence. |
| **dbt** | Transform | Each table is a `SELECT` in version control, and `ref()` works out the build order. <!-- inferred --> | An extra tool and profile for a small number of models. |
| **Airflow** | Schedule | Each step is a separate task with its own log and retry, so a failed forecast does not mean extracting again. It is also the scheduler I wanted to learn. <!-- inferred --> | Far heavier than cron: several containers for one daily job. |
| **Deezer API** | Enrich | It returns covers, genre and track length, and the endpoints used here need no API key. <!-- inferred --> | Tracks are matched by name, so some are missed. |
| **statsmodels** | Forecast | It fits a negative binomial model, which suits daily counts, and gives a range as well as a number. <!-- inferred --> | It only knows the weekday, not trends or holidays. |
| **Hugging Face dataset** | Publish | The hosted dashboard cannot see my computer. DuckDB is one file, so a private dataset is enough to hand it over. <!-- inferred --> | The whole file is uploaded every day. |
| **Parquet** | Export | Typed, compact files that Power BI can read without a DuckDB driver. <!-- inferred --> | A second copy of the results. |
| **Streamlit + Plotly** | Show | The dashboard stays in Python and SQL, with interactive charts and free hosting. <!-- inferred --> | Less control over layout than a custom front end. |

---

## Concepts in the code

### ELT instead of ETL
Raw plays are stored first and cleaned afterwards, inside the database. If a cleaning rule changes, I edit the SQL and run dbt again. Nothing has to be fetched from the API a second time.

### Incremental loading
`extract.py` looks up the newest stored timestamp and passes it to Last.fm as `from`, so a daily run fetches a page or two and not the whole history. `load_to_duckdb.py` checks the timestamp again before inserting, so loading the same file twice adds nothing.

This is also why the DAG has `catchup=False`: after a missed day, the next run picks up from the last stored play by itself. <!-- inferred -->

### Combining two sources without counting twice
Last.fm and Spotify can both record the same play. `stg_scrobbles` uses Spotify only for the time before the first Last.fm scrobble, which gives one clean cut-over and no fuzzy matching of timestamps. The cost is that a later gap in Last.fm is not filled from Spotify.

The same model groups artists by a lower-case key and shows the most frequent spelling, so "Artist" and "artist" count as one.

### Enrichment that admits what it does not know
`enrich.py` searches Deezer and accepts a match only if the names are similar enough (a score of 85 out of 100). Misses are stored as `not_found`, so they are not looked up again. The most played tracks go first, so covers appear where they are most visible.

Last.fm does not say how long I listened. `plays_enriched` fills that in and labels each value in `listened_basis`:

| Value | Meaning |
|---|---|
| `measured` | Listening time from the Spotify export |
| `track_length` | Full length of the track, so an upper bound |
| `average` | No match, so the average track length |

### Orchestration
The tasks run in order: extract, load, transform, forecast. Export and upload then run side by side, because both only read the finished database. Each task retries once after five minutes. The Hugging Face token comes from an Airflow Variable, not from the code.

### Forecasting counts
Plays per day are whole numbers, never negative, and vary more than their average suggests. A normal distribution fits that badly and a Poisson model gives ranges that are too narrow. The negative binomial model has an extra parameter for the spread. <!-- inferred -->

`forecast_build.py` is the experiment behind it. It tests simple averages, Holt-Winters, ARIMA, LightGBM and the negative binomial model on past days. The models are trained on earlier days and tested on later ones. `forecast.py` is the version that runs daily:

- It uses the weekday, and falls back to a plain average level with less than eight weeks of data.
- It leaves out today, because the day is not over.
- It stops with an error when the data is more than two days old, because an old forecast would look current.

![Forecast for the next seven days, with an 80% range for each day](assets/forecast.jpg)

Every forecast is kept, so the dashboard can compare past predictions with what happened. Red bars fell outside the 80% range:

![Backtest of past forecasts](assets/backtest.jpg)

### Checks
On every push and pull request to `main`, CI lints the Python code, compiles the core scripts and runs `dbt parse`, which checks that the models are valid and refer to each other correctly. It does not run the models on data.

---

## Known limits

- There are no dbt tests yet, so a wrong value in the data would not stop a run.
- `enrich.py` is not part of the DAG. New tracks have no cover until I run it.
- The `album_covers` table holds covers I set by hand. The script for it is not in this repository.
- Airflow runs on my own computer, so the data is only fresh when that computer was on. <!-- inferred -->

---

## Project structure

```
music-elt-pipeline/
├── extract.py               # Last.fm API extract (incremental)
├── load_to_duckdb.py        # Load raw scrobbles into DuckDB
├── load_spotify.py          # One-time Spotify history load
├── enrich.py                # Covers, genre and track length from Deezer
├── forecast_build.py        # Model experiments and backtests
├── forecast.py              # Daily forecast, weekday model
├── db_tables.py             # Creates the metadata tables
├── sample_data.py           # Made-up listening history, no API key needed
├── export_parquet.py        # Result tables as Parquet for Power BI
├── upload_db_to_hf.py       # Publish the database for the dashboard
├── dashboard.py             # Streamlit dashboard
├── music_transform/         # dbt project
│   ├── README.md            # What each model does
│   └── models/
│       ├── staging/         # sources.yml, stg_scrobbles
│       └── marts/           # top_artists, top_tracks, listening_duration,
│                            # plays_enriched, album_stats
├── airflow/
│   ├── dags/music_pipeline_dag.py
│   └── docker-compose.yaml
└── .github/workflows/ci.yml # Lint, compile, dbt parse
```

---

## Setup

### Prerequisites

- Python 3.12 or 3.13
- For your own data: a [Last.fm account](https://www.last.fm) with scrobbling enabled and a Last.fm API key ([apply here](https://www.last.fm/api/account/create); **costs 5$ per month** as of 01/12/2026)
- For the scheduled runs in step 4: Docker Desktop

No Last.fm account? Follow step 1, step 2 and **3a**. The sample data needs no API key.

### 1. Clone & install dependencies

```bash
git clone https://github.com/kubaamarczak/music-elt-pipeline
cd music-elt-pipeline
python -m venv venv
source venv/bin/activate     # Windows: venv\Scripts\activate
pip install -r requirements.txt -r music_transform/requirements.txt
```

The second file installs dbt. It is separate because the deployed dashboard does not need dbt.

### 2. Configure dbt

Create `music_transform/profiles.yml`:

```yaml
music_transform:
  target: dev
  outputs:
    dev:
      type: duckdb
      path: ../music_pipeline.duckdb
      schema: main
```

### 3a. Run with synthetic sample data

`sample_data.py` generates about 18 months of listening history. **All artists, albums, tracks and plays are made up**, and the dashboard says so at the top. The files have the same format as the real sources, so every later step is the real pipeline code.

```bash
# Generate sample data (replaces extract.py, the Spotify export and enrich.py)
python sample_data.py

# Load the raw data into DuckDB
python load_to_duckdb.py
python load_spotify.py

# Run dbt transformations
cd music_transform
dbt run
cd ..

# Forecast for the next 7 days
python forecast.py

# Start the dashboard
streamlit run dashboard.py
```

The sample ends yesterday, and `forecast.py` rejects data that is out of date. To repeat the run on a later day, start again from `python sample_data.py`.

Before you switch to your own data, delete the sample with `python sample_data.py --remove`. Stop the dashboard first.

### 3b. Run with your own data

Create a `.env` file in the project root:

```
LASTFM_API_KEY=your_api_key_here
LASTFM_USERNAME=your_lastfm_username
```

```bash
# Extract & load Last.fm data
python extract.py
python load_to_duckdb.py

# (Optional) Load Spotify history
# Place all StreamingHistory_music_*.json files in spotify_history/
python load_spotify.py

# Run dbt transformations
cd music_transform
dbt run
cd ..

# (Optional) Fetch covers, genres and track lengths from Deezer (no API key needed).
# Looks up the 300 most played new tracks per run, so repeat it for a long history.
python enrich.py
cd music_transform
dbt run     # adds the new metadata to the models
cd ..

# Forecast for the next 7 days
python forecast.py

# Start the dashboard
streamlit run dashboard.py
```

`dbt run` appears twice because `enrich.py` reads the tracks from `stg_scrobbles`, which dbt builds first. Without `enrich.py` the pipeline still works, but the dashboard shows no covers or albums.

### 4. Start Airflow (automated daily runs)

Set up your own data first (3b). Then, once:

```bash
cd airflow
mkdir -p logs plugins config
echo "AIRFLOW_UID=$(id -u)" > .env
```

Start Airflow:

```bash
docker compose up -d
```

Then open [http://localhost:8080](http://localhost:8080) (login: `airflow` / `airflow`) and enable the `music_pipeline` DAG.

The last task, `upload`, copies the database to a Hugging Face dataset for the deployed dashboard. It needs an Airflow variable `HF_TOKEN` and your own `HF_REPO_ID` in `airflow/dags/music_pipeline_dag.py`. Without them only this task fails.
