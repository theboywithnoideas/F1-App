import datetime as dt

import pandas as pd
import streamlit as st

from src import jolpica, web
from src.theme import F1_RED, MUTED, card, team_color
from src.ui import countdown, local_time, tz_picker

tz = tz_picker()

st.title("F1 Arcade Dashboard")

try:
    sched = jolpica.schedule("current")
except Exception as exc:
    st.error(f"Couldn't reach the F1 data API: {exc}")
    st.stop()

now = pd.Timestamp.now(tz="UTC")
season = int(sched["season"].iloc[0]) if not sched.empty else now.year
upcoming = sched[sched["Race"] + pd.Timedelta(hours=3) >= now]
done = sched[sched["Race"] + pd.Timedelta(hours=3) < now]

# ---------------------------------------------------------------- next race hero
c1, c2 = st.columns([3, 2])
with c1:
    if not upcoming.empty:
        nxt = upcoming.iloc[0]
        sess_cols = [c for c in ["Practice 1", "Practice 2", "Practice 3", "Sprint Qualifying", "Sprint Shootout",
                                 "Sprint", "Qualifying", "Race"] if c in nxt and pd.notna(nxt[c])]
        next_sess = next(((c, nxt[c]) for c in sess_cols if nxt[c] + pd.Timedelta(hours=2) >= now),
                         ("Race", nxt["Race"]))
        st.markdown(
            card(f"Next up · Round {nxt['round']} of {len(sched)}",
                 f"{nxt['raceName']}",
                 f"{nxt['circuitName']} — {nxt['locality']}, {nxt['country']}"),
            unsafe_allow_html=True,
        )
        m1, m2, m3 = st.columns(3)
        m1.metric(f"⏱ {next_sess[0]} in", countdown(next_sess[1]))
        m2.metric("🏁 Race start", local_time(nxt["Race"], tz))
        m3.metric("Format", "Sprint weekend" if nxt.get("isSprint") else "Standard")
        with st.expander("Weekend schedule", expanded=True):
            st.dataframe(
                pd.DataFrame({"Session": sess_cols, "Start": [local_time(nxt[c], tz) for c in sess_cols]}),
                hide_index=True, width="stretch",
            )
        fc = web.forecast(nxt["lat"], nxt["lon"])
        if not fc.empty:
            race_day = nxt["Race"].date()
            wk = fc[(fc["date"] >= race_day - dt.timedelta(days=2)) & (fc["date"] <= race_day)]
            if not wk.empty:
                st.markdown("**Weekend forecast** (Open-Meteo)")
                cols = st.columns(len(wk))
                for col, (_, d) in zip(cols, wk.iterrows()):
                    col.metric(f"{d['icon']} {pd.Timestamp(d['date']).strftime('%a %d')}",
                               f"{d['temperature_2m_max']:.0f}° / {d['temperature_2m_min']:.0f}°",
                               f"{d['precipitation_probability_max']:.0f}% rain", delta_color="off")
            else:
                st.caption("Forecast becomes available ~16 days before the race.")
    else:
        st.markdown(card(f"{season} season", "Season complete 🏆", "See you next year!"),
                    unsafe_allow_html=True)

with c2:
    progress = len(done) / max(len(sched), 1)
    st.markdown(f"**{season} season progress** — {len(done)}/{len(sched)} races")
    st.progress(progress)
    try:
        ds = jolpica.driver_standings("current")
        cs = jolpica.constructor_standings("current")
    except Exception:
        ds = cs = pd.DataFrame()
    if not ds.empty:
        leader = ds.iloc[0]
        gap = leader["points"] - ds.iloc[1]["points"] if len(ds) > 1 else 0
        remaining = len(upcoming)
        max_left = remaining * 25 + upcoming.get("isSprint", pd.Series(dtype=bool)).sum() * 8
        st.markdown(card("Championship leader", f"{leader['driver']}",
                         f"{leader['points']:.0f} pts · +{gap:.0f} over P2 · {max_left:.0f} pts still available",
                         accent=team_color(leader["constructorId"])), unsafe_allow_html=True)
        if remaining == 0 or gap > max_left:
            st.success(f"🏆 {leader['driver']} is the {season} World Champion!")
        tab1, tab2 = st.tabs(["Drivers", "Constructors"])
        with tab1:
            for _, r in ds.head(10).iterrows():
                st.markdown(
                    f"<span class='teamstripe' style='background:{team_color(r['constructorId'])}'></span>"
                    f"**{r['position']}. {r['driver']}** <span style='color:{MUTED}'>{r['constructor']}</span>"
                    f"<span style='float:right'><b>{r['points']:.0f}</b></span>", unsafe_allow_html=True)
        with tab2:
            for _, r in cs.head(11).iterrows():
                st.markdown(
                    f"<span class='teamstripe' style='background:{team_color(r['constructorId'])}'></span>"
                    f"**{r['position']}. {r['constructor']}**"
                    f"<span style='float:right'><b>{r['points']:.0f}</b></span>", unsafe_allow_html=True)

# ---------------------------------------------------------------- last race podium
st.divider()
if not done.empty:
    last = done.iloc[-1]
    try:
        res = jolpica.race_results(int(last["season"]), int(last["round"]))
    except Exception:
        res = pd.DataFrame()
    if not res.empty:
        st.subheader(f"Last race · {last['raceName']}")
        top3 = res.sort_values("position").head(3)
        order = [1, 0, 2] if len(top3) == 3 else range(len(top3))
        cols = st.columns(3)
        medals = ["🥇", "🥈", "🥉"]
        for col, i in zip(cols, order):
            r = top3.iloc[i]
            col.markdown(
                f"<div class='podium' style='border-top:4px solid {team_color(r['constructorId'])};"
                f"margin-top:{[0, 24, 40][i]}px'>"
                f"<div class='pos'>{medals[i]}</div><div class='name'>{r['driver']}</div>"
                f"<div class='team'>{r['constructor']}</div>"
                f"<div style='color:{MUTED};font-size:.85rem'>"
                f"{r['time'] if isinstance(r['time'], str) else r['status']}</div></div>",
                unsafe_allow_html=True)
        fl = res[res["fastestLapRank"] == 1]
        cols = st.columns(3)
        if not fl.empty:
            cols[0].metric("⚡ Fastest lap", fl.iloc[0]["driver"], fl.iloc[0]["fastestLapTime"], delta_color="off")
        gained = res.dropna(subset=["grid", "position"]).assign(g=lambda d: d["grid"].replace(0, 20) - d["position"])
        if not gained.empty:
            best = gained.sort_values("g", ascending=False).iloc[0]
            cols[1].metric("📈 Biggest climber", best["driver"], f"+{int(best['g'])} places")
        dnf = res[~res["status"].fillna("").str.contains("Finished|Lap", regex=True)]
        cols[2].metric("💥 Retirements", len(dnf))

# ---------------------------------------------------------------- headlines
st.divider()
st.subheader("📰 Latest headlines")
items = web.news()
if items.empty:
    st.caption("News feeds unavailable right now.")
else:
    cols = st.columns(2)
    for i, (_, n) in enumerate(items.head(8).iterrows()):
        when = n["published"].tz_convert(tz).strftime("%d %b %H:%M") if pd.notna(n["published"]) else ""
        cols[i % 2].markdown(
            f"<div class='news f1-card'><a href='{n['link']}' target='_blank'>{n['title']}</a>"
            f"<div class='meta'>{n['source']} · {when}</div></div>", unsafe_allow_html=True)
    st.page_link("views/news.py", label="More news →", icon="📰")

st.caption(f"<span style='color:{F1_RED}'>●</span> Data refreshes automatically (hourly for standings).",
           unsafe_allow_html=True)
