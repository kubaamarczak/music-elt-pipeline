import json
import os
import sys

import duckdb

from db_tables import create_metadata_tables

con = duckdb.connect(os.path.join(os.path.dirname(__file__), "music_pipeline.duckdb"))

con.execute("""
    CREATE TABLE IF NOT EXISTS raw_spotify (
        artist_name     VARCHAR,
        track_name      VARCHAR,
        ms_played       BIGINT,
        seconds_played  BIGINT,
        played_at       TIMESTAMP,
        played_date     DATE
    )
""")

con.execute("""
    CREATE TABLE IF NOT EXISTS raw_scrobbles (
        track_name    VARCHAR,
        artist_name   VARCHAR,
        artist_mbid   VARCHAR,
        album_name    VARCHAR,
        album_mbid    VARCHAR,
        played_at_ts  BIGINT,
        url           VARCHAR
    )
""")
create_metadata_tables(con)

last_ts = con.execute("SELECT MAX(played_at_ts) FROM raw_scrobbles").fetchone()[0]
if last_ts is None:
    print("No scrobbles yet – load everything")
else:
    print(f"Last known timestamp: {last_ts} – get new scrobbles only")

with open(os.path.join(os.path.dirname(__file__), "raw_scrobbles.json"), "r") as f:
    tracks = json.load(f)

if not tracks:
    print("No new tracks")
    con.close()
    sys.exit()

# The first load and the daily loads share this query. Rows without a timestamp
# ("now playing") drop out because NULL > x is never true.
con.execute("""
    INSERT INTO raw_scrobbles
    SELECT
        json->>'name'                        AS track_name,
        json->'artist'->>'#text'             AS artist_name,
        json->'artist'->>'mbid'              AS artist_mbid,
        json->'album'->>'#text'              AS album_name,
        json->'album'->>'mbid'               AS album_mbid,
        CAST(json->'date'->>'uts' AS BIGINT) AS played_at_ts,
        json->>'url'                         AS url
    FROM (SELECT UNNEST(?::JSON[]) AS json)
    WHERE CAST(json->'date'->>'uts' AS BIGINT) > ?
""", [json.dumps(tracks), last_ts or 0])

count = con.execute("SELECT COUNT(*) FROM raw_scrobbles").fetchone()[0]
print(f"Finished – table has {count} rows now")

con.close()
