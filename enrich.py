from __future__ import annotations

import os
import re
import time

import duckdb
import requests
from rapidfuzz import fuzz

DB_PATH = os.getenv("DUCKDB_PATH", "music_pipeline.duckdb")
BATCH = int(os.getenv("ENRICH_BATCH", "300"))
THRESHOLD = 85
API = "https://api.deezer.com"
PAUSE = 0.15            # 6 requests per second

session = requests.Session()
_album_cache: dict[int, tuple[str | None, str | None]] = {}


def dz_get(path: str, **params) -> dict | None:
    """Deezer reports errors as JSON with HTTP 200: {"error": {"code": 4, ...}} (4 = quota)."""
    for attempt in range(5):
        time.sleep(PAUSE)
        r = session.get(f"{API}{path}", params=params, timeout=20)
        if r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        data = r.json()
        err = data.get("error") if isinstance(data, dict) else None
        if err:
            if err.get("code") == 4:             # quota limit exceeded
                time.sleep(5 * (attempt + 1))
                continue
            return None                          # ex. "no data"
        return data
    raise RuntimeError("Deezer still unreachable after 5 attempts")


def clean(title: str) -> str:
    return re.sub(r"\s*[-(\[]\s*(remaster|live|feat|ft\.|radio edit).*$", "", title, flags=re.IGNORECASE).strip()


def album_info(album_id: int) -> tuple[str | None, str | None]:
    if album_id not in _album_cache:
        a = dz_get(f"/album/{album_id}") or {}
        genres = (a.get("genres") or {}).get("data") or []
        _album_cache[album_id] = (genres[0]["name"] if genres else None, a.get("release_date"))
    return _album_cache[album_id]


def lookup(artist: str, track: str) -> dict | None:
    t = clean(track)
    first = re.split(r",| & | feat\.? | x ", artist, flags=re.IGNORECASE)[0].strip()
    queries = [f"{artist} {t}"]
    if first != artist:
        queries.append(f"{first} {t}")
    queries.append(t)

    def sim(a: str, b: str) -> float:
        return fuzz.token_set_ratio(a.casefold(), b.casefold())

    best = None
    for q in queries:
        for hit in (dz_get("/search", q=q, limit=5) or {}).get("data", []):
            a_score = max(sim(artist, hit["artist"]["name"]), sim(first, hit["artist"]["name"]))
            t_score = sim(t, hit["title"])
            score = (a_score + t_score) / 2
            if min(a_score, t_score) >= 80 and (best is None or score > best[0]):
                best = (score, hit)
        if best and best[0] >= THRESHOLD:
            break

    if not best or best[0] < THRESHOLD:
        return None
    score, hit = best
    genre, release_date = album_info(hit["album"]["id"])
    return {
        "deezer_id": hit["id"], "duration_s": hit["duration"], "album": hit["album"]["title"],
        "cover_url": hit["album"].get("cover_xl") or hit["album"].get("cover_big"),
        "genre": genre, "release_date": release_date, "rank": hit.get("rank"),
        "match_score": round(score, 1),
    }


COLS = ["deezer_id", "duration_s", "album", "cover_url", "genre", "release_date", "rank", "match_score"]


def main() -> None:
    with duckdb.connect(DB_PATH) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS track_metadata (
              artist_name VARCHAR, track_name VARCHAR, status VARCHAR,
              deezer_id BIGINT, duration_s INTEGER, album VARCHAR, cover_url VARCHAR,
              genre VARCHAR, release_date VARCHAR, rank BIGINT, match_score DOUBLE,
              fetched_at TIMESTAMP DEFAULT now())""")
        todo = con.execute("""
            SELECT artist_name, track_name, COUNT(*) AS plays
            FROM stg_scrobbles s
            WHERE NOT EXISTS (SELECT 1 FROM track_metadata m
                              WHERE m.artist_name = s.artist_name AND m.track_name = s.track_name)
            GROUP BY 1, 2 ORDER BY plays DESC LIMIT ?""", [BATCH]).fetchall()
        print(f"{len(todo)} tracks to fetch")
        for i, (artist, track, _) in enumerate(todo, 1):
            hit = lookup(artist, track)
            vals = [hit[c] for c in COLS] if hit else [None] * len(COLS)
            con.execute(
                f"INSERT INTO track_metadata (artist_name, track_name, status, {', '.join(COLS)}) "
                f"VALUES (?, ?, ?, {', '.join('?' * len(COLS))})",
                [artist, track, "found" if hit else "not_found", *vals],
            )
            if i % 50 == 0:
                print(f"{i}/{len(todo)}")


if __name__ == "__main__":
    main()