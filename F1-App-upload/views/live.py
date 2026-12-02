"""Live timing powered by OpenF1 – works for the live session and any session since 2023."""
import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import openf1
from src.f1_data import fmt_laptime
from src.theme import COMPOUND_COLORS, MUTED, ensure_hash

st.title("Live Timing")

# ---------------------------------------------------------------- session choice
mode = st.sidebar.radio("Session", ["Latest / live", "Pick a past session"])
try:
    if mode == "Latest / live":
        sess = openf1.latest_session()
    else:
        year = st.sidebar.selectbox("Year", list(range(dt.date.today().year, 2022, -1)))
        mt = openf1.meetings(year)
        if mt.empty:
            st.info("No meetings found.")
            st.stop()
        mt = mt.sort_values("date_start")
        mk = st.sidebar.selectbox("Meeting", mt["meeting_key"].tolist()[::-1],
                                  format_func=dict(zip(mt["meeting_key"], mt["meeting_name"])).get)
        ss = openf1.sessions(mk).sort_values("date_start")
        sk = st.sidebar.selectbox("Session", ss["session_key"].tolist()[::-1],
                                  format_func=dict(zip(ss["session_key"], ss["session_name"])).get)
        sess = ss[ss["session_key"] == sk]
except openf1.OpenF1Error as exc:
    st.warning(str(exc))
    st.stop()
except Exception as exc:
    st.error(f"OpenF1 is unreachable right now: {exc}")
    st.stop()

if sess.empty:
    st.info("No session found.")
    st.stop()
S = sess.iloc[0]
skey = int(S["session_key"])
start = pd.to_datetime(S["date_start"], utc=True)
end = pd.to_datetime(S["date_end"], utc=True)
now = pd.Timestamp.now(tz="UTC")
is_live = start - pd.Timedelta(minutes=15) <= now <= end + pd.Timedelta(minutes=30)

badge = "🔴 LIVE" if is_live else ("⏳ Upcoming" if now < start else "🏁 Finished")
st.markdown(f"### {S.get('country_name', '')} · {S['session_name']} &nbsp; <small>{badge}</small>",
            unsafe_allow_html=True)
st.caption(f"{S.get('circuit_short_name', '')} · {start:%a %d %b %Y %H:%M} UTC · session key {skey}")
if is_live and not openf1.has_credentials():
    st.info("OpenF1 limits real-time data during live sessions to account holders. Data may be delayed or "
            "unavailable until the session ends – add `OPENF1_USERNAME`/`OPENF1_PASSWORD` to "
            "`.streamlit/secrets.toml` for true live data.")

auto = st.sidebar.toggle("Auto-refresh", value=bool(is_live))
every = st.sidebar.select_slider("Refresh every", [5, 10, 20, 30, 60], value=10, format_func=lambda s: f"{s}s")


def _safe(endpoint, **kw):
    try:
        return openf1.get(endpoint, session_key=skey, **kw)
    except openf1.OpenF1Error as exc:
        st.session_state["_of1_err"] = str(exc)
        return pd.DataFrame()
    except Exception:
        return pd.DataFrame()


@st.fragment(run_every=every if auto else None)
def board():
    st.session_state.pop("_of1_err", None)
    drv = openf1.drivers(skey)
    pos = openf1.latest_per_driver(_safe("position"))  # only emitted on change, so fetch all
    ref_t = pd.Timestamp.now(tz="UTC") if is_live else min(now, end + pd.Timedelta(minutes=30))
    ints = openf1.latest_per_driver(_safe("intervals", **{
        "date>": (ref_t - pd.Timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%S")}))
    laps = _safe("laps")
    stints = _safe("stints")
    if "_of1_err" in st.session_state:
        st.warning(st.session_state["_of1_err"])
    if pos.empty or drv.empty:
        st.info("No timing data yet for this session.")
        return

    tbl = pos[["driver_number", "position"]].merge(drv, on="driver_number", how="left")
    if not ints.empty:
        tbl = tbl.merge(ints[["driver_number", "gap_to_leader", "interval"]], on="driver_number", how="left")
    if not laps.empty:
        lp = laps.dropna(subset=["lap_duration"]) if "lap_duration" in laps else laps
        last = lp.sort_values("lap_number").groupby("driver_number").tail(1)
        best = lp.groupby("driver_number")["lap_duration"].min().rename("best")
        cols = [c for c in ["driver_number", "lap_number", "lap_duration", "duration_sector_1",
                            "duration_sector_2", "duration_sector_3", "st_speed"] if c in last]
        tbl = tbl.merge(last[cols], on="driver_number", how="left").merge(best, on="driver_number", how="left")
    if not stints.empty:
        cur = stints.sort_values("stint_number").groupby("driver_number").tail(1)
        cur = cur.assign(age=cur["tyre_age_at_start"].fillna(0) + (cur["lap_end"] - cur["lap_start"]).fillna(0))
        tbl = tbl.merge(cur[["driver_number", "compound", "age", "stint_number"]], on="driver_number", how="left")
    tbl = tbl.sort_values("position")

    def gap(v):
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
        return v if isinstance(v, str) else f"+{v:.3f}"

    overall_best = tbl["best"].min() if "best" in tbl else None
    out = pd.DataFrame({
        "Pos": tbl["position"].astype("Int64"),
        "Driver": tbl.get("name_acronym"),
        "Team": tbl.get("team_name"),
        "Gap": tbl.get("gap_to_leader", pd.Series(index=tbl.index, dtype=object)).map(gap),
        "Int": tbl.get("interval", pd.Series(index=tbl.index, dtype=object)).map(gap),
        "Last lap": tbl.get("lap_duration", pd.Series(index=tbl.index, dtype=float)).map(fmt_laptime),
        "Best": tbl.get("best", pd.Series(index=tbl.index, dtype=float)).map(fmt_laptime),
        "S1": tbl.get("duration_sector_1", pd.Series(index=tbl.index, dtype=float)).round(3),
        "S2": tbl.get("duration_sector_2", pd.Series(index=tbl.index, dtype=float)).round(3),
        "S3": tbl.get("duration_sector_3", pd.Series(index=tbl.index, dtype=float)).round(3),
        "Tyre": tbl.get("compound", pd.Series(index=tbl.index, dtype=object)),
        "Age": tbl.get("age", pd.Series(index=tbl.index, dtype=float)).astype("Int64"),
        "Lap": tbl.get("lap_number", pd.Series(index=tbl.index, dtype=float)).astype("Int64"),
    })
    team_cols = list(tbl.get("team_colour", pd.Series(["888888"] * len(tbl))).map(ensure_hash))
    best_vals = list(tbl.get("best", pd.Series([None] * len(tbl))))

    def style_rows(df):
        s = pd.DataFrame("", index=df.index, columns=df.columns)
        for i, idx in enumerate(df.index):
            s.loc[idx, "Driver"] = f"border-left: 6px solid {team_cols[i]}; font-weight: 700"
            comp = str(df.loc[idx, "Tyre"]).upper()
            if comp in COMPOUND_COLORS:
                s.loc[idx, "Tyre"] = f"color: {COMPOUND_COLORS[comp]}; font-weight: 700"
            if overall_best is not None and best_vals[i] is not None and pd.notna(best_vals[i]) \
                    and abs(best_vals[i] - overall_best) < 1e-6:
                s.loc[idx, "Best"] = "background-color: #7b2cbf; color: white"
        return s

    left, right = st.columns([3, 2])
    with left:
        st.dataframe(out.style.apply(style_rows, axis=None), hide_index=True, width="stretch",
                     height=36 * (len(out) + 1) + 4)
        st.caption(f"Updated {pd.Timestamp.now(tz='UTC'):%H:%M:%S} UTC")

    with right:
        # ---- weather
        wx = _safe("weather")
        if not wx.empty:
            w = wx.sort_values("date").iloc[-1]
            c = st.columns(4)
            c[0].metric("Air", f"{w['air_temperature']:.1f}°")
            c[1].metric("Track", f"{w['track_temperature']:.1f}°")
            c[2].metric("Wind", f"{w['wind_speed']:.1f} m/s")
            c[3].metric("Rain", "Yes 🌧" if w.get("rainfall") else "No")
        # ---- track map from last few seconds of location data
        ref = min(now, end) if not is_live else pd.Timestamp.now(tz="UTC")
        since = (ref - pd.Timedelta(seconds=8)).strftime("%Y-%m-%dT%H:%M:%S")
        loc = _safe("location", **{"date>": since})
        outline = track_outline(skey)
        if not loc.empty:
            cur = openf1.latest_per_driver(loc).merge(drv, on="driver_number", how="left")
            cur = cur[(cur["x"] != 0) | (cur["y"] != 0)]
            fig = go.Figure()
            if outline is not None:
                fig.add_trace(go.Scatter(x=outline["x"], y=outline["y"], mode="lines",
                                         line=dict(color="#444", width=8), hoverinfo="skip"))
            fig.add_trace(go.Scatter(x=cur["x"], y=cur["y"], mode="markers+text", text=cur["name_acronym"],
                                     textposition="top center", textfont=dict(size=9),
                                     marker=dict(size=13, color=list(cur["team_colour"].map(ensure_hash)),
                                                 line=dict(color="#000", width=1)), hoverinfo="text"))
            fig.update_xaxes(visible=False, scaleanchor="y")
            fig.update_yaxes(visible=False)
            fig.update_layout(height=380, showlegend=False, margin=dict(l=0, r=0, t=0, b=0))
            st.plotly_chart(fig, width="stretch")
        # ---- race control
        rc = _safe("race_control")
        st.markdown("**🚩 Race control**")
        if rc.empty:
            st.caption("No messages.")
        else:
            for _, m in rc.sort_values("date", ascending=False).head(8).iterrows():
                flag = m.get("flag") or ""
                t = pd.to_datetime(m["date"]).strftime("%H:%M:%S")
                st.markdown(f"<small style='color:{MUTED}'>{t} · L{m.get('lap_number') or '-'}</small> "
                            f"{'🏁 ' if flag == 'CHEQUERED' else ''}{m['message']}", unsafe_allow_html=True)


@st.cache_data(ttl=3600, show_spinner=False)
def track_outline(session_key: int):
    """One driver's lap of location samples gives us the track shape."""
    try:
        lp = openf1.get("laps", session_key=session_key)
        lp = lp.dropna(subset=["lap_duration"]).sort_values("lap_duration")
        if lp.empty:
            return None
        lap = lp.iloc[0]
        t0 = pd.to_datetime(lap["date_start"], utc=True)
        t1 = t0 + pd.Timedelta(seconds=float(lap["lap_duration"]))
        loc = openf1.get("location", session_key=session_key, driver_number=int(lap["driver_number"]),
                         **{"date>": t0.strftime("%Y-%m-%dT%H:%M:%S"), "date<": t1.strftime("%Y-%m-%dT%H:%M:%S")})
        return loc[["x", "y"]] if not loc.empty else None
    except Exception:
        return None


board()

# ---------------------------------------------------------------- team radio + pit stops (not auto-refreshed)
st.divider()
a, b = st.columns(2)
with a:
    st.subheader("📻 Team radio")
    radio = _safe("team_radio")
    if radio.empty:
        st.caption("No team radio published for this session.")
    else:
        drv = openf1.drivers(skey).set_index("driver_number")
        for _, r in radio.sort_values("date", ascending=False).head(12).iterrows():
            name = drv["name_acronym"].get(r["driver_number"], r["driver_number"]) if not drv.empty else ""
            st.markdown(f"**{name}** · <small>{pd.to_datetime(r['date']):%H:%M:%S}</small>",
                        unsafe_allow_html=True)
            st.audio(r["recording_url"])
with b:
    st.subheader("🔧 Pit stops")
    pit = _safe("pit")
    if pit.empty:
        st.caption("No pit stops recorded.")
    else:
        drv = openf1.drivers(skey).set_index("driver_number")
        pit["Driver"] = pit["driver_number"].map(drv["name_acronym"]) if not drv.empty else pit["driver_number"]
        cols = [c for c in ["Driver", "lap_number", "stop_duration", "lane_duration", "pit_duration"] if c in pit]
        st.dataframe(pit.sort_values("date", ascending=False)[cols].rename(columns={
            "lap_number": "Lap", "stop_duration": "Stationary (s)", "lane_duration": "Pit lane (s)",
            "pit_duration": "Total (s)"}), hide_index=True, width="stretch")
