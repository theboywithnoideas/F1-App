"""Builds static/tracks/layouts.json: the centre-line of every circuit OpenF1 has a race at (2023 on).

Race Mode uses it when a session has no timing data yet: you can still drive that circuit on your own.
Each layout is the fastest race lap's GPS trace, resampled every 5 m and smoothed, like
src/race_mode.centerline(). Run it again after new circuits join the calendar:

    python scripts/build_track_layouts.py
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "static" / "tracks" / "layouts.json"
API = "https://api.openf1.org/v1/"
STEP = 5.0


def get(path, **params):
    url = API + path + ("?" + urllib.parse.urlencode(params, safe="<>=:") if params else "")
    for attempt in range(8):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "F1-Dashboard-layouts"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            if e.code == 429 or e.code >= 500:
                time.sleep(2 + attempt * 2)
                continue
            raise
        except Exception:
            time.sleep(2 + attempt)
    raise RuntimeError("OpenF1 unavailable: " + url)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def smooth(col, k):
    n = len(col)
    h = k // 2
    return [sum(col[(i + o) % n] for o in range(-h, h + 1)) / (2 * h + 1) for i in range(n)]


def layout_for(session_key):
    laps = [l for l in get("laps", session_key=session_key)
            if l.get("lap_duration") and l.get("date_start") and not l.get("is_pit_out_lap") and l["lap_number"] > 1]
    for best in sorted(laps, key=lambda l: l["lap_duration"])[:6]:   # fastest laps first; skip ones with GPS gaps
        lay = _lap_layout(session_key, best)
        if lay:
            return lay
    return None


def _lap_layout(session_key, best):
    t0 = ts(best["date_start"])
    t1 = t0 + timedelta(seconds=best["lap_duration"])
    loc = get("location", session_key=session_key, driver_number=best["driver_number"],
              **{"date>": t0.isoformat()[:23], "date<": t1.isoformat()[:23]})
    raw = [(p["x"] / 10, p["y"] / 10, p["z"] / 10) for p in loc if p["x"] or p["y"]]
    if len(raw) < 50:
        return None
    gap = math.hypot(raw[0][0] - raw[-1][0], raw[0][1] - raw[-1][1])
    if gap > 150:   # trace doesn't close: GPS dropouts on this lap
        return None
    clean = [raw[0]]
    for p in raw[1:]:
        if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 0.05:
            clean.append(p)
    dist = [0.0]
    for a, b in zip(clean, clean[1:]):
        dist.append(dist[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    length = dist[-1] + math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1])
    n = int(length // STEP)
    dd = dist + [length]
    cols = [[p[k] for p in clean] + [clean[0][k]] for k in range(3)]
    pts, j = [], 0
    for i in range(n):
        s = i * length / n
        while j < len(dd) - 2 and dd[j + 1] < s:
            j += 1
        f = (s - dd[j]) / ((dd[j + 1] - dd[j]) or 1)
        pts.append([cols[k][j] + (cols[k][j + 1] - cols[k][j]) * f for k in range(3)])
    xs, ys, zs = smooth([p[0] for p in pts], 3), smooth([p[1] for p in pts], 3), smooth([p[2] for p in pts], 9)
    zmin = min(zs)
    return {"pts": [[round(x, 1), round(y, 1), round(z - zmin, 1)] for x, y, z in zip(xs, ys, zs)],
            "length": round(length, 1), "refLap": best["lap_duration"]}


def rotation(year, circuit_key):
    try:
        from fastf1.mvapi import get_circuit_info
        ci = get_circuit_info(year=year, circuit_key=circuit_key)
        return float(ci.rotation) if ci is not None else 0.0
    except Exception:
        return 0.0


def main():
    now = datetime.now().astimezone()
    latest = {}   # circuit_key -> newest race session with data
    every = {}    # circuit_key -> all its race sessions, newest first (fallbacks)
    names = {}    # alias -> circuit_key
    for year in range(2023, now.year + 1):
        meetings = {m["meeting_key"]: m for m in get("meetings", year=year)}
        for s in get("sessions", year=year, session_name="Race"):
            if ts(s["date_end"]) > now - timedelta(hours=3) or s.get("is_cancelled"):
                continue
            ck = s["circuit_key"]
            m = meetings.get(s["meeting_key"], {})
            for alias in (m.get("meeting_name"), s.get("location"), s.get("circuit_short_name"),
                          m.get("meeting_official_name")):
                if alias:
                    names[alias.lower()] = ck
            every.setdefault(ck, []).append(s)
            if ck not in latest or s["date_start"] > latest[ck]["date_start"]:
                latest[ck] = dict(s, meeting_name=m.get("meeting_name"))
    layouts = {}
    for ck, s in sorted(latest.items()):
        lay = None
        for attempt in sorted(every[ck], key=lambda x: x["date_start"], reverse=True):
            lay = layout_for(attempt["session_key"])
            if lay:
                break
        if not lay:
            print("no layout for", ck, s.get("circuit_short_name"), file=sys.stderr)
            continue
        lay.update(name=s.get("circuit_short_name"), meeting=s.get("meeting_name"), country=s.get("country_name"),
                   location=s.get("location"), year=s["year"], rotation=rotation(s["year"], ck))
        layouts[str(ck)] = lay
        print(f"{ck:4d} {s.get('circuit_short_name'):28s} {lay['length']:7.0f} m  {len(lay['pts'])} pts", flush=True)
        time.sleep(0.5)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"aliases": names, "layouts": layouts}, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT, round(OUT.stat().st_size / 1e3), "kB")


if __name__ == "__main__":
    main()
