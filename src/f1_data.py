"""FastF1 helpers: official timing, telemetry, car positions, weather (2018+)."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import fastf1
import numpy as np
import pandas as pd
import streamlit as st

CACHE_DIR = Path(os.environ.get("FASTF1_CACHE", Path(__file__).resolve().parent.parent / "cache"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)
fastf1.Cache.enable_cache(str(CACHE_DIR))
fastf1.set_log_level(logging.WARNING)

FIRST_FASTF1_YEAR = 2018


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def event_schedule(year: int) -> pd.DataFrame:
    sched = fastf1.get_event_schedule(year, include_testing=False)
    return pd.DataFrame(sched)


def event_sessions(event_row: pd.Series) -> list[str]:
    names = []
    for i in range(1, 6):
        name = event_row.get(f"Session{i}")
        if isinstance(name, str) and name and name.lower() != "none":
            names.append(name)
    return names


def past_events(year: int) -> pd.DataFrame:
    """Events whose first session has already started."""
    sched = event_schedule(year)
    now = pd.Timestamp.now(tz="UTC")
    start = pd.to_datetime(sched["Session1DateUtc"]).dt.tz_localize("UTC", ambiguous="NaT")
    return sched[start <= now]


@st.cache_resource(max_entries=4, show_spinner=False)
def load_session(year: int, gp, session_type: str, telemetry: bool = True):
    """Loads an F1 session (cached in memory + on disk)."""
    session = fastf1.get_session(year, gp, session_type)
    session.load(laps=True, telemetry=telemetry, weather=True, messages=True)
    # FastF1 doesn't raise when a session has no data (future race, timing not published yet, or the
    # source was down): it just leaves .laps unloaded. Raise so the empty session isn't cached.
    try:
        laps = session.laps
    except Exception:
        laps = None
    if laps is None or len(laps) == 0:
        raise RuntimeError("no timing data has been published for this session")
    return session


def get_race_telemetry(session, driver_code: str) -> pd.DataFrame:
    """Gets the fastest lap telemetry for a specific driver."""
    lap = session.laps.pick_drivers(driver_code).pick_fastest()
    tel = lap.get_telemetry()
    return tel if "Distance" in tel else tel.add_distance()


def driver_color(session, code: str) -> str:
    try:
        from fastf1 import plotting

        return plotting.get_driver_color(code, session=session)
    except Exception:
        try:
            team = session.get_driver(code)["TeamColor"]
            return f"#{team}" if team and not str(team).startswith("#") else team
        except Exception:
            return "#888888"


def team_color_ff1(session, team: str) -> str:
    try:
        from fastf1 import plotting

        return plotting.get_team_color(team, session=session)
    except Exception:
        return "#888888"


def driver_order(session) -> list[str]:
    res = session.results
    if res is not None and not res.empty:
        return [a for a in res.sort_values("Position")["Abbreviation"].tolist() if isinstance(a, str)]
    return sorted(session.laps["Driver"].dropna().unique().tolist())


def rotate(xy: np.ndarray, angle_deg: float) -> np.ndarray:
    a = np.deg2rad(angle_deg)
    rot = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    return np.matmul(xy, rot)


def circuit_info(session):
    try:
        return session.get_circuit_info()
    except Exception:
        return None


def td_seconds(s: pd.Series) -> pd.Series:
    return pd.to_timedelta(s).dt.total_seconds()


def fmt_laptime(seconds) -> str:
    if seconds is None or pd.isna(seconds):
        return "—"
    if isinstance(seconds, pd.Timedelta):
        seconds = seconds.total_seconds()
    m, s = divmod(float(seconds), 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def results_table(session) -> pd.DataFrame:
    res = session.results.copy()
    if res.empty:
        return res
    out = pd.DataFrame(
        {
            "Pos": res["Position"].astype("Int64"),
            "No.": res["DriverNumber"],
            "Driver": res["FullName"],
            "Code": res["Abbreviation"],
            "Team": res["TeamName"],
            "TeamColor": res["TeamColor"],
        }
    )
    if session.name in ("Qualifying", "Sprint Qualifying", "Sprint Shootout"):
        for q in ("Q1", "Q2", "Q3"):
            if q in res:
                out[q] = res[q].map(fmt_laptime)
    else:
        out["Grid"] = res.get("GridPosition", pd.Series(dtype=float)).astype("Int64")
        out["Status"] = res.get("Status")
        out["Points"] = res.get("Points")
        if "Time" in res:
            t = res["Time"]
            leader = t.iloc[0] if len(t) and pd.notna(t.iloc[0]) else None
            out["Time/Gap"] = [
                fmt_laptime(v) if i == 0 else (f"+{v.total_seconds():.3f}" if pd.notna(v) else "")
                for i, v in enumerate(t)
            ] if leader is not None else ""
    # best lap for practice/any session
    laps = session.laps
    best = None
    if laps is not None and not laps.empty:
        best = out["Code"].map(laps.groupby("Driver")["LapTime"].min())
        out["Best lap"] = best.map(fmt_laptime)
    if out["Pos"].isna().all() and best is not None:  # practice: classify by best lap
        out = out.assign(_b=best).sort_values("_b", na_position="last").drop(columns="_b")
        out["Pos"] = pd.array(range(1, len(out) + 1), dtype="Int64")
        return out.reset_index(drop=True)
    return out.sort_values("Pos", na_position="last").reset_index(drop=True)


def stint_table(laps: pd.DataFrame) -> pd.DataFrame:
    st_ = (
        laps.groupby(["Driver", "Stint", "Compound"], dropna=False)
        .agg(StartLap=("LapNumber", "min"), EndLap=("LapNumber", "max"), FreshTyre=("FreshTyre", "first"),
             TyreLife=("TyreLife", "max"))
        .reset_index()
    )
    st_["Laps"] = st_["EndLap"] - st_["StartLap"] + 1
    st_["Compound"] = st_["Compound"].fillna("UNKNOWN")
    return st_


def minisector_dominance(tels: dict[str, pd.DataFrame], n_sectors: int = 25):
    """Return reference track XY, minisector id per point and fastest driver per sector."""
    ref_code = next(iter(tels))
    ref = tels[ref_code]
    total = ref["Distance"].max()
    edges = np.linspace(0, total, n_sectors + 1)
    avg = {}
    for code, tel in tels.items():
        ms = np.clip(np.digitize(tel["Distance"], edges) - 1, 0, n_sectors - 1)
        avg[code] = pd.Series(tel["Speed"].values).groupby(ms).mean()
    speed_df = pd.DataFrame(avg)
    fastest = speed_df.idxmax(axis=1)
    ref_ms = np.clip(np.digitize(ref["Distance"], edges) - 1, 0, n_sectors - 1)
    return ref, ref_ms, fastest


def build_replay_frames(session, lap_from: int, lap_to: int, max_frames: int = 450):
    """Interpolate every car's X/Y on a common time grid for an animated replay."""
    laps = session.laps
    win = laps[(laps["LapNumber"] >= lap_from) & (laps["LapNumber"] <= lap_to)]
    t0 = win["LapStartTime"].min()
    t1 = win["Time"].max()
    if pd.isna(t0) or pd.isna(t1):
        return None
    t0s, t1s = t0.total_seconds(), t1.total_seconds()
    step = max(1.0, (t1s - t0s) / max_frames)
    grid = np.arange(t0s, t1s, step)

    cars = {}
    for num, pos in session.pos_data.items():
        if pos is None or pos.empty:
            continue
        try:
            abbr = session.get_driver(num)["Abbreviation"]
        except Exception:
            continue
        st_ = pos["SessionTime"].dt.total_seconds().values
        x = np.interp(grid, st_, pos["X"].values, left=np.nan, right=np.nan)
        y = np.interp(grid, st_, pos["Y"].values, left=np.nan, right=np.nan)
        drv_laps = laps.pick_drivers(abbr)
        if drv_laps.empty:
            continue
        finish = drv_laps["Time"].max().total_seconds()
        x[grid > finish + 5] = np.nan
        y[grid > finish + 5] = np.nan
        lap_end = drv_laps["Time"].dt.total_seconds().values
        lap_end = np.sort(lap_end[~np.isnan(lap_end)])
        completed = np.searchsorted(lap_end, grid, side="right")
        last_cross = np.where(completed > 0, lap_end[np.maximum(completed - 1, 0)], np.inf)
        cars[abbr] = {"x": x, "y": y, "completed": completed, "last_cross": last_cross}
    return grid, cars
