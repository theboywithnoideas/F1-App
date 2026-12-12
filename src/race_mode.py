"""Race Mode – turns a real race into a drivable scenario.

Builds a compact JSON payload for the browser game (src/race_mode.html):
  * the circuit centre-line (x, y, z in metres) from the fastest lap's GPS trace
  * every other car as a "ghost": its distance along the track (s, unwrapped
    over laps) and lateral offset (d) sampled every DT seconds, taken from the
    official position feed. Rendering cars on the centre-line at (s, d) keeps
    them perfectly smooth through corners even though GPS is only ~4 Hz.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src import f1_data

TRACKS = Path(__file__).resolve().parent.parent / "static" / "tracks"
LAYOUTS = TRACKS / "layouts.json"   # scripts/build_track_layouts.py
TRACK_MODELS = {"silverstone": ("silverstone",)}   # model name → words in the event location / circuit name


def track_key(*names) -> str | None:
    """Which circuit model (static/tracks/<key>.glb, built by scripts/optimize_track_model.py) fits this event."""
    text = " ".join(str(n or "") for n in names).lower()
    return next((k for k, words in TRACK_MODELS.items() if any(w in text for w in words)), None)
SOLO_TEAMS = {   # team → colour for a free drive (no race data)
    "Red Bull Racing": "#3671C6", "Ferrari": "#E8002D", "McLaren": "#FF8000", "Mercedes": "#27F4D2",
    "Aston Martin": "#229971", "Alpine": "#0093CC", "Williams": "#64C4FF", "Racing Bulls": "#6692FF",
    "Haas F1 Team": "#B6BABD", "Audi": "#BB0A30", "Cadillac": "#C8A45D",
}
STEP = 4.0  # metres between centre-line points
DT = 0.5  # seconds between ghost samples
HTML_TEMPLATE = Path(__file__).resolve().parent / "race_mode.html"
CAR_MODEL = Path(__file__).resolve().parent / "static" / "f1car.glb"   # built by scripts/build_car_model.py
ENGINE_LOOP = Path(__file__).resolve().parent / "static" / "engine_loop.wav"   # scripts/make_engine_loop.py
TEAM_MODELS =Path(__file__).resolve().parent.parent / "static" / "cars"  # optimised by scripts/optimize_car_model.py


# --------------------------------------------------------------------------- geometry
def centerline(session) -> tuple[np.ndarray, np.ndarray, float]:
    """Closed, evenly spaced and smoothed centre-line. Returns (pts[n,3], s[n], length)."""
    lap = session.laps.pick_fastest()
    pos = lap.get_pos_data()
    xyz = pos[["X", "Y", "Z"]].to_numpy(dtype=float) / 10.0  # FastF1 units are 1/10 m
    xyz = xyz[~((xyz[:, 0] == 0) & (xyz[:, 1] == 0))]
    seg = np.hypot(np.diff(xyz[:, 0]), np.diff(xyz[:, 1]))
    keep = np.r_[True, seg > 0.05]
    xyz = xyz[keep]
    dist = np.r_[0, np.cumsum(np.hypot(np.diff(xyz[:, 0]), np.diff(xyz[:, 1])))]
    closing = float(np.hypot(*(xyz[0, :2] - xyz[-1, :2])))
    length = dist[-1] + closing
    n = max(int(length // STEP), 50)
    s_new = np.linspace(0, length, n, endpoint=False)
    dd = np.r_[dist, length]
    pts = np.stack([np.interp(s_new, dd, np.r_[xyz[:, k], xyz[0, k]]) for k in range(3)], axis=1)

    # circular moving-average to remove GPS jitter (wider window for elevation)
    def smooth(col, k):
        pad = np.r_[col[-k:], col, col[:k]]
        return np.convolve(pad, np.ones(k) / k, mode="same")[k:-k]

    pts[:, 0] = smooth(pts[:, 0], 5)
    pts[:, 1] = smooth(pts[:, 1], 5)
    pts[:, 2] = smooth(pts[:, 2], 15)
    pts[:, 2] -= pts[:, 2].min()

    seg = np.hypot(np.diff(np.r_[pts[:, 0], pts[0, 0]]), np.diff(np.r_[pts[:, 1], pts[0, 1]]))
    s_pts = np.r_[0, np.cumsum(seg)[:-1]]
    return pts, s_pts, float(seg.sum())


def project(px: np.ndarray, py: np.ndarray, pts: np.ndarray, s_pts: np.ndarray, length: float):
    """Project points onto the centre-line -> (s within lap, signed lateral offset; left = +)."""
    nxt = np.roll(pts[:, :2], -1, axis=0)
    tang = nxt - pts[:, :2]
    seglen = np.linalg.norm(tang, axis=1)
    tang = tang / seglen[:, None]
    s_out = np.empty(len(px))
    d_out = np.empty(len(px))
    for a in range(0, len(px), 2000):
        p = np.stack([px[a:a + 2000], py[a:a + 2000]], axis=1)
        dist2 = ((p[:, None, :] - pts[None, :, :2]) ** 2).sum(-1)
        i = dist2.argmin(1)
        v = p - pts[i, :2]
        t = np.clip((v * tang[i]).sum(1), -seglen[i - 1], seglen[i])
        q = pts[i, :2] + tang[i] * t[:, None]
        w = p - q
        d_out[a:a + 2000] = -w[:, 0] * tang[i, 1] + w[:, 1] * tang[i, 0]
        s_out[a:a + 2000] = (s_pts[i] + t) % length
    return s_out, d_out


# --------------------------------------------------------------------------- ghosts
def _ghost_track(pos: pd.DataFrame, drv_laps: pd.DataFrame, grid: np.ndarray, t0: float, t1: float,
                 pts, s_pts, length):
    none = np.full(len(grid), np.nan)
    if pos is None or pos.empty or drv_laps.empty:
        return none, none
    st = pos["SessionTime"].dt.total_seconds().to_numpy()
    sel = (st >= t0 - 10) & (st <= t1 + 10)
    x = pos["X"].to_numpy(dtype=float)[sel] / 10.0
    y = pos["Y"].to_numpy(dtype=float)[sel] / 10.0
    t = st[sel]
    ok = ~((x == 0) & (y == 0))
    x, y, t = x[ok], y[ok], t[ok]
    if len(t) < 4:
        return none, none
    s_loc, d = project(x, y, pts, s_pts, length)

    # unwrap: pick the lap count that agrees with the official lap timing
    lap_end = np.sort(drv_laps["Time"].dt.total_seconds().dropna().to_numpy())
    k = int(np.searchsorted(lap_end, t[0], side="right"))
    cur = drv_laps[drv_laps["LapNumber"] == k + 1]
    frac = 0.5 if k else 0.0
    if not cur.empty:
        start = cur["LapStartTime"].iloc[0]
        dur = cur["LapTime"].iloc[0]
        if pd.notna(start) and pd.notna(dur) and dur.total_seconds() > 0:
            frac = (t[0] - start.total_seconds()) / dur.total_seconds()
    expected = (k + float(np.clip(frac, -0.3, 1.1))) * length
    cands = k * length + s_loc[0] + np.array([-length, 0.0, length])
    s0 = cands[np.argmin(np.abs(cands - expected))]
    ds = np.diff(s_loc)
    ds = (ds + length / 2) % length - length / 2
    s_un = s0 + np.r_[0.0, np.cumsum(ds)]

    sg = np.interp(grid, t, s_un, left=np.nan, right=np.nan)
    dg = np.interp(grid, t, d, left=np.nan, right=np.nan)
    gone = np.zeros(len(grid), dtype=bool)
    if len(lap_end):
        gone |= grid > lap_end[-1] + 15  # retired or finished: remove the car
    # a car that stops and never moves again (retired, parked by the track or in the garage) is taken away
    # 8 s after it stopped – including cars that retired before finishing a lap, which have no lap_end at all.
    # Cars that wait and then go again (red-flag queue, long pit stop) stay.
    v = np.abs(np.diff(s_un)) / np.maximum(np.diff(t), 1e-3)
    moving = np.nonzero(v > 1.0)[0]
    last_move = t[moving[-1] + 1] if len(moving) else -np.inf
    gone |= grid > last_move + 8
    sg[gone] = np.nan
    dg[gone] = np.nan
    return sg, dg


def _enc(a: np.ndarray, scale: float = 10.0) -> list:
    return [None if np.isnan(v) else int(round(v * scale)) for v in a]


def build_payload(session, player: str, start_lap: int, n_laps: int) -> dict:
    pts, s_pts, length = centerline(session)
    laps = session.laps
    max_lap = int(laps["LapNumber"].max())
    start_lap = int(np.clip(start_lap, 1, max_lap))
    end_lap = int(min(start_lap + n_laps - 1, max_lap))

    t0 = laps.loc[laps["LapNumber"] == start_lap, "LapStartTime"].min()
    t_end = laps.loc[laps["LapNumber"] == end_lap, "Time"].max()
    t0s = t0.total_seconds()
    t1s = (t_end.total_seconds() if pd.notna(t_end) else t0s + n_laps * 120) + 120
    grid = np.arange(t0s, t1s, DT)

    quick = laps.pick_quicklaps()["LapTime"].dt.total_seconds()
    ref_lap = float(quick.median()) if not quick.empty else 90.0

    ghosts, raw_d, events = [], {}, []
    for num, pos in session.pos_data.items():
        try:
            info = session.get_driver(num)
        except Exception:
            continue
        code = info["Abbreviation"]
        dl = laps.pick_drivers(code).sort_values("LapNumber")
        sg, dg = _ghost_track(pos, dl, grid, t0s, t1s, pts, s_pts, length)
        raw_d[code] = dg
        real = {
            int(r.LapNumber): round(r.LapTime.total_seconds(), 3)
            for r in dl.itertuples()
            if start_lap <= r.LapNumber <= end_lap and pd.notna(r.LapTime)
        }
        cur = dl[dl["LapNumber"] == start_lap]
        if cur.empty:
            cur = dl[dl["LapNumber"] <= start_lap].tail(1)
        compound = str(cur["Compound"].iloc[0]) if not cur.empty and pd.notna(cur["Compound"].iloc[0]) else "MEDIUM"
        age = float(cur["TyreLife"].iloc[0]) if not cur.empty and pd.notna(cur["TyreLife"].iloc[0]) else 1.0
        ghosts.append({
            "code": code,
            "name": info.get("FullName") or code,
            "team": info.get("TeamName") or "",
            "color": f1_data.driver_color(session, code),
            "compound": compound,
            "tyreAge": age,
            "s": _enc(sg),
            "d": _enc(dg),
            "realLaps": real,
            # every real pit stop of this driver (lap + tyres fitted) – used for radio strategy hints
            "realPits": _pit_list(dl),
        })
        events += _pit_events(code, dl, t0s, t1s)

    me = next((g for g in ghosts if g["code"] == player), None)
    if me is None or me["s"][0] is None or me["s"][1] is None:
        raise ValueError(f"{player} wasn't running at the start of lap {start_lap}.")

    # the replaced driver's best clean race lap – the player's car is tuned so its ideal lap matches it
    mine = laps.pick_drivers(player)
    try:
        mq = mine.pick_quicklaps()
        mq = mq if not mq.empty else mine
    except Exception:
        mq = mine
    mq = mq[mq["LapTime"].notna()]
    target = None
    if not mq.empty:
        best = mq.loc[mq["LapTime"].idxmin()]
        target = {
            "lap": round(best["LapTime"].total_seconds(), 3),
            "lapNo": int(best["LapNumber"]),
            "compound": str(best["Compound"]) if pd.notna(best["Compound"]) else "MEDIUM",
            "tyreAge": float(best["TyreLife"]) if pd.notna(best["TyreLife"]) else 5.0,
        }

    events += _retirements(session, laps, t0s, t1s)
    events += _race_control(session, t0s, t1s)
    events.sort(key=lambda e: e["t"])

    # which side of the main straight the pit lane is on: lateral offset of cars while pitting
    sides = []
    for e in events:
        if e["type"] == "pit" and e["code"] in raw_d:
            i = int(round(e["t"] / DT))
            dg = raw_d[e["code"]]
            if 0 <= i < len(dg) and not np.isnan(dg[i]) and abs(dg[i]) > 4:
                sides.append(np.sign(dg[i]))
    pit_side = float(np.sign(np.median(sides))) if sides else -1.0

    ci = f1_data.circuit_info(session)
    return {
        "pitSide": pit_side or -1.0,
        "events": events,
        "marshal": _marshal_sectors(ci, pts, s_pts, length) if ci is not None else [],
        "event": f"{session.event['EventName']} {session.event.year} · {session.name}",
        "track": {
            "pts": np.round(pts, 2).tolist(),
            "length": round(length, 2),
            "rotation": float(ci.rotation) if ci is not None else 0.0,
        },
        "dt": DT,
        "n": len(grid),
        "player": player,
        "startLap": start_lap,
        "nLaps": end_lap - start_lap + 1,
        "totalLaps": max_lap,
        "refLap": ref_lap,
        "year": int(session.event.year),
        "target": target,
        "ghosts": ghosts,
        "trackKey": track_key(session.event.get("Location"), session.event.get("EventName")),
    }


# --------------------------------------------------------------------------- race events (for commentary)
def _pit_list(dl: pd.DataFrame) -> list[dict]:
    out = []
    for r in dl.itertuples():
        if pd.notna(r.PitInTime):
            nxt = dl[dl["LapNumber"] == r.LapNumber + 1]
            comp = nxt["Compound"].iloc[0] if not nxt.empty and pd.notna(nxt["Compound"].iloc[0]) else None
            out.append({"lap": int(r.LapNumber), "compound": comp})
    return out


def _pit_events(code: str, dl: pd.DataFrame, t0s: float, t1s: float) -> list[dict]:
    out = []
    for r in dl.itertuples():
        if pd.isna(r.PitInTime):
            continue
        t = r.PitInTime.total_seconds() - t0s
        if not (-2 <= t <= t1s - t0s):
            continue
        nxt = dl[dl["LapNumber"] == r.LapNumber + 1]
        comp = nxt["Compound"].iloc[0] if not nxt.empty and pd.notna(nxt["Compound"].iloc[0]) else None
        out.append({"t": round(t, 1), "type": "pit", "code": code, "lap": int(r.LapNumber),
                    "compound": comp, "from": r.Compound if pd.notna(r.Compound) else None})
    return out


def _retirements(session, laps, t0s: float, t1s: float) -> list[dict]:
    out = []
    res = session.results
    if res is None or res.empty:
        return out
    for r in res.itertuples():
        status = str(getattr(r, "Status", "") or "")
        if status in ("Finished", "Lapped") or status.startswith("+") or not status:
            continue
        dl = laps.pick_drivers(r.Abbreviation)
        if dl.empty or dl["Time"].isna().all():
            continue
        t = dl["Time"].max().total_seconds() - t0s
        if 0 <= t <= t1s - t0s:
            out.append({"t": round(t, 1), "type": "retire", "code": r.Abbreviation, "msg": status})
    return out


def _num(v):
    try:
        return None if v is None or pd.isna(v) else int(float(v))
    except (TypeError, ValueError):
        return None


def _race_control(session, t0s: float, t1s: float) -> list[dict]:
    """Race control messages in the race window. Flags keep their scope: whole track (green, red, SC, VSC,
    chequered), one marshal sector (yellow, double yellow, clear) or one driver (blue, black-and-white).
    Flags already out when the window starts are replayed at t=0 so the game starts in the right state."""
    out, pre = [], {}
    rc = getattr(session, "race_control_messages", None)
    if rc is None or rc.empty or not hasattr(session, "t0_date"):
        return out
    for r in rc.itertuples():
        msg = str(r.Message or "")
        cat = str(getattr(r, "Category", "") or "")
        flag = str(getattr(r, "Flag", "") or "").upper()
        scope = str(getattr(r, "Scope", "") or "")
        sector = _num(getattr(r, "Sector", None))
        ev = None
        if cat == "SafetyCar" or "SAFETY CAR" in msg:
            if "VIRTUAL" in msg and "DEPLOYED" in msg:
                ev = {"kind": "vsc"}
            elif "DEPLOYED" in msg:
                ev = {"kind": "sc"}
            elif "ENDING" in msg or "IN THIS LAP" in msg:
                ev = {"kind": "scend"}
        elif flag in ("YELLOW", "DOUBLE YELLOW", "CLEAR") and scope == "Sector" and sector:
            ev = {"kind": {"YELLOW": "yellow", "DOUBLE YELLOW": "dyellow", "CLEAR": "clear"}[flag], "sector": sector}
        elif flag in ("YELLOW", "DOUBLE YELLOW") and scope == "Track":
            ev = {"kind": "yellow" if flag == "YELLOW" else "dyellow", "sector": 0}   # 0 = whole track
        elif flag == "RED":
            ev = {"kind": "red"}
        elif flag == "GREEN" or "TRACK CLEAR" in msg:
            ev = {"kind": "green"}
        elif flag == "CHEQUERED":
            ev = {"kind": "chequered"}
        elif flag in ("BLUE", "BLACK AND WHITE") and scope == "Driver":
            num = _num(getattr(r, "RacingNumber", None))
            try:
                code = session.get_driver(str(num))["Abbreviation"] if num is not None else None
            except Exception:
                code = None
            ev = {"kind": "blue" if flag == "BLUE" else "bw", "code": code}
        elif any(k in msg for k in ("PENALTY", "UNDER INVESTIGATION", "DRS ENABLED", "DRS DISABLED")):
            ev = {"kind": "info"}
        if ev is None:
            continue
        try:
            t = (pd.Timestamp(r.Time) - pd.Timestamp(session.t0_date)).total_seconds() - t0s
        except Exception:
            continue
        ev.update(t=round(t, 1), type="rc", msg=msg)
        if t < 0:   # remember the latest state of each flag before the window, replay it at the start
            if ev["kind"] in ("yellow", "dyellow", "clear"):
                pre[("sec", ev["sector"])] = ev
            elif ev["kind"] in ("sc", "vsc", "scend", "red", "green"):
                pre["track"] = ev
            continue
        if t <= t1s - t0s:
            out.append(ev)
    for ev in pre.values():
        if ev["kind"] not in ("clear", "scend", "green"):
            out.append(dict(ev, t=0.0, msg=""))
    return out


def _marshal_sectors(ci, pts, s_pts, length) -> list[dict]:
    """Marshal sector starts as distance along our centreline (from the circuit's X/Y, units auto-detected)."""
    try:
        ms = ci.marshal_sectors
        if ms is None or ms.empty:
            return []
        best = None
        for scale in (1.0, 0.1):
            s, d = project(ms["X"].to_numpy(float) * scale, ms["Y"].to_numpy(float) * scale, pts, s_pts, length)
            err = float(np.median(np.abs(d)))
            if best is None or err < best[0]:
                best = (err, s)
        if best[0] > 40:
            return []
        return sorted(({"n": int(n), "s": round(float(s), 1)} for n, s in zip(ms["Number"], best[1])),
                      key=lambda m: m["s"])
    except Exception:
        return []


def _layouts() -> dict:
    if not hasattr(_layouts, "data"):
        _layouts.data = json.loads(LAYOUTS.read_text(encoding="utf-8")) if LAYOUTS.exists() else {}
    return _layouts.data


def find_layout(event_name: str, location: str = "", country: str = "") -> dict | None:
    """The bundled centre-line of an event's circuit (by event name, then location, then country)."""
    data = _layouts()
    aliases, layouts = data.get("aliases", {}), data.get("layouts", {})
    for alias in (location, event_name):   # location first: an event name can move (Spanish GP → Madrid)
        key = aliases.get(str(alias or "").strip().lower())
        if key is not None and str(key) in layouts:
            return layouts[str(key)]
    loc = str(location or "").lower()
    for lay in layouts.values():   # partial names ("Yas Marina" vs "Yas Island")
        names = " ".join(str(lay.get(k) or "") for k in ("name", "location", "meeting")).lower()
        if loc and (loc in names or any(w in names for w in loc.split() if len(w) > 3)):
            return lay
    same = [lay for lay in layouts.values() if str(lay.get("country", "")).lower() == str(country or "").lower()]
    return same[0] if len(same) == 1 else None


def build_solo_payload(year: int, event_name: str, location: str, country: str, n_laps: int,
                       name: str, team: str) -> dict:
    """A free drive on the real circuit when the session has no timing data: no rivals, standing start."""
    lay = find_layout(event_name, location, country)
    if lay is None:
        raise ValueError(f"No track layout bundled for {event_name}.")
    pts = np.asarray(lay["pts"], dtype=float)
    code = "".join(ch for ch in name.upper() if ch.isalpha())[:3] or "YOU"
    me = {
        "code": code, "name": name, "team": team, "color": SOLO_TEAMS.get(team, "#E10600"),
        "compound": "MEDIUM", "tyreAge": 1.0,
        "s": [-80] * 4, "d": [0] * 4,          # 8 m behind the line on the grid (units of 0.1 m)
        "realLaps": {}, "realPits": [],
    }
    ref = float(lay.get("refLap") or 90.0)
    return {
        "solo": True,
        "pitSide": -1.0,
        "events": [],
        "marshal": [],
        "event": f"{event_name} {year} · Free drive",
        "track": {"pts": np.round(pts, 2).tolist(), "length": float(lay["length"]),
                  "rotation": float(lay.get("rotation") or 0.0)},
        "dt": DT, "n": 4, "player": code, "startLap": 1, "nLaps": int(n_laps), "totalLaps": int(n_laps),
        "refLap": ref, "year": int(year),
        # tuned to the fastest real race lap there (from the layout's own race)
        "target": {"lap": ref, "lapNo": 0, "compound": "SOFT", "tyreAge": 3.0},
        "ghosts": [me],
        "trackName": lay.get("name"),
        "trackKey": track_key(lay.get("name"), lay.get("location"), location),
    }


def render_html(payload: dict, show_ghost: bool = True, assists: dict | None = None,
                voice_bank: dict | None = None) -> str:
    payload = dict(payload, showRealGhost=bool(show_ghost),
                   assists=assists or {"abs": False, "tc": True, "stab": True},
                   voiceBank=voice_bank or {}, voiceBase="app/static/voice/")
    # team car models in ./static/cars (served by Streamlit at app/static/cars/) – used for their season
    payload["carModels"] = sorted(p.stem for p in TEAM_MODELS.glob("*.glb")) if TEAM_MODELS.exists() else []
    payload.setdefault("carBase", "app/static/cars/")
    key = payload.get("trackKey")
    if key and (TRACKS / f"{key}.glb").exists() and (TRACKS / f"{key}.surface.json").exists():
        payload["trackModel"] = key
        payload.setdefault("trackBase", "app/static/tracks/")
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    car = base64.b64encode(CAR_MODEL.read_bytes()).decode() if CAR_MODEL.exists() else ""
    eng = base64.b64encode(ENGINE_LOOP.read_bytes()).decode() if ENGINE_LOOP.exists() else ""
    return (HTML_TEMPLATE.read_text(encoding="utf-8").replace("__CAR_GLB__", car).replace("__ENGINE_WAV__", eng)
            .replace("__DATA__", data))
