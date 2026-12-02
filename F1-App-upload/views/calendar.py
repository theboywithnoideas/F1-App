import datetime as dt

import pandas as pd
import streamlit as st

from src import charts, jolpica, web
from src.theme import F1_RED, MUTED
from src.ui import local_time, tz_picker, year_select

tz = tz_picker()
year = year_select("Season", min_year=1950, key="cal_year")

st.title(f"{year} Calendar")

try:
    sched = jolpica.schedule(year)
except Exception as exc:
    st.error(f"Couldn't load calendar: {exc}")
    st.stop()
if sched.empty:
    st.info("No calendar published for this season yet.")
    st.stop()

now = pd.Timestamp.now(tz="UTC")
upcoming = sched[sched["Race"] + pd.Timedelta(hours=3) >= now]
next_round = int(upcoming.iloc[0]["round"]) if not upcoming.empty else None

st.plotly_chart(charts.circuit_globe(sched, next_round), width="stretch")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Races", len(sched))
m2.metric("Sprint weekends", int(sched.get("isSprint", pd.Series(dtype=bool)).sum()))
m3.metric("Countries", sched["country"].nunique())
m4.metric("Completed", len(sched) - len(upcoming))

# ---------------------------------------------------------------- export to calendar app
def to_ics(df: pd.DataFrame) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//F1 Arcade Dashboard//EN"]
    sess = ["Practice 1", "Practice 2", "Practice 3", "Sprint Qualifying", "Sprint Shootout", "Sprint",
            "Qualifying", "Race"]
    for _, r in df.iterrows():
        for s in sess:
            if s in r and pd.notna(r[s]):
                start = r[s]
                end = start + pd.Timedelta(hours=2 if s == "Race" else 1)
                lines += [
                    "BEGIN:VEVENT",
                    f"UID:{year}-{r['round']}-{s.replace(' ', '')}@f1-arcade",
                    f"DTSTAMP:{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}",
                    f"DTSTART:{start:%Y%m%dT%H%M%SZ}",
                    f"DTEND:{end:%Y%m%dT%H%M%SZ}",
                    f"SUMMARY:F1 {r['raceName']} – {s}",
                    f"LOCATION:{r['circuitName']}\\, {r['locality']}\\, {r['country']}",
                    "END:VEVENT",
                ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


st.download_button("📆 Add every session to my calendar (.ics)", to_ics(sched), file_name=f"f1_{year}.ics",
                   mime="text/calendar")

# ---------------------------------------------------------------- race cards
st.subheader("Rounds")
show = st.radio("Show", ["All", "Upcoming", "Completed"], horizontal=True, label_visibility="collapsed")
df = sched if show == "All" else (upcoming if show == "Upcoming" else sched[~sched.index.isin(upcoming.index)])

winners = pd.DataFrame()
if show != "Upcoming":
    try:
        res = jolpica.season_results(year)
        winners = res[res["position"] == 1].set_index("round") if not res.empty else pd.DataFrame()
    except Exception:
        pass

for _, r in df.iterrows():
    is_next = r["round"] == next_round
    title = f"{'🔴 NEXT · ' if is_next else ''}R{r['round']} · {r['raceName']} — {local_time(r['Race'], tz)}"
    if not winners.empty and r["round"] in winners.index:
        w = winners.loc[r["round"]]
        title += f"  ·  🏆 {w['driver']} ({w['constructor']})"
    with st.expander(title, expanded=bool(is_next)):
        a, b = st.columns([2, 3])
        with a:
            st.markdown(f"**{r['circuitName']}**  \n{r['locality']}, {r['country']}")
            sess = [c for c in ["Practice 1", "Practice 2", "Practice 3", "Sprint Qualifying", "Sprint Shootout",
                                "Sprint", "Qualifying", "Race"] if c in r and pd.notna(r[c])]
            st.dataframe(pd.DataFrame({"Session": sess, "Start": [local_time(r[c], tz) for c in sess]}),
                         hide_index=True, width="stretch")
            if r.get("url"):
                st.markdown(f"[Race on Wikipedia]({r['url']})")
        with b:
            info = web.wiki_summary(r.get("circuitUrl"))
            if info.get("image"):
                st.image(info["image"], width="stretch")
            if info.get("extract"):
                st.caption(info["extract"][:600] + ("…" if len(info["extract"]) > 600 else ""))
            days_to = (r["Race"] - now).days
            if 0 <= days_to <= 15:
                fc = web.forecast(r["lat"], r["lon"])
                race_day = r["Race"].date()
                wk = fc[(fc["date"] >= race_day - dt.timedelta(days=2)) & (fc["date"] <= race_day)] if not fc.empty \
                    else fc
                if not wk.empty:
                    st.markdown("**Forecast**")
                    for _, d in wk.iterrows():
                        st.markdown(
                            f"{d['icon']} **{pd.Timestamp(d['date']).strftime('%a %d %b')}** — {d['desc']}, "
                            f"{d['temperature_2m_max']:.0f}°/{d['temperature_2m_min']:.0f}°C, "
                            f"<span style='color:{F1_RED if d['precipitation_probability_max'] > 40 else MUTED}'>"
                            f"{d['precipitation_probability_max']:.0f}% rain</span>, "
                            f"wind {d['wind_speed_10m_max']:.0f} km/h", unsafe_allow_html=True)
