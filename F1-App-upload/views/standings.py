import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import charts, jolpica
from src.theme import team_color
from src.ui import year_select

year = year_select("Season", min_year=1950, key="std_year")
st.title(f"{year} Championship")

try:
    ds = jolpica.driver_standings(year)
    cs = jolpica.constructor_standings(year) if year >= 1958 else pd.DataFrame()
except Exception as exc:
    st.error(f"Couldn't load standings: {exc}")
    st.stop()
if ds.empty:
    st.info("No standings yet for this season.")
    st.stop()

rnd = int(ds["round"].iloc[0])
st.caption(f"After round {rnd}")

t_drv, t_con, t_prog, t_grid, t_h2h, t_sim = st.tabs(
    ["👤 Drivers", "🏭 Constructors", "📈 Progression", "🟨 Results grid", "⚔️ Teammate battles",
     "🧮 Title calculator"])

with t_drv:
    leader = ds["points"].max()
    view = ds.assign(Gap=(leader - ds["points"]).map(lambda g: "—" if g == 0 else f"-{g:.0f}"))
    view = view[["position", "driver", "code", "constructor", "points", "wins", "Gap", "nationality"]]
    view.columns = ["Pos", "Driver", "Code", "Team", "Points", "Wins", "Gap", "Nationality"]
    colors = list(ds["constructorId"].map(team_color))
    st.dataframe(view.style.apply(lambda c: [f"border-left: 6px solid {x}" for x in colors], subset=["Driver"]),
                 hide_index=True, width="stretch", height=min(36 * (len(view) + 1), 900))
    st.plotly_chart(charts.bar_ranked(ds.head(20), "points", "driver",
                                      lambda d: list(d["constructorId"].map(team_color)), "Points",
                                      fmt="{:.0f}"), width="stretch")

with t_con:
    if cs.empty:
        st.info("The Constructors' Championship started in 1958.")
    else:
        view = cs[["position", "constructor", "points", "wins", "nationality"]]
        view.columns = ["Pos", "Team", "Points", "Wins", "Nationality"]
        st.dataframe(view, hide_index=True, width="stretch")
        st.plotly_chart(charts.bar_ranked(cs, "points", "constructor",
                                          lambda d: list(d["constructorId"].map(team_color)), "Points",
                                          fmt="{:.0f}"), width="stretch")

with t_prog:
    try:
        prog = jolpica.points_progression(year)
    except Exception:
        prog = pd.DataFrame()
    if prog.empty:
        st.info("No results yet.")
    else:
        top = st.slider("Drivers shown", 2, min(25, prog["driverId"].nunique()), min(10, prog["driverId"].nunique()))
        st.plotly_chart(charts.points_progression(prog, top), width="stretch")
        cp = jolpica.constructor_progression(year)
        if not cp.empty:
            st.plotly_chart(charts.constructor_progression(cp), width="stretch")
        # race-by-race points table
        piv = prog.pivot_table(index="code", columns="round", values="points", aggfunc="sum")
        piv["Total"] = piv.sum(axis=1)
        st.markdown("**Points scored per round (incl. sprints)**")
        st.dataframe(piv.sort_values("Total", ascending=False).astype(int), width="stretch")

with t_grid:
    res = jolpica.season_results(year)
    if res.empty:
        st.info("No results yet.")
    else:
        order = [c for c in ds["code"] if c in set(res["code"])]
        st.plotly_chart(charts.results_heatmap(res, order), width="stretch")

with t_h2h:
    res = jolpica.season_results(year)
    try:
        q = jolpica.season_qualifying(year) if year >= 2003 else pd.DataFrame()
    except Exception:
        q = pd.DataFrame()
    if res.empty:
        st.info("No results yet.")
    else:
        rows = []
        for cid, team in res.groupby("constructorId"):
            drivers = team.groupby("driverId").size().sort_values(ascending=False).index[:2].tolist()
            if len(drivers) < 2:
                continue
            a, b = drivers
            ra = team[team["driverId"] == a].drop_duplicates("round").set_index("round")
            rb = team[team["driverId"] == b].drop_duplicates("round").set_index("round")
            common = ra.index.intersection(rb.index)
            pa = ra.loc[common, "position"].fillna(99)
            pb = rb.loc[common, "position"].fillna(99)
            race_a = int((pa < pb).sum())
            row = {"Team": team["constructor"].iloc[0], "cid": cid,
                   "A": ra["driver"].iloc[0], "B": rb["driver"].iloc[0],
                   "Race A": race_a, "Race B": len(common) - race_a,
                   "Pts A": ra["points"].sum(), "Pts B": rb["points"].sum()}
            if not q.empty:
                qa = q[(q["driverId"] == a)].set_index("round")["position"]
                qb = q[(q["driverId"] == b)].set_index("round")["position"]
                qc = qa.index.intersection(qb.index)
                row["Quali A"] = int((qa.loc[qc] < qb.loc[qc]).sum())
                row["Quali B"] = len(qc) - row["Quali A"]
            rows.append(row)
        for r in sorted(rows, key=lambda r: -(r["Pts A"] + r["Pts B"])):
            col = team_color(r["cid"])
            st.markdown(f"<span class='teamstripe' style='background:{col}'></span>**{r['Team']}**",
                        unsafe_allow_html=True)
            cats = [("Race finishes", "Race A", "Race B"), ("Points", "Pts A", "Pts B")]
            if "Quali A" in r:
                cats.insert(0, ("Qualifying", "Quali A", "Quali B"))
            fig = go.Figure()
            for label, ka, kb in cats:
                tot = max(r[ka] + r[kb], 1)
                fig.add_trace(go.Bar(y=[label], x=[-r[ka] / tot * 100], orientation="h", marker_color=col,
                                     text=[f"{r[ka]:.0f}"], textposition="inside", showlegend=False,
                                     hoverinfo="skip"))
                fig.add_trace(go.Bar(y=[label], x=[r[kb] / tot * 100], orientation="h",
                                     marker_color="#555", text=[f"{r[kb]:.0f}"], textposition="inside",
                                     showlegend=False, hoverinfo="skip"))
            fig.update_layout(barmode="relative", height=60 + 40 * len(cats), margin=dict(l=10, r=10, t=30, b=10),
                              title=dict(text=f"{r['A']}  ◀  vs  ▶  {r['B']}", font=dict(size=13)),
                              xaxis=dict(visible=False, range=[-100, 100]))
            st.plotly_chart(fig, width="stretch")

with t_sim:
    st.markdown("Who can still win the title? Assumes a maximum of 25 pts per race and 8 per sprint "
                "(fastest-lap point dropped from 2025).")
    try:
        cal = jolpica.schedule(year)
    except Exception:
        cal = pd.DataFrame()
    remaining = cal[cal["round"] > rnd] if not cal.empty else pd.DataFrame()
    n_races = len(remaining)
    n_sprints = int(remaining.get("isSprint", pd.Series(dtype=bool)).sum()) if n_races else 0
    c = st.columns(3)
    c[0].metric("Races left", n_races)
    c[1].metric("Sprints left", n_sprints)
    max_left = n_races * 25 + n_sprints * 8
    c[2].metric("Max points available", max_left)
    leader_pts = ds["points"].max()
    alive = ds.assign(max_possible=ds["points"] + max_left)
    alive = alive[alive["max_possible"] >= leader_pts]
    if n_races == 0:
        st.success(f"🏆 {ds.iloc[0]['driver']} won the {year} championship with {leader_pts:.0f} points.")
    else:
        st.markdown(f"**{len(alive)} driver(s) can still mathematically win:**")
        for _, r in alive.iterrows():
            need = leader_pts - r["points"]
            st.markdown(f"- **{r['driver']}** — {r['points']:.0f} pts, max possible {r['max_possible']:.0f}"
                        + ("" if need == 0 else f" (needs to outscore the leader by {need:.0f}+)"))
        a, b = st.columns(2)
        p1 = a.selectbox("Contender", ds["driver"].head(6), index=0)
        p2 = b.selectbox("Rival", ds["driver"].head(6), index=1 if len(ds) > 1 else 0)
        avg = st.slider(f"Average points per weekend for {p1}", 0, 33, 18)
        pts1 = ds.set_index("driver").loc[p1, "points"] + avg * n_races
        pts2 = ds.set_index("driver").loc[p2, "points"]
        need = (pts1 - pts2) / max(n_races, 1)
        st.info(f"If {p1} averages {avg} pts, they finish on **{pts1:.0f}**. {p2} would need "
                f"**{max(need, 0):.1f} pts per weekend** to match.")
