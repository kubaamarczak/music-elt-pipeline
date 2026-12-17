from __future__ import annotations

import json
import os
import time

import duckdb
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

load_dotenv()

API_KEY = os.getenv("LASTFM_API_KEY")
USERNAME = os.getenv("LASTFM_USERNAME")
BASE_URL = "https://ws.audioscrobbler.com/2.0/"
DB_PATH = os.getenv(
    "DUCKDB_PATH", os.path.join(os.path.dirname(__file__), "music_pipeline.duckdb")
)

SESSION = requests.Session()
SESSION.mount(
    "https://",
    HTTPAdapter(max_retries=Retry(
        total=5, backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )),
)


def fetch_page(page: int, limit: int = 200, from_ts: int | None = None):
    params = {
        "method": "user.getrecenttracks",
        "user": USERNAME,
        "api_key": API_KEY,
        "format": "json",
        "limit": limit,
        "page": page,
    }
    if from_ts:
        params["from"] = from_ts

    response = SESSION.get(BASE_URL, params=params, timeout=30)
    if not response.ok:
        raise RuntimeError(f"Last.fm {response.status_code}: {response.text[:300]}")
    data = response.json()
    if "error" in data:
        raise RuntimeError(f"Last.fm error {data['error']}: {data.get('message')}")
    time.sleep(0.25)
    return data


def page_tracks(response: dict) -> list:
    tracks = response["recenttracks"]["track"]
    if isinstance(tracks, dict):          # a single track comes as dict
        tracks = [tracks]
    return [t for t in tracks if t.get("date")]   # drop "now playing"


def last_timestamp(db_path: str) -> int | None:
    try:
        con = duckdb.connect(db_path, read_only=True)
        ts = con.execute("SELECT MAX(played_at_ts) FROM raw_scrobbles").fetchone()[0]
        con.close()
        return int(ts) + 1 if ts else None
    except duckdb.Error as e:
        print(f"No incremental start ({type(e).__name__}: {e}), loading full history")
        return None
    return int(ts) + 1 if ts else None


def fetch_all_scrobbles(limit_per_page: int = 200, from_ts: int | None = None):
    first = fetch_page(page=1, limit=limit_per_page, from_ts=from_ts)
    attrs = first["recenttracks"]["@attr"]
    total_pages = int(attrs["totalPages"])
    print(f"{attrs['total']} tracks on {total_pages} pages (from_ts={from_ts})")

    all_tracks = page_tracks(first)
    for page in range(2, total_pages + 1):
        print(f"Load page {page}/{total_pages}...")
        all_tracks.extend(page_tracks(fetch_page(page, limit_per_page, from_ts)))
    return all_tracks


if __name__ == "__main__":
    tracks = fetch_all_scrobbles(from_ts=last_timestamp(DB_PATH))
    print(f"\n{len(tracks)} tracks loaded")
    if tracks:
        print("Example track:", tracks[0])

    with open("raw_scrobbles.json", "w") as f:
        json.dump(tracks, f, indent=2)