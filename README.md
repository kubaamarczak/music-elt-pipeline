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

- Python 3.11+
- Docker Desktop
- A [Last.fm account](https://www.last.fm) with scrobbling enabled
- A Last.fm API key ([apply here](https://www.last.fm/api/account/create))

### 1. Clone & install dependencies

```bash
git clone https://github.com/kubaamarczak/music-elt-pipeline
cd music-elt-pipeline
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

Create a `.env` file in the project root:

```
LASTFM_API_KEY=your_api_key_here
LASTFM_USERNAME=your_lastfm_username
```

### 3. Configure dbt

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

### 4. Run the pipeline manually

```bash
# Extract & load Last.fm data
python extract.py
python load_to_duckdb.py

# (Optional) Load Spotify history
# Place StreamingHistory_music_*.json files in spotify_history/
python load_spotify.py

# Run dbt transformations
cd music_transform
dbt run

# Forecast for the next 7 days (writes forecast_daily)
cd ..
python forecast.py

# Start the dashboard
streamlit run dashboard.py
```

### 5. Start airflow (automated daily runs)

```bash
cd airflow
# mkdir -p logs plugins config     # on setup only
# echo "AIRFLOW_UID=$(id -u)" > .env     # on setup only
docker compose up -d
```

Then open [http://localhost:8080](http://localhost:8080) (login: `airflow` / `airflow`) and enable the `music_pipeline` DAG.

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

