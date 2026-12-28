import os

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ICON_PATH = os.path.join(os.path.dirname(__file__), "assets", "icon.png")

# must be the first Streamlit command (get_connection() below renders a spinner)
st.set_page_config(page_title="Music listening dashboard", page_icon=ICON_PATH, layout="wide")

st.markdown(
    """
    <style>
    .block-container,
    [data-testid="stMainBlockContainer"] {
        padding-top: 2rem;
        padding-bottom: 2rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <style>
    .st-key-kpi_box { gap: 0.45rem; }
    .st-key-kpi_box [data-testid="stHeading"] { margin: 0; padding: 0; }
    .st-key-kpi_box h3 { padding: 0; margin: 0; font-size: 0.80rem; line-height: 2.0; }
    </style>
    """,
    unsafe_allow_html=True,
)

LOCAL_DB_PATH = os.path.join(os.path.dirname(__file__), "music_pipeline.duckdb")

# --- Palette (dark, matches .streamlit/config.toml) ---
ACCENT = "#6EE7B7"  # one accent: highlights, forecast
SERIES = "#A1A1AA"  # neutral grey for single-series bars
MUTED = "#3A3A40"  # de-emphasised bars
OUTSIDE = "#FCA5A5"  # actual value outside the 80% interval
CATEGORICAL = [
    "#A1A1AA",
    "#6EE7B7",
    "#7DD3FC",
    "#FCD34D",
    "#C4B5FD",
    "#FCA5A5",
    "#94A3B8",
]
HEAT_SCALE = ["#15151A", "#1F3B36", "#2F6B5E", "#4FB39A", "#6EE7B7", "#D1FAE5"]
DAY_ORDER = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]

PERIODS = {"Day": "day", "Week": "week", "Month": "month", "Year": "year"}
LAST_N = {"day": 60, "week": 52, "month": 24, "year": 10}  # bars in the trend chart


@st.cache_resource(show_spinner="Loading database…", ttl="10m")
def get_connection():
    if os.path.exists(LOCAL_DB_PATH):
        return duckdb.connect(LOCAL_DB_PATH, read_only=True)

    from huggingface_hub import hf_hub_download

    db_path = hf_hub_download(
        repo_id=st.secrets["HF_REPO_ID"],
        repo_type="dataset",
        filename="music_pipeline.duckdb",
        token=st.secrets["HF_TOKEN"],
        force_download=True,
    )
    return duckdb.connect(db_path, read_only=True)


con = get_connection()


def q(sql, params=None) -> pd.DataFrame:
    # one cursor per call: a shared connection is not safe across sessions/threads
    return con.cursor().execute(sql, params or []).fetchdf()


def qone(sql, params=None):
    return con.cursor().execute(sql, params or []).fetchone()


# --- Sidebar ---
st.title(":material/graphic_eq: Music listening dashboard", anchor=False)

st.sidebar.header("Filter", anchor=False)

if st.sidebar.button("Reload data"):
    get_connection.clear()
    st.cache_data.clear()
    st.session_state.pop("time_range", None)   # neuer voller Zeitraum
    st.rerun()

min_date, max_date = qone("SELECT MIN(played_date), MAX(played_date) FROM stg_scrobbles")

DATE_KEY = "time_range"
FULL_RANGE = (min_date, max_date)


def reset_range():
    st.session_state[DATE_KEY] = FULL_RANGE


if DATE_KEY not in st.session_state:
    st.session_state[DATE_KEY] = FULL_RANGE

date_range = st.sidebar.date_input(
    "Time range", min_value=min_date, max_value=max_date, key=DATE_KEY
)
st.sidebar.button(
    "Reset filter",
    on_click=reset_range,
    disabled=tuple(date_range) == FULL_RANGE,
)

st.sidebar.caption("The time range applies to the Overview tab.")

if len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date, end_date = min_date, max_date

# sample_data.py leaves this marker table in the database
is_sample = qone("SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'sample_data_info'")[0] > 0
if is_sample:
    st.info("Synthetic sample data: the artists, tracks and plays shown here are made up.")

total_plays = qone("SELECT COUNT(*) FROM stg_scrobbles")[0]
st.caption(
    f"{'Synthetic sample data' if is_sample else 'My own listening history'} · {total_plays:,} total plays · "
    f"data from {min_date:%b %Y} to {max_date:%d %b %Y}"
)

@st.cache_data(ttl="10m", show_spinner=False)
def load_last_12_months(anchor) -> pd.DataFrame:
    return q("""
        WITH months AS (
            SELECT CAST(m AS DATE) AS month
            FROM generate_series(
                CAST(date_trunc('month', CAST(? AS DATE)) - INTERVAL 11 MONTH AS DATE),
                CAST(date_trunc('month', CAST(? AS DATE)) AS DATE),
                INTERVAL 1 MONTH) AS t(m)
        ),
        agg AS (
            SELECT CAST(date_trunc('month', played_date) AS DATE)        AS month,
                   COUNT(*)                                              AS plays,
                   COUNT(DISTINCT artist_key)                            AS artists,
                   COUNT(DISTINCT (artist_key, LOWER(TRIM(track_name)))) AS tracks,
                   COUNT(DISTINCT played_date)                           AS active_days
            FROM stg_scrobbles
            WHERE played_date >= CAST(date_trunc('month', CAST(? AS DATE)) - INTERVAL 11 MONTH AS DATE)
            GROUP BY 1
        )
        SELECT m.month,
               COALESCE(a.plays, 0)       AS plays,
               COALESCE(a.artists, 0)     AS artists,
               COALESCE(a.tracks, 0)      AS tracks,
               COALESCE(a.active_days, 0) AS active_days
        FROM months m LEFT JOIN agg a USING (month)
        ORDER BY m.month
    """, [anchor, anchor, anchor])

# =====================================================================
# Overview tab (previous dashboard, split into functions)
# =====================================================================
def kpi_block(start_date, end_date):
    kpis = qone(
        """
        SELECT
            COUNT(*)                                                                AS total_plays,
            COUNT(DISTINCT artist_key)                                              AS unique_artists,
            COUNT(DISTINCT (artist_key, LOWER(TRIM(track_name))))                   AS unique_tracks,
            COUNT(DISTINCT played_date)                                             AS active_days,
            ROUND(COUNT(*) / (CAST(? AS DATE) - CAST(? AS DATE) + 1), 1)            AS avg_per_day,
            ROUND(COUNT(*) / ((CAST(? AS DATE) - CAST(? AS DATE) + 1) / 30.44), 1)  AS avg_per_month
        FROM stg_scrobbles
        WHERE played_date BETWEEN ? AND ?
        """,
        [end_date, start_date, end_date, start_date, start_date, end_date],
    )
    total_plays, unique_artists, unique_tracks, active_days, avg_per_day, avg_per_month = kpis

    with st.container(border=True, key="kpi_box"):
        st.subheader(
            "",
            help="Charts show the last 12 months and are unaffected by filters.",
            text_alignment="right",
            anchor=False,
        )
        monthly = load_last_12_months(max_date)
        total_all = qone("SELECT COUNT(*) FROM stg_scrobbles")[0]
        before_window = total_all - int(monthly["plays"].sum())
        cum_all = before_window + monthly["plays"].cumsum()

        col1, col2, col3, col4, col5, col6 = st.columns(6)
        col1.metric("Total plays", f"{total_plays:,}", chart_data=cum_all, chart_type="area")
        col2.metric("Total artists", f"{unique_artists:,}", chart_data=monthly["artists"], chart_type='line')
        col3.metric("Total tracks", f"{unique_tracks:,}", chart_data=monthly["tracks"], chart_type='area')
        col4.metric("Active days", f"{active_days:,}", chart_data=monthly["active_days"], chart_type='bar')
        col5.metric("⌀ Tracks / Day", f"{avg_per_day:,}", chart_data=(monthly["plays"] / monthly["month"].dt.days_in_month).round(), chart_type='line')
        col6.metric("⌀ Tracks / Month", f"{avg_per_month:,}", chart_data=monthly["plays"], chart_type='bar')


def top_block(start_date, end_date):
    top_artists = q(
        """
        SELECT artist_name, COUNT(*) AS play_count
        FROM stg_scrobbles
        WHERE played_date BETWEEN ? AND ?
        GROUP BY artist_name
        ORDER BY play_count DESC
        LIMIT 20
        """,
        [start_date, end_date],
    )

    fig = px.bar(
        top_artists,
        x="play_count",
        y="artist_name",
        orientation="h",
        labels={"play_count": "plays", "artist_name": ""},
        color_discrete_sequence=[SERIES],
    )
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, dragmode=False)
    fig.update_yaxes(title_text=None, fixedrange=True)
    fig.update_yaxes(fixedrange=True)
    fig.update_traces(hovertemplate="<b>%{y}</b><br>%{x:,} Plays<extra></extra>", marker_cornerradius=2.5)

    with st.container(border=True):
        col1, col2 = st.columns(2)
        with col1:
            st.header("Top artists", anchor=False)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        with col2:
            header_placeholder = st.empty()

            view_type = st.radio(
                "View",
                ["Top tracks", "Top albums"],
                horizontal=True,
                label_visibility="collapsed",
                key="top_view",
            )

            if view_type == "Top tracks":
                header_placeholder.header(view_type, anchor=False)
                data = q("""
                    SELECT ANY_VALUE(cover_url) AS Cover, track_name as Track, artist_name as Artist, COUNT(*) AS Plays
                    FROM plays_enriched GROUP BY artist_name, track_name
                    ORDER BY plays DESC LIMIT 20""")
            else:
                header_placeholder.header(view_type, anchor=False)
                data = q(
                """
                    SELECT COALESCE(ANY_VALUE(o.cover_url), ANY_VALUE(p.cover_url)) AS "Cover",
                        p.deezer_album AS "Album",
                        p.artist_name  AS "Artist",
                        COUNT(*)       AS "Plays"
                    FROM plays_enriched p
                    LEFT JOIN album_covers o
                        ON LOWER(TRIM(p.artist_name))  = LOWER(TRIM(o.artist_name))
                        AND LOWER(TRIM(p.deezer_album)) = LOWER(TRIM(o.album_name))
                    WHERE p.played_date BETWEEN ? AND ?
                    AND p.deezer_album IS NOT NULL
                    GROUP BY p.deezer_album, p.artist_name
                    ORDER BY "Plays" DESC
                    LIMIT 20
                    """,
                    [start_date, end_date],
                )

            st.dataframe(
                data,
                width="stretch",
                hide_index=True,
                row_height=32,
                column_config={
                    "Cover": st.column_config.ImageColumn("", width="small"),
                    "Album": st.column_config.TextColumn("Album", width="medium"),
                    "Track": st.column_config.TextColumn("Track", width="medium"),
                    "Artist": st.column_config.TextColumn("Artist", width="medium"),
                    "Plays": st.column_config.ProgressColumn(
                        "Plays",
                        format="%d",
                        min_value=0,
                        max_value=int(data["Plays"].max()) if len(data) else 1,
                    ),
                },
            )


def activity_block(start_date, end_date):
    with st.container(border=True):
        st.header("Listening activity", anchor=False)

        activity = q(
            """
            WITH calendar AS (
                SELECT CAST(d AS DATE) AS played_date
                FROM generate_series(CAST(? AS DATE) - INTERVAL 7 DAY,
                                    CAST(? AS DATE),
                                    INTERVAL 1 DAY) AS t(d)
            ),
            daily AS (
                SELECT played_date, COUNT(*) AS play_count
                FROM stg_scrobbles
                GROUP BY played_date
            ),
            filled AS (
                SELECT c.played_date,
                    COALESCE(d.play_count, 0) AS play_count
                FROM calendar c
                LEFT JOIN daily d USING (played_date)
            )
            SELECT played_date,
               play_count,
               DAYNAME(played_date) AS "Day",
               LAG(play_count, 7) OVER (ORDER BY played_date) AS played_last_week
            FROM filled
            QUALIFY played_date >= CAST(? AS DATE)
            ORDER BY played_date
            """,
            [start_date, end_date, start_date],
        )

        # latest day in the selected range vs. the same weekday one week earlier
        last = activity.iloc[-1]
        last_day = pd.Timestamp(last["played_date"])

        with st.container(border=True):
            col1, col2 = st.columns(2)
            col1.metric(f"Plays on {last_day:%d/%m/%Y}", f"{int(last['play_count']):,}")
            col2.metric(
                f"Plays on {last_day - pd.Timedelta(days=7):%d/%m/%Y}",
                f"{int(last['played_last_week']):,}",
            )

        chart_type = st.radio(
            "Diagram type",
            ["Bar chart", "Line chart"],
            horizontal=True,
            label_visibility="collapsed",
            key="activity_chart",
        )

        if chart_type == "Bar chart":
            fig = px.bar(
                activity,
                x="played_date",
                y="play_count",
                labels={"played_date": "", "play_count": "played tracks"},
                color="Day",
                category_orders={"Day": DAY_ORDER},
                color_discrete_sequence=CATEGORICAL,
            )
            fig.update_traces(marker_cornerradius=0.5)
            fig.update_layout(
                legend={
                    "orientation": "h",        # alle Wochentage in einer Zeile
                    "x": 0.01, "y": 0.99,      # innerhalb des Plots, oben links
                    "xanchor": "left", "yanchor": "top",
                    "bgcolor": "rgba(0,0,0,0)",  # transparent, die Balken scheinen durch
                    "font": {"size": 10},
                    "title": {"text": ""},     # entfernt die Überschrift "Day"
                    "itemsizing": "constant",
                }
            )
        else:
            fig = px.line(
                activity,
                x="played_date",
                y="play_count",
                labels={"played_date": "", "play_count": "played tracks"},
                markers=False,
                color_discrete_sequence=[SERIES],
            )
        fig.update_xaxes(title_text=None, fixedrange=True)
        fig.update_yaxes(fixedrange=True, gridcolor="#1F1F23")
        fig.update_layout(dragmode=False, margin={"t": 13})
        fig.update_traces(hovertemplate="%{x|%a %d %b} · %{y:,.0f} Plays<extra></extra>")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def forecast_block():
    with st.container(border=True):
        st.header("Prediction: next 7 days", anchor=False)

        try:
            fc = q("""
                SELECT * FROM forecast_daily
                WHERE run_date = (SELECT MAX(run_date) FROM forecast_daily)
                ORDER BY target_date
            """)
        except duckdb.CatalogException:  # table does not exist yet
            fc = pd.DataFrame()

        if fc.empty:
            st.info("No prediction available.")
            return

        train_end = pd.Timestamp(fc["train_end"].iloc[0]).normalize()
        start = train_end - pd.Timedelta(weeks=8) + pd.Timedelta(days=1)

        hist = q(
            """
            SELECT CAST(played_date AS DATE) AS d, COUNT(*) AS plays
            FROM stg_scrobbles
            WHERE CAST(played_date AS DATE) BETWEEN ? AND ?
            GROUP BY d
            """,
            [start.date(), train_end.date()],
        )

        # days w/o plays are 0 plays
        days = pd.date_range(start, train_end, freq="D")
        hist["d"] = pd.to_datetime(hist["d"])
        hist = hist.set_index("d").reindex(days, fill_value=0)

        fc["target_date"] = pd.to_datetime(fc["target_date"])

        with st.container(border=True):
            first = fc.iloc[0]
            col1, col2 = st.columns(2)
            col1.metric(
                f"Expected plays for {first['target_date'].strftime('%d/%m/%Y')}",
                f"{first['mu']:.0f} Plays",
            )
            col2.metric(
                f"80-%-interval for {first['target_date'].strftime('%d/%m/%Y')}",
                f"{first['lo']:.0f} - {first['hi']:.0f} Plays",
            )

        fig = go.Figure()
        fig.add_trace(
            go.Bar(x=hist.index, y=hist["plays"], name="is", marker_color=SERIES)
        )
        fig.update_traces(hovertemplate="%{x|%a %d %b} · %{y:,.0f} Plays<extra></extra>", marker_cornerradius=1.75)
        fig.add_trace(
            go.Scatter(
                x=fc["target_date"],
                y=fc["mu"],
                mode="markers",
                name="expected",
                marker={"color": ACCENT, "size": 9},
                error_y={
                    "type": "data",
                    "symmetric": False,
                    "array": (fc["hi"] - fc["mu"]).tolist(),
                    "arrayminus": (fc["mu"] - fc["lo"]).tolist(),
                    "color": ACCENT,
                },
                customdata=fc[["lo", "hi"]].to_numpy(),
                hovertemplate=(
                    "%{x|%a %d %b}<br>"
                    "expected: %{y:.0f} Plays<br>"
                    "80 % interval: %{customdata[0]:.0f} – %{customdata[1]:.0f}"
                    "<extra></extra>"
                ),
            )
        )
        fig.update_layout(
            xaxis_title="",
            yaxis_title="plays",
            legend={"orientation": "h", "y": 1.1},
        )
        fig.update_layout(dragmode=False)
        fig.update_xaxes(title_text=None, fixedrange=True)
        fig.update_yaxes(fixedrange=True, gridcolor="#1F1F23")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        zero_rate = fc["zero_rate"].iloc[0]
        model = fc["model"].iloc[0] if "model" in fc.columns else "weekday"
        st.caption(
            f"Model: negative binomial ({model}), trained on {int(fc['n_train'].iloc[0])} days "
            f"(until {train_end.date()}). Whiskers show the 80-%-interval per day. "
            f"The interval is valid for days with play counts over 0. "
            f"At approx. {zero_rate:.0%} of the days no music is listened to."
        )


MIN_RUNS_FOR_METRICS = 10  # fewer prediction runs -> metrics would be too noisy


@st.cache_data(ttl="10m", show_spinner=False)
def load_backtest() -> pd.DataFrame:
    """Every past prediction whose target day is over, with the actual value."""
    try:
        df = q("""
            WITH daily AS (
                SELECT CAST(played_date AS DATE) AS day, COUNT(*) AS plays
                FROM stg_scrobbles GROUP BY 1
            ),
            last_day AS (SELECT MAX(day) AS d FROM daily)
            SELECT f.run_date, f.target_date,
                   date_diff('day', CAST(f.train_end AS DATE),
                                    CAST(f.target_date AS DATE)) AS horizon,
                   f.mu, f.lo, f.hi,
                   COALESCE(a.plays, 0) AS actual,  -- days without plays count as 0
                   COALESCE(n.plays, 0) AS naive    -- same weekday one week earlier
            FROM forecast_daily f
            LEFT JOIN daily a ON a.day = CAST(f.target_date AS DATE)
            LEFT JOIN daily n ON n.day = CAST(f.target_date AS DATE) - 7
            WHERE CAST(f.target_date AS DATE) <= (SELECT d FROM last_day)
        """)
    except duckdb.CatalogException:  # table does not exist yet
        return pd.DataFrame()
    df["run_date"] = pd.to_datetime(df["run_date"])
    df["target_date"] = pd.to_datetime(df["target_date"])
    return df


def backtest_block():
    with st.container(border=True):
        st.header("Backtest: past predictions vs. actual plays", anchor=False)

        bt = load_backtest()
        if bt.empty:
            st.info("No evaluated predictions yet.")
            return

        n_runs = bt["run_date"].nunique()

        # one prediction per day: the most recent one (smallest horizon)
        best = (
            bt.sort_values(["target_date", "horizon"])
            .drop_duplicates("target_date")
            .tail(56)
        )
        inside = best["actual"].between(best["lo"], best["hi"])

        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=best["target_date"],
                y=best["actual"],
                name="actual",
                marker_color=[SERIES if ok else OUTSIDE for ok in inside],
            )
        )
        fig.update_traces(hovertemplate="%{x|%a %d %b} · %{y:,.0f} Plays<extra></extra>", marker_cornerradius=2)
        fig.add_trace(
            go.Scatter(
                x=best["target_date"],
                y=best["mu"],
                mode="markers",
                name="predicted",
                marker={"color": ACCENT, "size": 8},
                error_y={
                    "type": "data",
                    "symmetric": False,
                    "array": (best["hi"] - best["mu"]).tolist(),
                    "arrayminus": (best["mu"] - best["lo"]).tolist(),
                    "color": ACCENT,
                },
                customdata=best[["lo", "hi"]].to_numpy(),
                hovertemplate=(
                    "%{x|%a %d %b}<br>"
                    "expected: %{y:.0f} Plays<br>"
                    "80 % interval: %{customdata[0]:.0f} – %{customdata[1]:.0f}"
                    "<extra></extra>"
                ),
            )
        )
        fig.update_layout(
            xaxis_title="",
            yaxis_title="plays",
            legend={"orientation": "h", "y": 1.1},
        )
        fig.update_layout(dragmode=False)
        fig.update_xaxes(title_text=None, fixedrange=True)
        fig.update_yaxes(fixedrange=True, gridcolor="#1F1F23")
        st.plotly_chart(fig, width="stretch", key="backtest_chart", config={"displayModeBar": False})
        st.caption(
            "Each day uses the most recent prediction made before it. "
            "Red bars: the actual value was outside the 80-%-interval."
        )

        if n_runs < MIN_RUNS_FOR_METRICS:
            st.info(
                f"Only {n_runs} prediction runs so far. Accuracy metrics appear from "
                f"{MIN_RUNS_FOR_METRICS} runs on, because they are too noisy before."
            )
            return

        horizon = st.selectbox(
            "Horizon (days ahead)", list(range(1, 8)), key="bt_horizon"
        )
        sub = bt[bt["horizon"] == horizon]
        if sub.empty:
            st.info("No evaluated predictions for this horizon yet.")
            return

        mae = (sub["actual"] - sub["mu"]).abs().mean()
        mae_naive = (sub["actual"] - sub["naive"]).abs().mean()
        coverage = sub["actual"].between(sub["lo"], sub["hi"]).mean()

        with st.container(border=True):
            col1, col2, col3 = st.columns(3)
            col1.metric(
                "MAE (model)",
                f"{mae:.1f}",
                f"{mae - mae_naive:+.1f} vs. same weekday last week",
                delta_color="inverse",
            )
            col2.metric("Coverage of 80-%-interval", f"{coverage:.0%}")
            col3.metric("Days evaluated", f"{len(sub):,}")


def heatmap_block(start_date, end_date):
    with st.container(border=True):
        st.header("When do you listen to music?", anchor=False)

        heatmap_data = q(
            """
            SELECT
                DAYNAME(played_at)          AS day_of_week,
                DATEPART('hour', played_at) AS hour_of_day,
                COUNT(*)                    AS play_count
            FROM stg_scrobbles
            WHERE played_date BETWEEN ? AND ?
            GROUP BY day_of_week, hour_of_day
            ORDER BY hour_of_day
            """,
            [start_date, end_date],
        )

        # Pivot: rows = weekdays, columns = hours
        heatmap_pivot = heatmap_data.pivot_table(
            index="day_of_week", columns="hour_of_day", values="play_count", fill_value=0
        ).reindex(index=DAY_ORDER, columns=range(24), fill_value=0)

        fig = px.imshow(
            heatmap_pivot,
            labels={"x": "", "y": "", "color": "Plays"},
            color_continuous_scale=HEAT_SCALE,
            aspect="equal",
        )
        fig.update_xaxes(
            title_text=None,
            tickvals=list(range(24)), ticktext=[f"{h:02d}:00" for h in range(24)]
        )
        fig.update_traces(hovertemplate="%{x}<br> %{z:,.0f} Plays<extra></extra>", xgap=2, ygap=2)
        fig.update_layout(dragmode=False)
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True, title_text=None, showgrid=False)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def trend_block(start_date, end_date):
    with st.container(border=True):
        st.header("Artist popularity over time", anchor=False)

        top_n = st.slider(
            "Amount of artists", min_value=3, max_value=15, value=5, key="trend_n"
        )

        top_artists_list = q(
            """
            SELECT artist_name
            FROM stg_scrobbles
            WHERE played_date BETWEEN ? AND ?
            GROUP BY artist_name
            ORDER BY COUNT(*) DESC
            LIMIT ?
            """,
            [start_date, end_date, top_n],
        )["artist_name"].tolist()

        if not top_artists_list:
            st.info("No plays in the selected time range.")
            return

        placeholders = ",".join(["?"] * len(top_artists_list))
        artist_trend = q(
            f"""
            SELECT
                DATE_TRUNC('month', played_at) AS month,
                artist_name,
                COUNT(*)                       AS play_count
            FROM stg_scrobbles
            WHERE played_date BETWEEN ? AND ?
            AND artist_name IN ({placeholders})
            GROUP BY month, artist_name
            ORDER BY month
            """,
            [start_date, end_date, *top_artists_list],
        )

        fig = px.line(
            artist_trend,
            x="month",
            y="play_count",
            color="artist_name",
            labels={"month": "", "play_count": "plays", "artist_name": "Artist"},
            markers=False,
            color_discrete_sequence=CATEGORICAL,
        )
        fig.update_traces(hovertemplate="<b>%{fullData.name}</b><br> %{x|%b %Y}<br> %{y:,.0f} Plays<extra></extra>")
        fig.update_layout(dragmode=False)
        fig.update_xaxes(fixedrange=True, title_text=None)
        fig.update_yaxes(fixedrange=True, gridcolor="#1F1F23")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def race_block(start_date, end_date):
    with st.container(border=True):
        st.header("Top artists over time", anchor=False)

        top_n_race = st.slider(
            "Amount of artists", min_value=3, max_value=10, value=5, key="race_n"
        )

        # Monthly cumulated plays per artist (every artist x every month)
        race_data = q(
            """
            WITH monthly AS (
                SELECT
                    DATE_TRUNC('month', played_at) AS month,
                    artist_name,
                    COUNT(*)                       AS play_count
                FROM stg_scrobbles
                WHERE played_date BETWEEN ? AND ?
                GROUP BY month, artist_name
            ),
            all_months AS (SELECT DISTINCT month FROM monthly),
            all_artists AS (SELECT DISTINCT artist_name FROM monthly),
            cross_joined AS (
                SELECT m.month, a.artist_name
                FROM all_months m CROSS JOIN all_artists a
            ),
            filled AS (
                SELECT
                    c.month,
                    c.artist_name,
                    COALESCE(m.play_count, 0) AS play_count
                FROM cross_joined c
                LEFT JOIN monthly m
                    ON c.month = m.month AND c.artist_name = m.artist_name
            ),
            cumulative AS (
                SELECT
                    month,
                    artist_name,
                    SUM(play_count) OVER (
                        PARTITION BY artist_name
                        ORDER BY month
                    ) AS cumulative_plays
                FROM filled
            )
            SELECT * FROM cumulative
            ORDER BY month, cumulative_plays DESC
            """,
            [start_date, end_date],
        )

        if race_data.empty:
            st.info("No plays in the selected time range.")
            return

        top_artists_race = (
            race_data.groupby("artist_name")["cumulative_plays"]
            .max()
            .nlargest(top_n_race)
            .index.tolist()
        )
        race_data = race_data[race_data["artist_name"].isin(top_artists_race)]

        months = sorted(race_data["month"].unique())
        frames = []
        for month in months:
            frame_data = race_data[race_data["month"] == month].sort_values(
                "cumulative_plays", ascending=True
            )
            frames.append(
                {
                    "data": [
                        {
                            "type": "bar",
                            "orientation": "h",
                            "x": frame_data["cumulative_plays"].tolist(),
                            "y": frame_data["artist_name"].tolist(),
                            "marker": {"color": SERIES},
                        }
                    ],
                    "name": str(month)[:7],
                    "layout": {
                        "title": {"text": f"Cumulative plays – {str(month)[:7]}"}
                    },
                }
            )

        max_plays = race_data["cumulative_plays"].max()

        fig = go.Figure(
            data=frames[0]["data"],
            layout=go.Layout(
                title=f"Cumulative plays – {str(months[0])[:7]}",
                xaxis={"title": "cumulative plays", "range": [0, max_plays * 1.15]},
                yaxis={"title": "artist"},
                height=400,
                updatemenus=[
                    {
                        "type": "buttons",
                        "showactive": False,
                        "direction": "right",
                        "x": 1.0,
                        "y": 1.12,
                        "xanchor": "right",
                        "yanchor": "top",
                        "pad": {"r": 4, "t": 0},
                        "buttons": [
                            {
                                "label": "▶",
                                "method": "animate",
                                "args": [
                                    None,
                                    {
                                        "frame": {"duration": 800, "redraw": True},
                                        "fromcurrent": True,
                                        "transition": {"duration": 600},
                                    },
                                ],
                            },
                            {
                                "label": "⏸",
                                "method": "animate",
                                "args": [
                                    [None],
                                    {"frame": {"duration": 0}, "mode": "immediate"},
                                ],
                            },
                        ],
                    }
                ],
                sliders=[
                    {
                        "steps": [
                            {
                                "method": "animate",
                                "args": [
                                    [f["name"]],
                                    {"frame": {"duration": 800}, "mode": "immediate"},
                                ],
                                "label": f["name"],
                            }
                            for f in frames
                        ],
                        "currentvalue": {"prefix": "Month: "},
                    }
                ],
            ),
            frames=[
                go.Frame(data=f["data"], name=f["name"], layout=f["layout"])
                for f in frames
            ],
        )
        fig.update_layout(dragmode=False)
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True)
        fig.update_traces(hovertemplate="<b>%{y}</b><br>%{x:,} Plays<extra></extra>", marker_cornerradius=2.5)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def render_overview(start_date, end_date):
    kpi_block(start_date, end_date)
    top_block(start_date, end_date)
    activity_block(start_date, end_date)
    forecast_block()
    backtest_block()
    heatmap_block(start_date, end_date)
    trend_block(start_date, end_date)
    race_block(start_date, end_date)


# =====================================================================
# Day / Week / Month / Year tabs
# =====================================================================
@st.cache_data(ttl="10m", show_spinner=False)
def load_period_stats(grain: str) -> pd.DataFrame:
    """One row per period (gaps filled with 0), from first to last day with data."""
    assert grain in PERIODS.values()  # grain is interpolated into the SQL
    df = q(f"""
        WITH scr AS (
            SELECT CAST(played_date AS DATE) AS day, artist_key, track_name
            FROM stg_scrobbles
        ),
        agg AS (
            SELECT CAST(date_trunc('{grain}', day) AS DATE)            AS period,
                   COUNT(*)                                            AS plays,
                   COUNT(DISTINCT artist_key)                          AS artists,
                   COUNT(DISTINCT (artist_key, LOWER(TRIM(track_name)))) AS tracks,
                   COUNT(DISTINCT day)                                 AS active_days
            FROM scr
            GROUP BY 1
        ),
        cal AS (
            SELECT DISTINCT CAST(date_trunc('{grain}', d) AS DATE) AS period
            FROM generate_series((SELECT MIN(day) FROM scr),
                                 (SELECT MAX(day) FROM scr),
                                 INTERVAL 1 DAY) AS t(d)
        )
        SELECT cal.period,
               COALESCE(agg.plays, 0)       AS plays,
               COALESCE(agg.artists, 0)     AS artists,
               COALESCE(agg.tracks, 0)      AS tracks,
               COALESCE(agg.active_days, 0) AS active_days
        FROM cal LEFT JOIN agg USING (period)
        ORDER BY cal.period
    """)
    df["period"] = pd.to_datetime(df["period"])
    return df


@st.cache_data(ttl="10m", show_spinner=False)
def load_top_artists(start, end) -> pd.DataFrame:
    return q(
        """
        SELECT artist_name AS "artist", COUNT(*) AS "plays"
        FROM stg_scrobbles
        WHERE CAST(played_date AS DATE) BETWEEN ? AND ?
        GROUP BY artist_name
        ORDER BY "plays" DESC
        LIMIT 10
        """,
        [start, end],
    )


@st.cache_data(ttl="10m", show_spinner=False)
def load_top_tracks(start, end) -> pd.DataFrame:
    return q(
        """
        SELECT ANY_VALUE(cover_url) AS Cover, track_name AS "Track", artist_name AS "Artist", COUNT(*) AS "Plays"
        FROM plays_enriched
        WHERE CAST(played_date AS DATE) BETWEEN ? AND ?
        GROUP BY track_name, artist_name
        ORDER BY "Plays" DESC
        LIMIT 10
        """,
        [start, end],
    )


def period_end(start: pd.Timestamp, grain: str) -> pd.Timestamp:
    return {
        "day": start,
        "week": start + pd.Timedelta(days=6),
        "month": start + pd.offsets.MonthEnd(0),
        "year": start + pd.offsets.YearEnd(0),
    }[grain]


def fmt_period(p, grain: str) -> str:
    p = pd.Timestamp(p)
    if grain == "week":
        label = f"Week {p.isocalendar()[1]} · {p:%d %b} – {period_end(p, grain):%d %b %Y}"
    elif grain == "month":
        label = f"{p:%B %Y}"
    elif grain == "year":
        label = f"{p:%Y}"
    else:
        label = f"{p:%d %b %Y}"
    if period_end(p, grain) > pd.Timestamp(max_date):
        label += " (ongoing)"
    return label


def render_period(grain: str):
    stats = load_period_stats(grain)
    if stats.empty:
        st.info("No data available.")
        return

    first_period, last_period = stats["period"].iloc[0], stats["period"].iloc[-1]

    # --- pick a period ---
    if grain == "day":
        picked = st.date_input(
            "Day",
            value=last_period.date(),
            min_value=first_period.date(),
            max_value=last_period.date(),
            key=f"pick_{grain}",
        )
        sel = pd.Timestamp(picked)
    else:
        sel = st.selectbox(
            grain.capitalize(),
            stats["period"].tolist()[::-1],  # newest first
            key=f"pick_{grain}",
            format_func=lambda p: fmt_period(p, grain),
        )

    s = stats.set_index("period")
    cur = s.loc[sel]
    pos = s.index.get_loc(sel)
    prev = s.iloc[pos - 1] if pos > 0 else None
    end = period_end(sel, grain)
    ongoing = end > pd.Timestamp(max_date)

    # --- KPIs with change vs. previous period ---
    metrics = [("Plays", "plays"), ("Artists", "artists"), ("Tracks", "tracks")]
    if grain != "day":
        metrics.append(("Active days", "active_days"))

    with st.container(border=True):
        for col, (label, key) in zip(st.columns(len(metrics)), metrics):
            delta = None if prev is None else int(cur[key] - prev[key])
            col.metric(label, f"{int(cur[key]):,}", delta)
        note = f"Change compared with the previous {grain}."
        if ongoing:
            note += " This period is still ongoing, so the change is not like-for-like."
        st.caption(note)

    # --- trend, selected period highlighted ---
    with st.container(border=True):
        st.subheader(f"Plays per {grain}", anchor=False)
        view = stats.tail(LAST_N[grain])
        colors = [ACCENT if p == sel else MUTED for p in view["period"]]
        fig = go.Figure(go.Bar(x=view["period"], y=view["plays"], marker_color=colors))
        fig.update_layout(xaxis_title=None, yaxis_title="plays", showlegend=False, dragmode=False)
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True, gridcolor="#1F1F23")
        fig.update_traces(hovertemplate="%{x|%a %d %b} · %{y:,.0f} Plays<extra></extra>", marker_cornerradius=2.5)
        st.plotly_chart(fig, width="stretch", key=f"trend_{grain}", config={"displayModeBar": False})

    # --- top lists for the selected period ---
    with st.container(border=True):
        if cur["plays"] == 0:
            st.info("No plays in this period.")
            return

        artists = load_top_artists(sel.date(), end.date())
        tracks = load_top_tracks(sel.date(), end.date())

        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Top artists", anchor=False)
            fig = px.bar(
                artists,
                x="plays",
                y="artist",
                orientation="h",
                color_discrete_sequence=[SERIES],
            )
            fig.update_layout(yaxis={"categoryorder": "total ascending"}, dragmode=False)
            fig.update_xaxes(fixedrange=True)
            fig.update_yaxes(title_text=None, fixedrange=True)
            fig.update_traces(hovertemplate="<b>%{y}</b><br>%{x:,} Plays<extra></extra>", marker_cornerradius=2.5)
            st.plotly_chart(fig, width="stretch", key=f"artists_{grain}", config={"displayModeBar": False})
        with col2:
            st.subheader("Top tracks", anchor=False)
            tracks.index = tracks.index + 1
            st.dataframe(
                tracks,
                width="stretch",
                column_config={
                    "Cover": st.column_config.ImageColumn("", width="small"),
                    "Track": st.column_config.TextColumn("Track", width="medium"),
                    "Artist": st.column_config.TextColumn("Artist", width="medium"),
                    "Plays": st.column_config.ProgressColumn(
                        "Plays",
                        format="%d",
                        min_value=0,
                        max_value=int(tracks["Plays"].max()),
                    ),
                },
                row_height=32,
                hide_index=True
            )


# =====================================================================
# Layout
# =====================================================================
tab_overview, *period_tabs = st.tabs(["Overview", *PERIODS])

with tab_overview:
    render_overview(start_date, end_date)

for tab, grain in zip(period_tabs, PERIODS.values()):
    with tab:
        render_period(grain)