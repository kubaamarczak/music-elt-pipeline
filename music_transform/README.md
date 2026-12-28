# dbt project: music_transform

This is the transform step of the [music listening pipeline](../README.md). It turns raw plays into tables that the dashboard, the forecast and the Parquet export can use.

```mermaid
flowchart LR
    rs[(raw_scrobbles)] --> stg[stg_scrobbles]
    rp[(raw_spotify)] --> stg
    stg --> ta[top_artists]
    stg --> tt[top_tracks]
    stg --> ld[listening_duration]
    stg --> pe[plays_enriched]
    tm[(track_metadata)] --> pe
    pe --> al[album_stats]
    ac[(album_covers)] --> al
```

## Sources

Python scripts create these tables. They are declared in `models/staging/sources.yml`.

| Table | Filled by | Content |
|---|---|---|
| `raw_scrobbles` | `load_to_duckdb.py` | Last.fm plays, append-only |
| `raw_spotify` | `load_spotify.py` | Spotify plays longer than 30 seconds |
| `track_metadata` | `enrich.py` | Deezer match per track, including misses |
| `album_covers` | By hand | Covers that replace a wrong or missing Deezer cover. `db_tables.py` creates it empty |

## Models

| Model | One row per | What it does | Used by |
|---|---|---|---|
| `stg_scrobbles` | Play | Combines both sources, converts Last.fm times to Berlin time and unifies artist spelling | Every other model, the forecast, the dashboard |
| `top_artists` | Artist | Plays, days listened, first and last play | Parquet export |
| `top_tracks` | Track and artist | The same, per track | Parquet export |
| `listening_duration` | Day with plays | Plays per day with weekday and week. Despite the name, it counts plays and not time | Parquet export |
| `plays_enriched` | Play | Adds album, cover, genre and estimated listening time | Dashboard, `album_stats` |
| `album_stats` | Album and artist | Plays and hours per album | Nothing yet |

## Design choices

- **One staging model.** All cleaning happens in `stg_scrobbles`, so every number downstream follows the same rules.
- **Spotify stops where Last.fm starts.** Spotify plays count only before the first Last.fm scrobble, so no play is counted twice.
- **Tables, not views.** The marts are tables, and `stg_scrobbles` overrides the staging default of a view. The dashboard reads it on almost every query, so it is better computed once per run. <!-- inferred -->
- **The dashboard mostly skips the marts.** Its date filter needs single plays, and `top_artists` and `top_tracks` are already summed over all time. They serve the Parquet export. <!-- inferred -->
- **Metadata cannot multiply plays.** `plays_enriched` keeps the best match per track before joining, so each play stays one row.

## Run it

`profiles.yml` is not in version control. The [setup section](../README.md#setup) shows what goes in it.

```bash
cd music_transform
dbt run                          # all models
dbt run --select plays_enriched+ # one model and what depends on it
```

There are no dbt tests yet. CI runs `dbt parse`, which checks the project without data.
