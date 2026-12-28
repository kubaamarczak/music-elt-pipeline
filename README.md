<h1>
      <img src="assets/icon.png" alt="" width="36" align="absmiddle">
      Music listening pipeline
</h1>

[![CI](https://github.com/kubaamarczak/music-elt-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/kubaamarczak/music-elt-pipeline/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-3.3-017CEE?logo=apacheairflow&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?logo=duckdb&logoColor=black)
![dbt](https://img.shields.io/badge/dbt-FF694B?logo=dbt&logoColor=white)
![Last.fm](https://img.shields.io/badge/Last.fm-D51007?logo=lastdotfm&logoColor=white)

A personal ELT pipeline that collects, transforms, predicts and visualizes my music listening history from **Last.fm** and **Spotify**. Built as a hands-on data engineering learning project.

> <p align="left">
>   <a href="https://kubaamarczak-music-elt-pipeline-dashboard.streamlit.app">
>     <img src="assets/badge-dashboard.png" alt="Open dashboard" width="200">
>   </a>
> </p>

---

## Dashboard

![main screen of the dashboard](assets/dashboard_main.png)
![top artists over time](assets/top_artists.gif)
![listening activity](assets/listening_activity.gif)

---

## Architecture

```
Last.fm API (daily incremental)         Spotify Export (one-time historical)
        |                                           |
        v                                           v
   extract.py                               load_spotify.py
        |                                           |
        v                                           v
  raw_scrobbles                             raw_spotify
        |                                           |
        +-------------------+-----------------------+
                            |
                            v
                     dbt (Transformations)
                            |
              +-------------+-------------+
              |             |             |
              v             v             v
         stg_scrobbles  top_artists   top_tracks
                                         |
                                  listening_duration
                            |
                            v
                       forecast.py
                            |
                            v
                      forecast_daily
                            |
                            v
                   Streamlit Dashboard
                            ^
                            |
                        Airflow
                  (daily at 08:00 UTC)
```

---

## Stack

| Layer | Tool | Purpose |
|---|---|---|
| Extract | Python + requests | Last.fm API pagination |
| Load | Python + DuckDB | Raw data storage |
| Transform | dbt + DuckDB | Staging & mart models |
| Orchestration | Apache Airflow | Daily scheduling via Docker |
| Prediction | Python + statsmodels | Forecasting next 7 days |
| Visualization | Streamlit + Plotly | Interactive dashboard |

---

## Project structure

```
music-etl-project/
├── extract.py               # Last.fm API extract (incremental)
├── load_to_duckdb.py        # Load raw scrobbles into DuckDB
├── load_spotify.py          # One-time Spotify history load
├── forecast_build.py        # Model development
├── forecast.py              # Prediction model based on weekday
├── dashboard.py             # Streamlit dashboard
├── music_transform/         # dbt project
│   ├── models/
│   │   ├── staging/
│   │   │   ├── sources.yml
│   │   │   └── stg_scrobbles.sql   # Combines Last.fm + Spotify
│   │   └── marts/
│   │       ├── top_artists.sql
│   │       ├── top_tracks.sql
│   │       └── listening_duration.sql
│   └── dbt_project.yml
└── airflow/
    └── dags/
        └── music_pipeline_dag.py
```

---

## Setup

### Prerequisites

- Python 3.12 or 3.13 (the pinned numpy does not support 3.11)
- For your own data: a [Last.fm account](https://www.last.fm) with scrobbling enabled and a Last.fm API key ([apply here](https://www.last.fm/api/account/create))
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

# Forecast for the next 7 days (writes forecast_daily)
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

# Forecast for the next 7 days (writes forecast_daily)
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

---

## dbt models

### Staging
- **`stg_scrobbles`** — Combines and cleans raw Last.fm and Spotify data into a unified view. Filters out skipped tracks and now-playing entries without timestamps.

### Marts
- **`top_artists`** — Play count per artist, with first/last listen dates
- **`top_tracks`** — Play count per track
- **`listening_duration`** — Daily listening activity with day-of-week breakdown

---

## Key concepts practiced

- **Incremental loading** — Only fetching new scrobbles since the last run using Last.fm's `from` timestamp parameter
- **ELT pattern** — Raw data lands in DuckDB first, transformations happen after
- **dbt source testing** — `not_null` and `unique` tests on staging models
- **Multi-source integration** — Combining API data (Last.fm) with file exports (Spotify)
- **Orchestration** — Dockerized Airflow DAG with task dependencies
- **Forecasting** - NegBin model for time-series count data

## Additional footage
![artist popularity](assets/artist_popularity.gif)
![heatmap](assets/heatmap.png)

