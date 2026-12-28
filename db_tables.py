"""Tables that dbt reads as sources but that no API load fills by itself.

They must exist before the first `dbt run`, even when they are still empty.
"""

import duckdb


def create_metadata_tables(con: duckdb.DuckDBPyConnection) -> None:
    # Deezer lookups, filled by enrich.py
    con.execute("""
        CREATE TABLE IF NOT EXISTS track_metadata (
            artist_name VARCHAR, track_name VARCHAR, status VARCHAR,
            deezer_id BIGINT, duration_s INTEGER, album VARCHAR, cover_url VARCHAR,
            genre VARCHAR, release_date VARCHAR, rank BIGINT, match_score DOUBLE,
            fetched_at TIMESTAMP DEFAULT now()
        )
    """)
    # Optional manual cover overrides, used by album_stats and the dashboard
    con.execute("""
        CREATE TABLE IF NOT EXISTS album_covers (
            artist_name VARCHAR, album_name VARCHAR, cover_url VARCHAR
        )
    """)
