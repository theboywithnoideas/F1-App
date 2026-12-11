"""Fills a FastF1 Session with data from OpenF1 (https://openf1.org).

Since mid-October 2026 the F1 timing archive (livetiming.formula1.com/static) only answers with an F1 TV
subscription token, so FastF1 can no longer load laps, telemetry, positions, weather or race control messages
on its own. The event schedule and results (Jolpica/Ergast) still work. OpenF1 serves the same timing feed
for free from 2023 on, so we load the schedule/results with FastF1 and put OpenF1 data into the same
FastF1 objects (Laps, Telemetry, ...). Every page keeps using the normal FastF1 API.

Car telemetry and positions are big (~5 MB per driver per race), so they're only downloaded for the drivers a
page actually asks for, in parallel, and cached on disk.
"""
from __future__ import annotations

import concurrent.futures as cf
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from fastf1.core import Laps, SessionResults, Telemetry

BASE = "https://api.openf1.org/v1"
FIRST_YEAR = 2023
_http = requests.Session()
_http.headers["User-Agent"] = "F1-Dashboard/2.0 (+https://github.com/theboywithnoideas/F1-App)"
_lock = threading.Lock()
_RACE_LIKE = ("Race", "Sprint")


class OpenF1Unavailable(RuntimeError):
    pass


def _get(endpoint: str, **params) -> list[dict]:
    url = f"{BASE}/{endpoint}"
    for attempt in range(9):
        try:
            r = _http.get(url, params=params, timeout=90)
        except requests.RequestException as exc:
            if attempt == 8:
                raise OpenF1Unavailable(f"OpenF1 unreachable: {exc}") from exc
            time.sleep(1 + attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            try:
                wait = float(r.headers.get("Retry-After", ""))
            except ValueError:
                wait = 2.0 * (attempt + 1)
            time.sleep(min(max(wait, 1.0), 20.0))
            continue
        if r.status_code == 404:
            return []
        if r.status_code in (401, 403):
            raise OpenF1Unavailable("OpenF1 only serves this session to signed-in users while it is live – "
                                    "try again once it has finished.")
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):
            raise OpenF1Unavailable(str(data.get("detail") or data.get("error") or data))
        return data
    raise OpenF1Unavailable("OpenF1 is busy (rate limit) – try again in a few seconds.")


def _utc(s) -> pd.Series | pd.Timestamp:
    """OpenF1 dates → tz-naive UTC (what FastF1 uses)."""
    if isinstance(s, pd.Series):
        return pd.to_datetime(s, utc=True, format="ISO8601").dt.tz_localize(None)
    return pd.Timestamp(s).tz_convert("UTC").tz_localize(None) if pd.Timestamp(s).tzinfo else pd.Timestamp(s)


# --------------------------------------------------------------------------- disk cache
class _DiskCache:
    def __init__(self, root: Path, session_key: int, final: bool):
        self.dir = root / "openf1" / str(session_key)
        self.final = final          # only cache sessions that are over (live data keeps changing)
        if final:
            self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, name: str, fetch):
        path = self.dir / f"{name}.pkl"
        if self.final and path.exists():
            try:
                return pd.read_pickle(path)
            except Exception:
                path.unlink(missing_ok=True)
        df = fetch()
        if self.final and df is not None:
            tmp = path.with_suffix(".tmp")
            df.to_pickle(tmp)
            tmp.replace(path)
        return df


# --------------------------------------------------------------------------- session lookup
def find_session(session) -> dict:
    """The OpenF1 session matching a FastF1 session (by start time, then name)."""
    year = int(session.event.year)
    if year < FIRST_YEAR:
        raise OpenF1Unavailable(f"OpenF1 timing starts in {FIRST_YEAR}; {year} sessions need F1's own archive, "
                                "which now requires an F1 TV login.")
    rows = _get("sessions", year=year)
    if not rows:
        raise OpenF1Unavailable(f"OpenF1 has no {year} sessions yet.")
    want = pd.Timestamp(session.date)
    want = want.tz_convert("UTC").tz_localize(None) if want.tzinfo else want
    best, best_d = None, None
    for r in rows:
        d = abs((_utc(r["date_start"]) - want).total_seconds())
        name_ok = r.get("session_name") == session.name
        score = d - (3600 if name_ok else 0)
        if best is None or score < best_d:
            best, best_d = r, score
    if best is None or abs((_utc(best["date_start"]) - want).total_seconds()) > 6 * 3600:
        raise OpenF1Unavailable("OpenF1 has no data for this session yet.")
    return best


# --------------------------------------------------------------------------- lazy telemetry
class _LazyTelemetry(dict):
    """Dict of Telemetry per driver number that downloads a driver on first access.
    Iterating it (pos_data.items()) downloads every driver, in parallel."""

    def __init__(self, loader, drivers):
        super().__init__()
        self._loader, self._drivers, self._all = loader, list(drivers), False

    def __missing__(self, drv):
        drv = str(drv)
        if drv not in self._drivers:
            raise KeyError(drv)
        tel = self._loader(drv)
        dict.__setitem__(self, drv, tel)
        return tel

    def __contains__(self, drv):
        return str(drv) in self._drivers

    def _load_all(self):
        if self._all:
            return
        todo = [d for d in self._drivers if not dict.__contains__(self, d)]

        def safe(d):
            try:
                return self._loader(d)
            except Exception:
                return None          # skipped now, retried on the next access

        failed = False
        with cf.ThreadPoolExecutor(max_workers=3) as ex:
            for d, tel in zip(todo, ex.map(safe, todo)):
                if tel is None:
                    failed = True
                else:
                    dict.__setitem__(self, d, tel)
        if not any(dict.__contains__(self, d) for d in self._drivers):
            raise OpenF1Unavailable("OpenF1 is busy (rate limit) – try again in a minute.")
        self._all = not failed

    def __iter__(self):
        self._load_all()
        return iter([d for d in self._drivers if dict.__contains__(self, d) and not dict.__getitem__(self, d).empty])

    def __len__(self):
        return len(self._drivers)

    def keys(self):
        return list(iter(self))

    def items(self):
        return [(d, dict.__getitem__(self, d)) for d in iter(self)]

    def values(self):
        return [v for _, v in self.items()]


# --------------------------------------------------------------------------- the fill
def fill(session, cache_root: Path, telemetry: bool = True) -> None:
    info = find_session(session)
    key = int(info["session_key"])
    end = _utc(info.get("date_end") or info["date_start"])
    final = pd.Timestamp.utcnow().tz_localize(None) > end + pd.Timedelta(hours=1)
    cache = _DiskCache(cache_root, key, final)
    df = lambda endpoint, **p: (lambda: pd.DataFrame(_get(endpoint, session_key=key, **p)))  # noqa: E731

    laps_raw = cache.get("laps", df("laps"))
    if laps_raw.empty:
        raise OpenF1Unavailable("OpenF1 has no lap data for this session yet.")
    drivers_raw = cache.get("drivers", df("drivers"))
    stints = cache.get("stints", df("stints"))
    pits = cache.get("pit", df("pit"))
    weather = cache.get("weather", df("weather"))
    rcm = cache.get("race_control", df("race_control"))

    t0 = _utc(info["date_start"]) - pd.Timedelta(hours=1)     # data starts ~1 h before the session
    session._t0_date = t0
    # OpenF1 uses F1's own circuit keys, so FastF1's corner/rotation data (get_circuit_info) works again
    try:
        has_info = bool(session.session_info)
    except Exception:
        has_info = False
    if not has_info:
        session._session_info = {
            "Meeting": {"Name": session.event.get("EventName"),
                        "Circuit": {"Key": int(info.get("circuit_key") or 0),
                                    "ShortName": info.get("circuit_short_name")},
                        "Country": {"Name": info.get("country_name"), "Code": info.get("country_code")},
                        "Location": info.get("location")},
            "Name": info.get("session_name"), "Type": info.get("session_type"),
            "StartDate": _utc(info["date_start"]), "EndDate": end, "GmtOffset": info.get("gmt_offset"),
        }
    _set_results(session, drivers_raw, laps_raw)
    session._laps = _build_laps(session, laps_raw, stints, pits, t0)
    session._total_laps = int(session._laps["LapNumber"].max()) if session.name in _RACE_LIKE else None
    first = session._laps["LapStartTime"].min()
    session._session_start_time = first
    session._session_status = pd.DataFrame({"Time": [first], "Status": ["Started"]})
    session._track_status = pd.DataFrame({"Time": [first], "Status": ["1"], "Message": ["AllClear"]})
    session._weather_data = _weather(weather, t0)
    session._race_control_messages = _race_control(rcm)
    session._laps["LapStartDate"] = session._laps["LapStartTime"] + t0

    drivers = list(session._laps["DriverNumber"].dropna().unique())

    def car(drv):
        raw = cache.get(f"car_{drv}", df("car_data", driver_number=int(drv)))
        return _car_tel(session, drv, raw, t0)

    def pos(drv):
        raw = cache.get(f"pos_{drv}", df("location", driver_number=int(drv)))
        return _pos_tel(session, drv, raw, t0)

    session._car_data = _LazyTelemetry(car, drivers)
    session._pos_data = _LazyTelemetry(pos, drivers)
    session._openf1_key = key


def _set_results(session, drivers_raw: pd.DataFrame, laps_raw: pd.DataFrame) -> None:
    try:
        res = session.results
    except Exception:
        res = None
    have = res is not None and not res.empty and res["Abbreviation"].notna().any()
    rows = []
    for r in drivers_raw.drop_duplicates("driver_number", keep="last").itertuples():
        colour = getattr(r, "team_colour", None)
        rows.append({
            "DriverNumber": str(r.driver_number),
            "BroadcastName": getattr(r, "broadcast_name", None),
            "Abbreviation": getattr(r, "name_acronym", None),
            "FirstName": getattr(r, "first_name", None),
            "LastName": getattr(r, "last_name", None),
            "FullName": getattr(r, "full_name", None) or getattr(r, "broadcast_name", None),
            "TeamName": getattr(r, "team_name", None),
            "TeamColor": colour if isinstance(colour, str) else None,
            "HeadshotUrl": getattr(r, "headshot_url", None),
            "CountryCode": getattr(r, "country_code", None),
        })
    of = pd.DataFrame(rows)
    if of.empty:
        if not have:
            raise OpenF1Unavailable("No driver list for this session.")
        return
    of = of.set_index("DriverNumber", drop=False)
    # full names from OpenF1 are upper-case surnames ("Max VERSTAPPEN"); prefer first + last name
    fn = of["FirstName"].fillna("") + " " + of["LastName"].fillna("")
    of["FullName"] = fn.str.strip().where(fn.str.strip() != "", of["FullName"])
    official = session.name in ("Race", "Sprint", "Qualifying")
    if have:
        base = res.copy()
        base.index = base["DriverNumber"].astype(str)
        for col in ("TeamColor", "HeadshotUrl", "CountryCode", "BroadcastName", "TeamName", "FullName",
                    "Abbreviation", "FirstName", "LastName"):
            if col in of:
                cur = base[col] if col in base else pd.Series(index=base.index, dtype=object)
                cur = cur.where(cur.notna() & (cur.astype(str) != "") & (cur.astype(str) != "nan"),
                                of[col].reindex(base.index))
                base[col] = cur
        missing = of.index.difference(base.index)
        if len(missing):
            base = pd.concat([base, of.loc[missing]])
        if not official:   # Jolpica returns the race result for practice sessions – not this session's order
            for col in ("Position", "ClassifiedPosition", "GridPosition", "Points", "Status", "Time"):
                if col in base:
                    base[col] = np.nan if col != "Status" else ""
        out = base
    else:
        out = of
    session._results = SessionResults(out, _force_default_cols=True)


def _build_laps(session, raw: pd.DataFrame, stints: pd.DataFrame, pits: pd.DataFrame, t0) -> Laps:
    L = raw.copy()
    L["DriverNumber"] = L["driver_number"].astype(int).astype(str)
    L = L.sort_values(["DriverNumber", "lap_number"]).reset_index(drop=True)
    start = _utc(L["date_start"]) if "date_start" in L else pd.Series(pd.NaT, index=L.index)
    dur = pd.to_timedelta(pd.to_numeric(L["lap_duration"], errors="coerce"), unit="s")
    L["LapStartTime"] = start - t0
    nxt = L.groupby("DriverNumber")["LapStartTime"].shift(-1)
    L["Time"] = (L["LapStartTime"] + dur).fillna(nxt)
    L["LapTime"] = dur
    for k in (1, 2, 3):
        L[f"Sector{k}Time"] = pd.to_timedelta(pd.to_numeric(L.get(f"duration_sector_{k}"), errors="coerce"), unit="s")
    L["Sector1SessionTime"] = L["LapStartTime"] + L["Sector1Time"]
    L["Sector2SessionTime"] = L["Sector1SessionTime"] + L["Sector2Time"]
    L["Sector3SessionTime"] = L["Sector2SessionTime"] + L["Sector3Time"]
    L["SpeedI1"] = pd.to_numeric(L.get("i1_speed"), errors="coerce")
    L["SpeedI2"] = pd.to_numeric(L.get("i2_speed"), errors="coerce")
    L["SpeedST"] = pd.to_numeric(L.get("st_speed"), errors="coerce")
    L["SpeedFL"] = np.nan
    L["LapNumber"] = L["lap_number"].astype(float)

    # pit stops: entry on the in-lap, exit on the next lap
    L["PitInTime"] = pd.Series(pd.NaT, index=L.index, dtype="timedelta64[ns]")
    L["PitOutTime"] = pd.Series(pd.NaT, index=L.index, dtype="timedelta64[ns]")
    if not pits.empty:
        for p in pits.itertuples():
            drv = str(int(p.driver_number))
            when = _utc(p.date) - t0
            dur_p = getattr(p, "lane_duration", None) or getattr(p, "pit_duration", None)
            lane = pd.Timedelta(seconds=float(dur_p)) if dur_p and not pd.isna(dur_p) else pd.Timedelta(seconds=22)
            inlap = (L["DriverNumber"] == drv) & (L["LapNumber"] == float(p.lap_number))
            L.loc[inlap, "PitInTime"] = when
            outlap = (L["DriverNumber"] == drv) & (L["LapNumber"] == float(p.lap_number) + 1)
            L.loc[outlap, "PitOutTime"] = when + lane
    pout = L.get("is_pit_out_lap", pd.Series(False, index=L.index)).fillna(False).astype(bool)
    L.loc[pout & L["PitOutTime"].isna(), "PitOutTime"] = L.loc[pout & L["PitOutTime"].isna(), "LapStartTime"]

    # tyres
    L["Compound"] = None
    L["TyreLife"] = np.nan
    L["Stint"] = np.nan
    L["FreshTyre"] = False
    if not stints.empty:
        for s in stints.itertuples():
            drv = str(int(s.driver_number))
            a = s.lap_start if not pd.isna(s.lap_start) else 1
            b = s.lap_end if not pd.isna(s.lap_end) else 999
            m = (L["DriverNumber"] == drv) & (L["LapNumber"] >= a) & (L["LapNumber"] <= b)
            age0 = s.tyre_age_at_start if not pd.isna(s.tyre_age_at_start) else 0
            L.loc[m, "Compound"] = s.compound
            L.loc[m, "Stint"] = float(s.stint_number)
            L.loc[m, "TyreLife"] = age0 + (L.loc[m, "LapNumber"] - a) + 1
            L.loc[m, "FreshTyre"] = age0 == 0

    res = session.results
    abbr = dict(zip(res["DriverNumber"].astype(str), res["Abbreviation"]))
    team = dict(zip(res["DriverNumber"].astype(str), res["TeamName"]))
    L["Driver"] = L["DriverNumber"].map(abbr)
    L["Team"] = L["DriverNumber"].map(team)
    L = L[L["Driver"].notna()]

    # personal bests (pick_fastest uses them): each lap that beats the driver's best so far
    L["IsPersonalBest"] = False
    for _, idx in L.groupby("DriverNumber").groups.items():
        best = None
        for i in sorted(idx, key=lambda j: L.at[j, "LapNumber"]):
            lt = L.at[i, "LapTime"]
            if pd.notna(lt) and (best is None or lt < best):
                best = lt
                L.at[i, "IsPersonalBest"] = True

    # race position at the end of each lap (order of crossing the line)
    L["Position"] = np.nan
    if session.name in _RACE_LIKE:
        for n, grp in L.groupby("LapNumber"):
            order = grp["Time"].sort_values().index
            L.loc[order, "Position"] = np.arange(1, len(order) + 1, dtype=float)

    L["TrackStatus"] = "1"
    L["Deleted"] = False
    L["DeletedReason"] = ""
    L["FastF1Generated"] = False
    L["IsAccurate"] = L["LapTime"].notna() & L["PitInTime"].isna() & L["PitOutTime"].isna()
    keep = list(Laps._COLUMNS)
    for c in keep:
        if c not in L:
            L[c] = np.nan
    L["LapStartDate"] = L["LapStartTime"] + t0
    return Laps(L[keep].reset_index(drop=True), session=session, _force_default_cols=True)


def _weather(w: pd.DataFrame, t0) -> pd.DataFrame:
    if w.empty:
        return pd.DataFrame(columns=["Time", "AirTemp", "Humidity", "Pressure", "Rainfall", "TrackTemp",
                                     "WindDirection", "WindSpeed"])
    w = w.sort_values("date")
    return pd.DataFrame({
        "Time": (_utc(w["date"]) - t0).values,
        "AirTemp": w.get("air_temperature").values,
        "Humidity": w.get("humidity").values,
        "Pressure": w.get("pressure").values,
        "Rainfall": w.get("rainfall").fillna(0).astype(float).gt(0).values,
        "TrackTemp": w.get("track_temperature").values,
        "WindDirection": w.get("wind_direction").values,
        "WindSpeed": w.get("wind_speed").values,
    })


def _race_control(m: pd.DataFrame) -> pd.DataFrame:
    cols = ["Time", "Category", "Message", "Status", "Flag", "Scope", "Sector", "RacingNumber", "Lap"]
    if m.empty:
        return pd.DataFrame(columns=cols)
    m = m.sort_values("date")
    rn = m.get("driver_number")
    return pd.DataFrame({
        "Time": _utc(m["date"]).values,
        "Category": m.get("category").values,
        "Message": m.get("message").values,
        "Status": None,
        "Flag": m.get("flag").values,
        "Scope": m.get("scope").values,
        "Sector": m.get("sector").values,
        "RacingNumber": rn.map(lambda v: None if pd.isna(v) else str(int(v))).values if rn is not None else None,
        "Lap": m.get("lap_number").values,
    })


def _tel(session, drv, df: pd.DataFrame, t0) -> Telemetry:
    date = _utc(df["date"]).dt.round("ms")
    df = df.drop(columns="date").assign(Date=date.values, Time=(date - t0).values, SessionTime=(date - t0).values)
    return Telemetry(df, session=session, driver=drv, _cast_default_cols=True)


def _car_tel(session, drv, raw: pd.DataFrame, t0) -> Telemetry:
    if raw is None or raw.empty:
        return Telemetry(session=session, driver=drv, _cast_default_cols=True)
    raw = raw.sort_values("date").drop_duplicates("date")
    df = pd.DataFrame({
        "date": raw["date"].values,
        "RPM": pd.to_numeric(raw["rpm"], errors="coerce").values,
        "Speed": pd.to_numeric(raw["speed"], errors="coerce").values,
        "nGear": pd.to_numeric(raw["n_gear"], errors="coerce").fillna(0).astype(int).values,
        "Throttle": pd.to_numeric(raw["throttle"], errors="coerce").clip(0, 100).values,
        "Brake": pd.to_numeric(raw["brake"], errors="coerce").fillna(0).gt(0).values,
        "DRS": pd.to_numeric(raw["drs"], errors="coerce").fillna(0).astype(int).values,
        "Source": "car",
    })
    return _tel(session, drv, df, t0)


def _pos_tel(session, drv, raw: pd.DataFrame, t0) -> Telemetry:
    if raw is None or raw.empty:
        return Telemetry(session=session, driver=drv, _cast_default_cols=True)
    raw = raw.sort_values("date").drop_duplicates("date")
    x, y, z = (pd.to_numeric(raw[c], errors="coerce").astype(float) for c in ("x", "y", "z"))
    off = (x == 0) & (y == 0)
    df = pd.DataFrame({
        "date": raw["date"].values,
        "X": x.values, "Y": y.values, "Z": z.values,
        "Status": np.where(off.values, "OffTrack", "OnTrack"),
        "Source": "pos",
    })
    return _tel(session, drv, df, t0)
