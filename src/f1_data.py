"""FastF1 helpers: official timing, telemetry, car positions, weather (2018+)."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import fastf1
import fastf1._api as _ff1_api
import numpy as np
import pandas as pd
import streamlit as st

from fastf1.exceptions import RateLimitExceededError

from src import openf1_session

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


def _f1tv_login() -> bool:
    """F1's timing archive needs an F1 TV subscription since Oct 2026. If F1_USERNAME / F1_PASSWORD are in
    the secrets, FastF1 signs in with them; otherwise timing comes from OpenF1 (src/openf1_session.py)."""
    for name in ("F1_USERNAME", "F1_PASSWORD"):
        try:
            if name in st.secrets and not os.environ.get(name):
                os.environ[name] = str(st.secrets[name])
        except Exception:
            pass
    return bool(os.environ.get("F1_USERNAME") and os.environ.get("F1_PASSWORD"))


def _skip_without_login(fn):
    """F1's archive answers SessionInfo / DriverList with 401 unless signed in, and FastF1 then retries on its
    mirror (404). Those 4 failed calls aren't cached, so every session load repeated them – and they count towards
    FastF1's 500 calls/h limit, which every visitor of the app shares. Without a login, skip them: FastF1 treats
    the error as 'no data' (same as the 401) and OpenF1 supplies the session info and driver list instead."""
    def wrapped(path, *args, **kwargs):
        if kwargs.get("livedata") is None and not _f1tv_login():
            raise RuntimeError("F1 timing archive needs an F1 TV login – using OpenF1 instead")
        return fn(path, *args, **kwargs)
    return wrapped


for _name in ("session_info", "driver_info"):
    setattr(_ff1_api, _name, _skip_without_login(getattr(_ff1_api, _name)))


def is_rate_limited(exc: BaseException) -> bool:
    return isinstance(exc, RateLimitExceededError) or "calls/h" in str(exc)


RATE_LIMIT_MSG = ("⏳ **Too many data requests this hour.** FastF1 allows 500 calls an hour (200 to the results "
                  "API), shared by everyone using this app. Sessions already loaded still work. Try another one "
                  "in a few minutes.")


def _has_laps(session) -> bool:
    try:
        return session.laps is not None and len(session.laps) > 0
    except Exception:
        return False


@st.cache_resource(max_entries=4, show_spinner=False)
def load_session(year: int, gp, session_type: str, telemetry: bool = True):
    """Loads an F1 session (cached in memory + on disk)."""
    session = fastf1.get_session(year, gp, session_type)
    if _f1tv_login():
        session.load(laps=True, telemetry=telemetry, weather=True, messages=True)
        if _has_laps(session):
            return session
    else:
        # schedule + results (Jolpica) still load without a login; skip F1's locked timing archive
        session.load(laps=False, telemetry=False, weather=False, messages=False)
    openf1_session.fill(session, CACHE_DIR, telemetry)
    # Raise when there's no data (future race, timing not published yet) so the empty session isn't cached.
    if not _has_laps(session):
        raise RuntimeError("no timing data has been published for this session")
    return session


def lap_telemetry(lap, frequency=None):
    """Car data + position for one lap, merged, with Distance. Same as Lap.get_telemetry() minus
    'driver ahead', which would download every other car's telemetry too."""
    car = lap.get_car_data()
    try:
        tel = car.merge_channels(lap.get_pos_data(), frequency=frequency)
    except Exception:
        tel = car
    tel = tel.add_distance()
    try:
        tel = tel.add_relative_distance()
    except Exception:
        pass
    return tel


def get_race_telemetry(session, driver_code: str) -> pd.DataFrame:
    """Gets the fastest lap telemetry for a specific driver."""
    lap = session.laps.pick_drivers(driver_code).pick_fastest()
    return lap_telemetry(lap)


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
    """Drivers who took part (have laps), in result order."""
    try:
        drove = set(session.laps["Driver"].dropna().unique().tolist())
    except Exception:
        drove = set()
    res = session.results
    if res is not None and not res.empty:
        order = [a for a in res.sort_values("Position")["Abbreviation"].tolist() if isinstance(a, str)]
        if drove:
            order = [a for a in order if a in drove] + sorted(drove - set(order))
        return order
    return sorted(drove)


def rotate(xy: np.ndarray, angle_deg: float) -> np.ndarray:
    a = np.deg2rad(angle_deg)
    rot = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    return np.matmul(xy, rot)


class _RefLap:
    """Stands in for a Lap in CircuitInfo.add_marker_distance, using the single-car telemetry."""

    def __init__(self, lap):
        self.lap = lap

    def get_telemetry(self, frequency=None):
        return lap_telemetry(self.lap, frequency=frequency)


@st.cache_resource(max_entries=8, show_spinner=False)
def _circuit_info_cached(year: int, circuit_key: int, _session):
    from fastf1.mvapi import get_circuit_info

    ci = get_circuit_info(year=year, circuit_key=circuit_key)
    if ci is not None:
        try:
            ci.add_marker_distance(reference_lap=_RefLap(_session.laps.pick_fastest()))
        except Exception:
            pass
    return ci


def circuit_info(session):
    """Corners, marshal sectors and map rotation (MultiViewer data via FastF1)."""
    try:
        circ = session.session_info["Meeting"]["Circuit"]
        key = int(circ["Key"])
        if key == 149 and circ.get("ShortName") == "Mugello":
            key = 146
        return _circuit_info_cached(int(session.event.year), key, session)
    except Exception:
        return None


def delta_time(ref_lap, comp_lap):
    """Gap of comp_lap to ref_lap along the lap (s, positive = comp slower).
    Returns (delta, ref_tel, comp_tel) like the removed fastf1.utils.delta_time."""
    ref = ref_lap.get_car_data(interpolate_edges=True).add_distance()
    comp = comp_lap.get_car_data(interpolate_edges=True).add_distance()
    rt = ref["Time"].dt.total_seconds().to_numpy()
    ct = comp["Time"].dt.total_seconds().to_numpy()
    comp_on_ref = np.interp(ref["Distance"].to_numpy(), comp["Distance"].to_numpy(), ct)
    return pd.Series(comp_on_ref - rt, index=ref.index), ref, comp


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
