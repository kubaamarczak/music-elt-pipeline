import glob
import json
import os
import sys

import duckdb

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
con = duckdb.connect(os.path.join(BASE_DIR, "music_pipeline.duckdb"))

# load all files (the number of files depends on the size of the export)
spotify_files = sorted(glob.glob(os.path.join(BASE_DIR, "spotify_history", "StreamingHistory_music_*.json")))
if not spotify_files:
    sys.exit("No StreamingHistory_music_*.json files found in spotify_history/")

all_tracks = []
for path in spotify_files:
    with open(path, "r") as f:
        tracks = json.load(f)
        all_tracks.extend(tracks)
        print(f"{os.path.basename(path)}: {len(tracks)} tracks loaded")

print(f"\nTotal: {len(all_tracks)} tracks")

# create table
con.execute("DROP TABLE IF EXISTS raw_spotify")
con.execute("""
    CREATE TABLE raw_spotify AS
    SELECT
        json->>'artistName'                             AS artist_name,
        json->>'trackName'                              AS track_name,
        CAST(json->>'msPlayed' AS BIGINT)               AS ms_played,
        CAST(json->>'msPlayed' AS BIGINT) / 1000        AS seconds_played,
        STRPTIME(json->>'endTime', '%Y-%m-%d %H:%M')    AS played_at,
        DATE_TRUNC('day', STRPTIME(json->>'endTime', '%Y-%m-%d %H:%M')) AS played_date
    FROM (SELECT UNNEST(?::JSON[]) AS json)
    WHERE json->>'artistName' != 'Unknown Artist'
      AND CAST(json->>'msPlayed' AS BIGINT) > 30000
""", [json.dumps(all_tracks)])

count = con.execute("SELECT COUNT(*) FROM raw_spotify").fetchone()[0]
print(f"Finished – {count} rows in raw_spotify")

con.close()