"""Rebuild src/static/champions.json from the Jolpica API.

Jolpica only serves standings per season, so the app ships this snapshot and
fetches any newer finished seasons on the fly. Run:  python scripts/build_champions.py
"""
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

BASE = "https://api.jolpi.ca/ergast/f1"
OUT = Path(__file__).resolve().parent.parent / "src" / "static" / "champions.json"


def get(path):
    for attempt in range(5):
        try:
            req = urllib.request.Request(f"{BASE}/{path}.json", headers={"User-Agent": "F1-Dashboard/2.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())["MRData"]
        except Exception:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(path)


def main():
    drivers, constructors = [], []
    for year in range(1950, dt.date.today().year):
        d = get(f"{year}/driverStandings")["StandingsTable"]["StandingsLists"]
        if d:
            s = d[0]["DriverStandings"][0]
            team = s["Constructors"][-1] if s.get("Constructors") else {}
            drivers.append({
                "season": year, "driverId": s["Driver"]["driverId"],
                "driver": f"{s['Driver']['givenName']} {s['Driver']['familyName']}",
                "nationality": s["Driver"].get("nationality"), "constructor": team.get("name"),
                "constructorId": team.get("constructorId"), "points": float(s["points"]), "wins": int(s["wins"]),
            })
        time.sleep(0.3)
        if year >= 1958:
            c = get(f"{year}/constructorStandings")["StandingsTable"]["StandingsLists"]
            if c:
                s = c[0]["ConstructorStandings"][0]
                constructors.append({
                    "season": year, "constructor": s["Constructor"]["name"],
                    "constructorId": s["Constructor"]["constructorId"],
                    "nationality": s["Constructor"].get("nationality"), "points": float(s["points"]),
                    "wins": int(s["wins"]),
                })
            time.sleep(0.3)
        print(year, drivers[-1]["driver"] if drivers else "")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"drivers": drivers, "constructors": constructors}, indent=1), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
