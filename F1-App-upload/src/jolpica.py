"""Jolpica-F1 API client (the community successor of the Ergast API).

Covers every season since 1950: calendars, results, qualifying, sprints,
standings, pit stops, drivers, constructors and circuits.
Docs: https://github.com/jolpica/jolpica-f1
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

BASE = "https://api.jolpi.ca/ergast/f1"
_http = requests.Session()
_http.headers["User-Agent"] = "F1-Dashboard/2.0 (+https://github.com/theboywithnoideas/F1-App)"

DAY = 60 * 60 * 24


def _get(path: str, params: dict | None = None) -> dict:
    url = f"{BASE}/{path}.json"
    last_exc = None
    for attempt in range(4):
        try:
            r = _http.get(url, params=params, timeout=25)
            if r.status_code == 429:  # rate limited (4 req/s, 500 req/h)
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()["MRData"]
        except requests.RequestException as exc:  # network hiccup -> retry
            last_exc = exc
            time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"Jolpica request failed: {url} ({last_exc})")


def _get_all(path: str, table: str, key: str, limit: int = 100) -> list[dict]:
    """Follow pagination and return every item of MRData[table][key]."""
    items, offset = [], 0
    while True:
        data = _get(path, {"limit": limit, "offset": offset})
        items.extend(data.get(table, {}).get(key, []))
        offset += limit
        if offset >= int(data.get("total", 0)):
            return items


def _name(d: dict) -> str:
    return f"{d.get('givenName', '')} {d.get('familyName', '')}".strip()


# --------------------------------------------------------------------------- calendar
@st.cache_data(ttl=6 * 3600, show_spinner=False)
def schedule(season: int | str = "current") -> pd.DataFrame:
    races = _get_all(f"{season}", "RaceTable", "Races")
    rows = []
    for r in races:
        c = r["Circuit"]
        loc = c["Location"]
        row = {
            "season": int(r["season"]),
            "round": int(r["round"]),
            "raceName": r["raceName"],
            "circuitId": c["circuitId"],
            "circuitName": c["circuitName"],
            "circuitUrl": c.get("url"),
            "locality": loc.get("locality"),
            "country": loc.get("country"),
            "lat": float(loc.get("lat", 0)),
            "lon": float(loc.get("long", 0)),
            "url": r.get("url"),
            "Race": _ts(r.get("date"), r.get("time")),
        }
        for key, label in [
            ("FirstPractice", "Practice 1"),
            ("SecondPractice", "Practice 2"),
            ("ThirdPractice", "Practice 3"),
            ("SprintQualifying", "Sprint Qualifying"),
            ("SprintShootout", "Sprint Shootout"),
            ("Sprint", "Sprint"),
            ("Qualifying", "Qualifying"),
        ]:
            if key in r:
                row[label] = _ts(r[key].get("date"), r[key].get("time"))
        rows.append(row)
    df = pd.DataFrame(rows)
    if not df.empty:
        df["isSprint"] = df["Sprint"].notna() if "Sprint" in df else False
    return df


def _ts(date, tm):
    if not date:
        return pd.NaT
    return pd.to_datetime(f"{date}T{tm or '00:00:00Z'}", utc=True, errors="coerce")


# --------------------------------------------------------------------------- results
def _result_rows(races: list[dict], kind: str = "Results") -> pd.DataFrame:
    rows = []
    for r in races:
        for res in r.get(kind, []):
            d, c = res["Driver"], res["Constructor"]
            row = {
                "season": int(r["season"]),
                "round": int(r["round"]),
                "raceName": r["raceName"],
                "circuitId": r["Circuit"]["circuitId"],
                "date": r.get("date"),
                "position": _int(res.get("position")),
                "positionText": res.get("positionText"),
                "points": float(res.get("points", 0) or 0),
                "grid": _int(res.get("grid")),
                "laps": _int(res.get("laps")),
                "status": res.get("status"),
                "time": res.get("Time", {}).get("time"),
                "fastestLapRank": _int(res.get("FastestLap", {}).get("rank")),
                "fastestLapTime": res.get("FastestLap", {}).get("Time", {}).get("time"),
                "driverId": d["driverId"],
                "code": d.get("code") or d["familyName"][:3].upper(),
                "number": d.get("permanentNumber") or res.get("number"),
                "driver": _name(d),
                "nationality": d.get("nationality"),
                "constructorId": c["constructorId"],
                "constructor": c["name"],
            }
            for q in ("Q1", "Q2", "Q3"):
                if q in res:
                    row[q] = res[q]
            rows.append(row)
    return pd.DataFrame(rows)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def season_results(season: int | str = "current") -> pd.DataFrame:
    return _result_rows(_get_all(f"{season}/results", "RaceTable", "Races"))


@st.cache_data(ttl=3600, show_spinner=False)
def sprint_results(season: int | str = "current") -> pd.DataFrame:
    return _result_rows(_get_all(f"{season}/sprint", "RaceTable", "Races"), "SprintResults")


@st.cache_data(ttl=3600, show_spinner=False)
def season_qualifying(season: int | str = "current") -> pd.DataFrame:
    return _result_rows(_get_all(f"{season}/qualifying", "RaceTable", "Races"), "QualifyingResults")


@st.cache_data(ttl=3600, show_spinner=False)
def race_results(season: int, rnd: int) -> pd.DataFrame:
    return _result_rows(_get_all(f"{season}/{rnd}/results", "RaceTable", "Races"))


@st.cache_data(ttl=3600, show_spinner=False)
def pit_stops(season: int, rnd: int) -> pd.DataFrame:
    races = _get_all(f"{season}/{rnd}/pitstops", "RaceTable", "Races")
    rows = []
    for r in races:
        for p in r.get("PitStops", []):
            rows.append(
                {
                    "driverId": p["driverId"],
                    "lap": int(p["lap"]),
                    "stop": int(p["stop"]),
                    "time": p.get("time"),
                    "duration": pd.to_numeric(p.get("duration"), errors="coerce"),
                }
            )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- standings
@st.cache_data(ttl=3600, show_spinner=False)
def driver_standings(season: int | str = "current", rnd: int | None = None) -> pd.DataFrame:
    path = f"{season}/{rnd}/driverStandings" if rnd else f"{season}/driverStandings"
    lists = _get_all(path, "StandingsTable", "StandingsLists")
    rows = []
    for sl in lists:
        for s in sl["DriverStandings"]:
            d = s["Driver"]
            team = s["Constructors"][-1] if s.get("Constructors") else {}
            rows.append(
                {
                    "season": int(sl["season"]),
                    "round": int(sl["round"]),
                    "position": _int(s.get("position")),
                    "points": float(s["points"]),
                    "wins": int(s["wins"]),
                    "driverId": d["driverId"],
                    "code": d.get("code") or d["familyName"][:3].upper(),
                    "number": d.get("permanentNumber"),
                    "driver": _name(d),
                    "nationality": d.get("nationality"),
                    "driverUrl": d.get("url"),
                    "constructorId": team.get("constructorId"),
                    "constructor": team.get("name"),
                }
            )
    return pd.DataFrame(rows)


@st.cache_data(ttl=3600, show_spinner=False)
def constructor_standings(season: int | str = "current", rnd: int | None = None) -> pd.DataFrame:
    path = f"{season}/{rnd}/constructorStandings" if rnd else f"{season}/constructorStandings"
    lists = _get_all(path, "StandingsTable", "StandingsLists")
    rows = []
    for sl in lists:
        for s in sl["ConstructorStandings"]:
            c = s["Constructor"]
            rows.append(
                {
                    "season": int(sl["season"]),
                    "round": int(sl["round"]),
                    "position": _int(s.get("position")),
                    "points": float(s["points"]),
                    "wins": int(s["wins"]),
                    "constructorId": c["constructorId"],
                    "constructor": c["name"],
                    "nationality": c.get("nationality"),
                    "url": c.get("url"),
                }
            )
    return pd.DataFrame(rows)


@st.cache_data(ttl=3600, show_spinner=False)
def points_progression(season: int | str = "current") -> pd.DataFrame:
    """Cumulative points per driver after every round (race + sprint)."""
    res = season_results(season)
    if res.empty:
        return res
    spr = sprint_results(season)
    pts = pd.concat([res, spr]) if not spr.empty else res
    per_round = pts.groupby(["round", "driverId", "code", "driver"], as_index=False)["points"].sum()
    team = res.sort_values("round").groupby("driverId")["constructorId"].last()
    rounds = sorted(res["round"].unique())
    drivers = per_round[["driverId", "code", "driver"]].drop_duplicates("driverId")
    grid = drivers.merge(pd.DataFrame({"round": rounds}), how="cross")
    grid = grid.merge(per_round[["round", "driverId", "points"]], on=["round", "driverId"], how="left")
    grid["points"] = grid["points"].fillna(0)
    grid = grid.sort_values(["driverId", "round"])
    grid["cumPoints"] = grid.groupby("driverId")["points"].cumsum()
    grid["constructorId"] = grid["driverId"].map(team)
    names = res.drop_duplicates("round").set_index("round")["raceName"]
    grid["raceName"] = grid["round"].map(names)
    return grid


@st.cache_data(ttl=3600, show_spinner=False)
def constructor_progression(season: int | str = "current") -> pd.DataFrame:
    res = season_results(season)
    if res.empty:
        return res
    spr = sprint_results(season)
    pts = pd.concat([res, spr]) if not spr.empty else res
    per = pts.groupby(["round", "constructorId", "constructor"], as_index=False)["points"].sum()
    per = per.sort_values(["constructorId", "round"])
    per["cumPoints"] = per.groupby("constructorId")["points"].cumsum()
    return per


# --------------------------------------------------------------------------- history
@st.cache_data(ttl=7 * DAY, show_spinner=False)
def seasons() -> list[int]:
    data = _get_all("seasons", "SeasonTable", "Seasons")
    return sorted((int(s["season"]) for s in data), reverse=True)


_CHAMPIONS_FILE = Path(__file__).resolve().parent / "static" / "champions.json"


def _snapshot(key: str) -> list[dict]:
    try:
        return json.loads(_CHAMPIONS_FILE.read_text(encoding="utf-8"))[key]
    except (OSError, ValueError, KeyError):
        return []


def _finished_seasons_after(last: int) -> list[int]:
    """Seasons after `last` whose final race is already in the past."""
    out = []
    for yr in range(last + 1, pd.Timestamp.now().year + 1):
        try:
            sched = schedule(yr)
        except Exception:
            break
        if sched.empty or sched["Race"].max() + pd.Timedelta(hours=4) > pd.Timestamp.now(tz="UTC"):
            break
        out.append(yr)
    return out


@st.cache_data(ttl=DAY, show_spinner=False)
def driver_champions() -> pd.DataFrame:
    """Jolpica only serves standings per season, so we ship a snapshot
    (scripts/build_champions.py) and top it up with newer finished seasons."""
    df = pd.DataFrame(_snapshot("drivers"))
    for yr in _finished_seasons_after(int(df["season"].max()) if not df.empty else 1949):
        s = driver_standings(yr)
        if not s.empty:
            r = s.iloc[0]
            df = pd.concat([df, pd.DataFrame([{
                "season": yr, "driverId": r["driverId"], "driver": r["driver"], "nationality": r["nationality"],
                "constructor": r["constructor"], "constructorId": r["constructorId"], "points": r["points"],
                "wins": r["wins"]}])], ignore_index=True)
    return df.sort_values("season", ascending=False)


@st.cache_data(ttl=DAY, show_spinner=False)
def constructor_champions() -> pd.DataFrame:
    df = pd.DataFrame(_snapshot("constructors"))
    for yr in _finished_seasons_after(int(df["season"].max()) if not df.empty else 1957):
        s = constructor_standings(yr)
        if not s.empty:
            r = s.iloc[0]
            df = pd.concat([df, pd.DataFrame([{
                "season": yr, "constructor": r["constructor"], "constructorId": r["constructorId"],
                "nationality": r["nationality"], "points": r["points"], "wins": r["wins"]}])], ignore_index=True)
    return df.sort_values("season", ascending=False)


@st.cache_data(ttl=7 * DAY, show_spinner=False)
def circuits() -> pd.DataFrame:
    data = _get_all("circuits", "CircuitTable", "Circuits")
    return pd.DataFrame(
        [
            {
                "circuitId": c["circuitId"],
                "circuitName": c["circuitName"],
                "url": c.get("url"),
                "locality": c["Location"].get("locality"),
                "country": c["Location"].get("country"),
                "lat": float(c["Location"]["lat"]),
                "lon": float(c["Location"]["long"]),
            }
            for c in data
        ]
    )


@st.cache_data(ttl=DAY, show_spinner=False)
def circuit_winners(circuit_id: str) -> pd.DataFrame:
    return _result_rows(_get_all(f"circuits/{circuit_id}/results/1", "RaceTable", "Races"))


@st.cache_data(ttl=DAY, show_spinner=False)
def season_drivers(season: int | str = "current") -> pd.DataFrame:
    data = _get_all(f"{season}/drivers", "DriverTable", "Drivers")
    return pd.DataFrame(
        [
            {
                "driverId": d["driverId"],
                "code": d.get("code"),
                "number": d.get("permanentNumber"),
                "driver": _name(d),
                "dob": d.get("dateOfBirth"),
                "nationality": d.get("nationality"),
                "url": d.get("url"),
            }
            for d in data
        ]
    )


@st.cache_data(ttl=DAY, show_spinner=False)
def driver_career(driver_id: str) -> pd.DataFrame:
    return _result_rows(_get_all(f"drivers/{driver_id}/results", "RaceTable", "Races"))


@st.cache_data(ttl=DAY, show_spinner=False)
def driver_standings_for(driver_id: str) -> pd.DataFrame:
    """Final championship position for every season the driver raced in."""
    career = driver_career(driver_id)
    if career.empty:
        return pd.DataFrame()
    lists = []
    for yr in sorted(career["season"].unique()):
        lists += _get_all(f"{yr}/drivers/{driver_id}/driverStandings", "StandingsTable", "StandingsLists")
        time.sleep(0.25)  # stay well under Jolpica's 4 req/s burst limit
    rows = []
    for sl in lists:
        for s in sl["DriverStandings"]:
            team = s["Constructors"][-1] if s.get("Constructors") else {}
            rows.append(
                {
                    "season": int(sl["season"]),
                    "position": _int(s.get("position")),
                    "points": float(s["points"]),
                    "wins": int(s["wins"]),
                    "constructor": team.get("name"),
                    "constructorId": team.get("constructorId"),
                }
            )
    return pd.DataFrame(rows)
