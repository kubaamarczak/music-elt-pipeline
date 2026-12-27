{{ config(materialized='table') }}

WITH plays AS (
    SELECT * FROM {{ ref('stg_scrobbles') }}
),

meta AS (
    SELECT *
    FROM {{ source('main', 'track_metadata') }}
    WHERE status IN ('found', 'manual')
    -- falls dieselbe Kombination nur in Groß-/Kleinschreibung abweicht: besten Treffer behalten
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY LOWER(TRIM(artist_name)), LOWER(TRIM(track_name))
        ORDER BY match_score DESC, fetched_at DESC
    ) = 1
),

avg_dur AS (
    SELECT AVG(duration_s) AS avg_s FROM meta WHERE duration_s > 0
)

SELECT
    p.*,
    m.album         AS deezer_album,
    m.cover_url,
    m.genre,
    m.release_date  AS deezer_release_date,
    m.duration_s    AS track_duration_s,
    COALESCE(
        p.ms_played / 1000.0,                 -- gemessen (nur Spotify-Export)
        NULLIF(m.duration_s, 0),              -- Last.fm: volle Tracklänge (Obergrenze)
        (SELECT avg_s FROM avg_dur)           -- kein Treffer: Durchschnitt
    ) AS listened_s,
    CASE
        WHEN p.ms_played IS NOT NULL         THEN 'measured'
        WHEN NULLIF(m.duration_s, 0) IS NOT NULL THEN 'track_length'
        ELSE 'average'
    END AS listened_basis
FROM plays p
LEFT JOIN meta m
    ON LOWER(TRIM(p.artist_name)) = LOWER(TRIM(m.artist_name))
   AND LOWER(TRIM(p.track_name))  = LOWER(TRIM(m.track_name))