import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import jolpica, web
from src.theme import F1_RED, MUTED, team_color
from src.ui import year_select

year = year_select("Season", min_year=1950, key="drv_year")
st.title("Driver Profiles")

try:
    drivers = jolpica.season_drivers(year)
except Exception as exc:
    st.error(f"Couldn't load drivers: {exc}")
    st.stop()
if drivers.empty:
    st.info("No drivers listed for this season yet.")
    st.stop()

try:
    ds = jolpica.driver_standings(year)
except Exception:
    ds = pd.DataFrame()
if not ds.empty:
    drivers = drivers.merge(ds[["driverId", "position", "constructor", "constructorId"]], on="driverId", how="left")
    drivers = drivers.sort_values("position", na_position="last")

ids = drivers["driverId"].tolist()
label = dict(zip(drivers["driverId"], drivers["driver"]))
stored = st.session_state.get("_keep_driver")
did = st.selectbox("Driver", ids, index=ids.index(stored) if stored in ids else 0, format_func=label.get)
st.session_state["_keep_driver"] = did
d = drivers[drivers["driverId"] == did].iloc[0]
accent = team_color(d.get("constructorId"))

# ---------------------------------------------------------------- bio
info = web.wiki_summary(d.get("url"))
a, b = st.columns([1, 3])
with a:
    if info.get("image"):
        st.image(info["image"], width="stretch")
with b:
    num = f"#{d['number']} · " if pd.notna(d.get("number")) else ""
    st.markdown(f"<h2 style='margin-bottom:0;border-left:6px solid {accent};padding-left:10px'>{d['driver']}</h2>"
                f"<div style='color:{MUTED}'>{num}{d.get('nationality', '')}"
                f"{' · ' + str(d['constructor']) if pd.notna(d.get('constructor')) else ''}"
                f"{' · born ' + d['dob'] if d.get('dob') else ''}</div>", unsafe_allow_html=True)
    if info.get("extract"):
        st.write(info["extract"])
        st.caption(f"[Wikipedia]({info.get('url')})")

# ---------------------------------------------------------------- career stats
with st.spinner("Crunching career stats…"):
    try:
        career = jolpica.driver_career(did)
        seasons_df = jolpica.driver_standings_for(did)
    except Exception as exc:
        st.error(f"Couldn't load career data: {exc}")
        st.stop()

if career.empty:
    st.info("No race results yet.")
    st.stop()

starts = len(career)
wins = int((career["position"] == 1).sum())
podiums = int((career["position"] <= 3).sum())
poles = int((career["grid"] == 1).sum())
fl = int((career["fastestLapRank"] == 1).sum())
pts = career["points"].sum()
titles = int((seasons_df["position"] == 1).sum()) if not seasons_df.empty else 0
dnf = int((~career["status"].fillna("").str.contains("Finished|Lap", regex=True)).sum())

m = st.columns(8)
for col, (k, v) in zip(m, [("Titles", titles), ("Starts", starts), ("Wins", wins), ("Podiums", podiums),
                           ("Poles", poles), ("Fastest laps", fl), ("Points", f"{pts:.0f}"), ("DNFs", dnf)]):
    col.metric(k, v)
m = st.columns(4)
m[0].metric("Win rate", f"{wins / starts:.1%}")
m[1].metric("Podium rate", f"{podiums / starts:.1%}")
fin = career["position"].dropna()
m[2].metric("Avg finish", f"{fin.mean():.1f}")
m[3].metric("Seasons", career["season"].nunique())

t1, t2, t3, t4 = st.tabs(["📈 Career", f"🗓 {year} season", "🏟 By circuit", "📋 All results"])

with t1:
    if not seasons_df.empty:
        fig = go.Figure(go.Bar(x=seasons_df["season"], y=seasons_df["points"],
                               marker_color=[team_color(c) for c in seasons_df["constructorId"]],
                               text=[f"P{p}" for p in seasons_df["position"]], textposition="outside",
                               customdata=seasons_df["constructor"],
                               hovertemplate="%{x} · %{customdata}<br>%{y:.0f} pts · %{text}<extra></extra>"))
        fig.update_layout(title="Points & championship position by season", height=400)
        st.plotly_chart(fig, width="stretch")
    per = career.groupby("season").agg(Wins=("position", lambda s: (s == 1).sum()),
                                       Podiums=("position", lambda s: (s <= 3).sum()),
                                       Races=("round", "count")).reset_index()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=per["season"], y=per["Podiums"], name="Podiums", marker_color="#666"))
    fig.add_trace(go.Bar(x=per["season"], y=per["Wins"], name="Wins", marker_color=F1_RED))
    fig.update_layout(barmode="overlay", title="Wins & podiums per season", height=340)
    st.plotly_chart(fig, width="stretch")

with t2:
    s = career[career["season"] == year].sort_values("round")
    if s.empty:
        st.info(f"No {year} results.")
    else:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=s["raceName"].str.replace(" Grand Prix", ""), y=s["grid"], name="Grid",
                                 mode="markers", marker=dict(symbol="line-ew-open", size=16, color=MUTED)))
        fig.add_trace(go.Scatter(x=s["raceName"].str.replace(" Grand Prix", ""), y=s["position"], name="Finish",
                                 mode="lines+markers", line=dict(color=accent, width=2), marker=dict(size=9)))
        fig.update_yaxes(autorange="reversed", title="Position", dtick=2)
        fig.update_layout(title=f"{year}: grid vs finish", height=420)
        fig.update_xaxes(tickangle=-45)
        st.plotly_chart(fig, width="stretch")
        st.dataframe(s[["round", "raceName", "constructor", "grid", "position", "points", "status"]],
                     hide_index=True, width="stretch")

with t3:
    byc = career.groupby("circuitId").agg(Races=("round", "count"), Wins=("position", lambda s: (s == 1).sum()),
                                          Podiums=("position", lambda s: (s <= 3).sum()),
                                          BestFinish=("position", "min"), AvgFinish=("position", "mean"),
                                          Points=("points", "sum")).reset_index()
    try:
        names = jolpica.circuits().set_index("circuitId")["circuitName"]
        byc["Circuit"] = byc["circuitId"].map(names)
    except Exception:
        byc["Circuit"] = byc["circuitId"]
    st.dataframe(byc.drop(columns="circuitId").sort_values(["Wins", "Podiums"], ascending=False).round(1),
                 hide_index=True, width="stretch")

with t4:
    st.dataframe(career[["season", "round", "raceName", "constructor", "grid", "position", "points", "status",
                         "fastestLapTime"]].sort_values(["season", "round"], ascending=False),
                 hide_index=True, width="stretch", height=520)
    st.download_button("⬇ Download CSV", career.to_csv(index=False), f"{did}_career.csv", "text/csv")
