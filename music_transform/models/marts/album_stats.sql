{{ config(materialized='table') }}

WITH base AS (
    SELECT
        LOWER(TRIM(artist_name))  AS artist_key,
        LOWER(TRIM(deezer_album)) AS album_key,
        artist_name, deezer_album, cover_url, listened_s
    FROM {{ ref('plays_enriched') }}
    WHERE deezer_album IS NOT NULL
),

agg AS (
    SELECT
        artist_key, album_key,
        MODE(artist_name)  AS artist_name,
        MODE(deezer_album) AS album_name,
        MODE(cover_url)    AS cover_url,
        COUNT(*)           AS plays,
        SUM(listened_s) / 3600.0 AS hours
    FROM base
    GROUP BY artist_key, album_key
)

SELECT
    a.artist_name,
    a.album_name,
    COALESCE(o.cover_url, a.cover_url) AS cover_url,   -- manueller Override hat Vorrang
    a.plays,
    a.hours
FROM agg a
LEFT JOIN {{ source('main', 'album_covers') }} o
    ON a.artist_key = LOWER(TRIM(o.artist_name))
   AND a.album_key  = LOWER(TRIM(o.album_name))