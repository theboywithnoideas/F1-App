import pandas as pd
import plotly.express as px
import streamlit as st

from src import charts, jolpica, web
from src.theme import F1_RED, team_color

st.title("History & Records")
st.caption("Every World Championship season since 1950.")

t_ch, t_circ, t_season = st.tabs(["🏆 Champions", "🏟 Circuits", "📜 Season browser"])

with t_ch:
    try:
        dc = jolpica.driver_champions()
        cc = jolpica.constructor_champions()
    except Exception as exc:
        st.error(f"Couldn't load champions: {exc}")
        st.stop()
    a, b = st.columns(2)
    with a:
        counts = dc.groupby("driver").size().sort_values(ascending=False).head(15).reset_index(name="Titles")
        st.plotly_chart(charts.bar_simple(counts["driver"], counts["Titles"], F1_RED, "Most drivers' titles",
                                          horizontal=True, text=counts["Titles"], height=520), width="stretch")
    with b:
        cn = cc.groupby(["constructor", "constructorId"]).size().sort_values(ascending=False).head(15) \
            .reset_index(name="Titles")
        st.plotly_chart(charts.bar_simple(cn["constructor"], cn["Titles"],
                                          [team_color(c) for c in cn["constructorId"]], "Most constructors' titles",
                                          horizontal=True, text=cn["Titles"], height=520), width="stretch")
    nat = dc.groupby("nationality").size().reset_index(name="Titles")
    st.plotly_chart(px.pie(nat, names="nationality", values="Titles", hole=.5,
                           title="Drivers' titles by nationality").update_layout(height=420), width="stretch")
    both = dc[["season", "driver", "constructor", "points", "wins"]].merge(
        cc[["season", "constructor"]].rename(columns={"constructor": "Constructors' champion"}), on="season",
        how="left")
    both.columns = ["Season", "Drivers' champion", "Team", "Points", "Wins", "Constructors' champion"]
    st.dataframe(both, hide_index=True, width="stretch", height=520)

with t_circ:
    try:
        circ = jolpica.circuits()
    except Exception as exc:
        st.error(f"Couldn't load circuits: {exc}")
        st.stop()
    fig = px.scatter_geo(circ, lat="lat", lon="lon", hover_name="circuitName",
                         hover_data={"locality": True, "country": True, "lat": False, "lon": False},
                         projection="natural earth")
    fig.update_traces(marker=dict(color=F1_RED, size=7))
    fig.update_geos(showcountries=True, countrycolor="#333", showland=True, landcolor="#1a1c24",
                    showocean=True, oceancolor="#0e1117", bgcolor="rgba(0,0,0,0)")
    fig.update_layout(height=420, margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig, width="stretch")
    names = dict(zip(circ["circuitId"], circ["circuitName"] + " (" + circ["country"] + ")"))
    cid = st.selectbox("Circuit", sorted(names, key=names.get), format_func=names.get,
                       index=sorted(names, key=names.get).index("monza") if "monza" in names else 0)
    row = circ[circ["circuitId"] == cid].iloc[0]
    info = web.wiki_summary(row["url"])
    a, b = st.columns([2, 3])
    with a:
        if info.get("image"):
            st.image(info["image"], width="stretch")
        if info.get("extract"):
            st.caption(info["extract"])
    with b:
        wins = jolpica.circuit_winners(cid)
        if wins.empty:
            st.info("No races recorded.")
        else:
            m = st.columns(3)
            m[0].metric("Grands Prix held", len(wins))
            m[1].metric("First race", int(wins["season"].min()))
            top = wins.groupby("driver").size().sort_values(ascending=False)
            m[2].metric("Most wins", top.index[0], f"{top.iloc[0]} wins", delta_color="off")
            st.plotly_chart(charts.bar_simple(top.head(10).index, top.head(10).values, F1_RED,
                                              "Most successful drivers here", horizontal=True,
                                              text=top.head(10).values, height=360), width="stretch")
            st.dataframe(wins[["season", "raceName", "driver", "constructor", "grid", "time"]]
                         .sort_values("season", ascending=False), hide_index=True, width="stretch")

with t_season:
    yrs = jolpica.seasons()
    y = st.selectbox("Season", yrs, index=yrs.index(1988) if 1988 in yrs else 0)
    res = jolpica.season_results(y)
    if res.empty:
        st.info("No results.")
    else:
        winners = res[res["position"] == 1][["round", "raceName", "driver", "constructor", "grid", "laps",
                                             "time"]]
        ds = jolpica.driver_standings(y)
        a, b = st.columns([3, 2])
        a.markdown("**Race winners**")
        a.dataframe(winners, hide_index=True, width="stretch", height=480)
        b.markdown("**Final drivers' standings**")
        b.dataframe(ds[["position", "driver", "constructor", "points", "wins"]], hide_index=True,
                    width="stretch", height=480)
        wc = winners.groupby("driver").size().sort_values(ascending=False)
        st.plotly_chart(charts.bar_simple(wc.index, wc.values, F1_RED, f"Wins in {y}", text=wc.values,
                                          height=360), width="stretch")
