"""Exportiert die Tabellen aus music_pipeline.duckdb als Parquet für Power BI."""

import os

import duckdb

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "music_pipeline.duckdb")
OUT_DIR = os.path.join(BASE_DIR, "exports")

TABLES = [
    "stg_scrobbles",
    "top_artists",
    "top_tracks",
    "listening_duration",
    "forecast_daily",
]

os.makedirs(OUT_DIR, exist_ok=True)

with duckdb.connect(DB_PATH, read_only=True) as con:
    for table in TABLES:
        path = os.path.join(OUT_DIR, f"{table}.parquet")
        con.execute(f"COPY {table} TO '{path}' (FORMAT parquet)")
        rows = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table}: {rows} rows -> {path}")