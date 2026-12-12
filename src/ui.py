"""Reusable UI pieces (sidebar session picker, loaders, small widgets)."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from src import f1_data


def _persisted_select(label: str, options: list, key: str, default_index: int = 0, fmt=None, container=None):
    """selectbox whose choice survives page switches (widget keys are reset per page)."""
    container = container or st.sidebar
    stored = st.session_state.get(f"_keep_{key}")
    index = options.index(stored) if stored in options else min(default_index, max(len(options) - 1, 0))
    value = container.selectbox(label, options, index=index, format_func=fmt or str, key=f"w_{key}")
    st.session_state[f"_keep_{key}"] = value
    return value


def year_select(label="Season", min_year=f1_data.FIRST_FASTF1_YEAR, key="year", container=None):
    this_year = dt.date.today().year
    years = list(range(this_year, min_year - 1, -1))
    return _persisted_select(label, years, key, container=container)


def session_picker(session_filter: tuple[str, ...] | None = None, key_prefix: str = "sess"):
    """Season → Grand Prix → session picker at the top of the page.
    Returns (year, round, event_name, session_name)."""
    box = st.container(border=True)
    c1, c2, c3 = box.columns([1, 3, 2])
    year = year_select(container=c1)
    try:
        events = f1_data.past_events(year)
    except Exception as exc:
        if f1_data.is_rate_limited(exc):
            box.warning(f1_data.RATE_LIMIT_MSG)
            st.stop()
        box.error(f"Could not load the {year} schedule: {exc}")
        st.stop()
    if events.empty:
        box.info(f"No {year} sessions have run yet – pick an earlier season.")
        st.stop()
    events = events.sort_values("RoundNumber")
    labels = {int(r.RoundNumber): f"R{int(r.RoundNumber)} · {r.EventName}" for r in events.itertuples()}
    rounds = list(labels)
    rnd = _persisted_select("Grand Prix", rounds, f"{key_prefix}_round_{year}", default_index=len(rounds) - 1,
                            fmt=labels.get, container=c2)
    ev = events[events["RoundNumber"] == rnd].iloc[0]
    sessions = f1_data.event_sessions(ev)
    if session_filter:
        sessions = [s for s in sessions if s in session_filter] or sessions
    default = sessions.index("Race") if "Race" in sessions else len(sessions) - 1
    sess = _persisted_select("Session", sessions, f"{key_prefix}_session", default_index=default, container=c3)
    box.caption(f"📍 {ev['Location']}, {ev['Country']} · {pd.to_datetime(ev['EventDate']).date()}")
    return year, int(rnd), ev["EventName"], sess


def load_or_stop(year: int, rnd: int, sess: str, telemetry: bool = True):
    with st.spinner(f"Loading {year} R{rnd} {sess} timing data (first load can take ~30–60 s)…"):
        try:
            return f1_data.load_session(year, rnd, sess, telemetry)
        except Exception as exc:
            if f1_data.is_rate_limited(exc):
                st.warning(f1_data.RATE_LIMIT_MSG)
                st.stop()
            st.info(f"🕒 No data for {year} round {rnd} · {sess} yet ({exc}). Timing data usually appears "
                    "30–60 minutes after a session ends – try again later or pick an earlier race in the sidebar.")
            st.stop()


def countdown(target: pd.Timestamp) -> str:
    delta = target - pd.Timestamp.now(tz="UTC")
    if delta.total_seconds() <= 0:
        return "LIVE / started"
    d = delta.days
    h, rem = divmod(delta.seconds, 3600)
    m = rem // 60
    return f"{d}d {h:02d}h {m:02d}m"


def local_time(ts, tz: str | None = None) -> str:
    if ts is None or pd.isna(ts):
        return "TBC"
    ts = pd.Timestamp(ts)
    if tz:
        try:
            ts = ts.tz_convert(tz)
        except Exception:
            pass
    return ts.strftime("%a %d %b · %H:%M %Z")


def tz_picker() -> str:
    common = ["UTC", "Europe/London", "Europe/Paris", "America/New_York", "America/Los_Angeles",
              "America/Sao_Paulo", "Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Asia/Tokyo",
              "Australia/Sydney"]
    return _persisted_select("🕒 Display times in", common, "tz")
