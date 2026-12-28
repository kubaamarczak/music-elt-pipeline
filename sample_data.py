"""Generates a SYNTHETIC listening history, to try the project without an API key.

Every artist, album, track and play is made up by this script. It stands in for
extract.py (Last.fm), the Spotify export and enrich.py (Deezer), and writes their
output in the same format, so all later steps run unchanged:

    raw_scrobbles.json                                     Last.fm scrobbles
    spotify_history/StreamingHistory_music_sample.json     older Spotify plays
    music_pipeline.duckdb                                  track metadata only

The dates end yesterday, because forecast.py rejects data that is out of date.

    python sample_data.py             # create, or replace an earlier sample
    python sample_data.py --remove    # delete the sample before loading real data
"""

import argparse
import base64
import glob
import json
import math
import os
import random
import sys
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import duckdb

from db_tables import create_metadata_tables

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "music_pipeline.duckdb")
SCROBBLES_PATH = os.path.join(BASE_DIR, "raw_scrobbles.json")
SPOTIFY_DIR = os.path.join(BASE_DIR, "spotify_history")
SPOTIFY_PATH = os.path.join(SPOTIFY_DIR, "StreamingHistory_music_sample.json")

SEED = 42
TZ = ZoneInfo("Europe/Berlin")  # same time zone as stg_scrobbles
DAYS = 540
LASTFM_DAYS = 360  # older plays come from Spotify
OVERLAP_DAYS = 14  # both sources cover these days, stg_scrobbles keeps Last.fm only

# average plays per weekday (Monday first) and relative weight of each hour
WEEKDAY_PLAYS = [11, 12, 12, 14, 19, 22, 16]
HOUR_WEIGHTS = [2, 1, 0, 0, 0, 0, 1, 4, 6, 5, 4, 4, 5, 4, 4, 5, 7, 9, 10, 10, 9, 8, 6, 4]

# artist: (genre, cover colour, albums)
ARTISTS = {
    "Paper Lanterns": ("Indie", "#E76F51", ["Low Tide Letters", "Postcards Home"]),
    "Velvet Tram": ("Electronic", "#457B9D", ["Night Depot", "Overhead Lines"]),
    "Mira Quill": ("Pop", "#E9C46A", ["Small Fires", "Glass Season"]),
    "Harbour Static": ("Rock", "#6D597A", ["Signal Loss"]),
    "Oda Winterfeld": ("Classical", "#8D99AE", ["Rooms for Piano"]),
    "Concrete Orchard": ("Hip-Hop", "#2A9D8F", ["Ground Floor", "Fruit in the City"]),
    "The Tin Meridians": ("Rock", "#BC4749", ["Compass Songs"]),
    "Sola Brandt": ("Pop", "#F4A261", ["Daylight Saving"]),
    "Nine Quiet Rivers": ("Folk", "#588157", ["Upstream"]),
    "Kilo Marlowe": ("Hip-Hop", "#3D405B", ["Receipts"]),
    "Lumen Garage": ("Electronic", "#9B5DE5", ["Flicker", "Mains Hum"]),
    "Juno Halvard": ("Indie", "#F28482", ["Borrowed Coats"]),
    "Ferrous Moon": ("Metal", "#495057", ["Anvil Weather"]),
    "Cassia Brook": ("Folk", "#A7C957", ["Kitchen Recordings"]),
    "Plaza Modular": ("Electronic", "#00A6A6", ["Escalator Music"]),
    "Tilde & Dash": ("Jazz", "#C38E70", ["Punctuation"]),
}
FIRST_WORDS = ["Amber", "Second", "Hollow", "Quiet", "Northern", "Paper", "Silver", "Late", "Broken", "Open"]
LAST_WORDS = ["Station", "Morning", "Signal", "Garden", "Window", "Harbour", "Letters", "Avenue", "Season", "Echo"]
TRACKS_PER_ALBUM = 7


def cover(color: str, album: str) -> str:
    """Small inline SVG, so that the covers need no network access."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
        f'<rect width="64" height="64" fill="{color}"/>'
        '<circle cx="44" cy="22" r="26" fill="#fff" fill-opacity=".22"/>'
        '<text x="8" y="54" font-family="sans-serif" font-size="24" font-weight="700" '
        f'fill="#fff">{album[0]}</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def build_catalog(rng: random.Random) -> list[dict]:
    titles = [f"{first} {last}" for first in FIRST_WORDS for last in LAST_WORDS]
    catalog = []
    for artist, (genre, color, albums) in ARTISTS.items():
        names = iter(rng.sample(titles, TRACKS_PER_ALBUM * len(albums)))
        for album in albums:
            released = f"{rng.randint(2008, 2024)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            for position in range(TRACKS_PER_ALBUM):
                catalog.append({
                    "artist": artist, "album": album, "track": next(names), "genre": genre,
                    "cover": cover(color, album), "released": released,
                    "duration_s": rng.randint(150, 330),
                    "weight": 1 / (position + 1),  # each album has a few favourites
                })
    return catalog


def build_plays(rng: random.Random, catalog: list[dict], last_day) -> list[tuple[datetime, dict]]:
    """Returns (local time, track) pairs, oldest first."""
    artists = list(ARTISTS)
    phase = {a: rng.uniform(0, 2 * math.pi) for a in artists}
    plays = []
    for offset in range(DAYS):
        day = last_day - timedelta(days=DAYS - 1 - offset)
        if rng.random() < 0.05 and day != last_day:
            continue  # a day without music
        # taste drifts over time: each artist slowly goes in and out of favour
        drift = {a: math.exp(1.3 * math.sin(2 * math.pi * offset / 400 + phase[a])) for a in artists}
        weights = [t["weight"] * drift[t["artist"]] / (1 + artists.index(t["artist"]) / 4) for t in catalog]
        n_plays = max(1, round(WEEKDAY_PLAYS[day.weekday()] * rng.gammavariate(4, 0.25)))
        seconds = {
            hour * 3600 + rng.randrange(3600)
            for hour in rng.choices(range(24), HOUR_WEIGHTS, k=n_plays)
        }
        tracks = rng.choices(catalog, weights, k=len(seconds))
        for second, track in zip(sorted(seconds), tracks):
            plays.append((datetime.combine(day, time.min) + timedelta(seconds=second), track))
    return plays


def is_sample_db() -> bool:
    if not os.path.exists(DB_PATH):
        return False
    with duckdb.connect(DB_PATH, read_only=True) as con:
        return con.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'sample_data_info'"
        ).fetchone()[0] > 0


def remove_sample() -> None:
    for path in (DB_PATH, SCROBBLES_PATH, SPOTIFY_PATH):
        if os.path.exists(path):
            os.remove(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic sample data for the pipeline")
    parser.add_argument("--remove", action="store_true", help="delete the sample data and its database")
    args = parser.parse_args()

    # never touch real data: only a database with the marker table is ours
    if is_sample_db():
        remove_sample()
    elif args.remove:
        sys.exit("music_pipeline.duckdb is not a sample database, nothing removed.")
    if args.remove:
        print("Sample data removed")
        return

    existing = [p for p in (DB_PATH, SCROBBLES_PATH) if os.path.exists(p)]
    existing += glob.glob(os.path.join(SPOTIFY_DIR, "StreamingHistory_music_*.json"))
    if existing:
        names = ", ".join(os.path.relpath(p, BASE_DIR) for p in existing)
        sys.exit(f"Found existing data ({names}). Move it away first, sample data must not mix with it.")

    rng = random.Random(SEED)
    last_day = datetime.now(TZ).date() - timedelta(days=1)
    lastfm_start = last_day - timedelta(days=LASTFM_DAYS - 1)
    catalog = build_catalog(rng)
    plays = build_plays(rng, catalog, last_day)

    scrobbles = [
        {
            "name": t["track"],
            "artist": {"#text": t["artist"], "mbid": ""},
            "album": {"#text": t["album"], "mbid": ""},
            "date": {"uts": str(int(at.replace(tzinfo=TZ).timestamp()))},
            "url": "https://example.com/synthetic-sample-data",
        }
        for at, t in plays if at.date() >= lastfm_start
    ]
    scrobbles.reverse()  # Last.fm returns the newest scrobble first

    spotify = [
        {
            "endTime": f"{at:%Y-%m-%d %H:%M}",
            "artistName": t["artist"],
            "trackName": t["track"],
            # some plays are skipped early, load_spotify.py filters them out
            "msPlayed": rng.randint(2_000, 29_000) if rng.random() < 0.1 else t["duration_s"] * 1000,
        }
        for at, t in plays if at.date() < lastfm_start + timedelta(days=OVERLAP_DAYS)
    ]

    # the marked database comes first, so that a half-finished run can be repeated
    with duckdb.connect(DB_PATH) as con:
        con.execute("CREATE TABLE sample_data_info AS SELECT 'Synthetic data from sample_data.py' AS note")
        create_metadata_tables(con)
        con.executemany(
            "INSERT INTO track_metadata (artist_name, track_name, status, duration_s, album, "
            "cover_url, genre, release_date, match_score) VALUES (?, ?, 'found', ?, ?, ?, ?, ?, 100)",
            [
                [t["artist"], t["track"], t["duration_s"], t["album"], t["cover"], t["genre"], t["released"]]
                for t in catalog
            ],
        )

    with open(SCROBBLES_PATH, "w") as f:
        json.dump(scrobbles, f, indent=2)
    os.makedirs(SPOTIFY_DIR, exist_ok=True)
    with open(SPOTIFY_PATH, "w") as f:
        json.dump(spotify, f, indent=2)

    print(f"Synthetic sample data until {last_day}: {len(scrobbles)} Last.fm and {len(spotify)} Spotify plays")


if __name__ == "__main__":
    main()
