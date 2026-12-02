import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import charts, f1_data, jolpica
from src.f1_data import fmt_laptime, td_seconds
from src.theme import COMPOUND_COLORS, ensure_hash
from src.ui import load_or_stop, session_picker

year, rnd, event_name, sess_name = session_picker()
st.title(f"{event_name} · {sess_name}")
st.caption(f"{year} · Round {rnd}")

session = load_or_stop(year, rnd, sess_name, telemetry=False)
laps = session.laps
order = f1_data.driver_order(session)
colors = {d: f1_data.driver_color(session, d) for d in order}
is_race = sess_name in ("Race", "Sprint")
is_quali = "Qualifying" in sess_name or "Shootout" in sess_name

# ---------------------------------------------------------------- headline metrics
res = session.results
m = st.columns(5)
if res is not None and not res.empty and pd.notna(res.iloc[0]["Position"]):
    m[0].metric("Winner" if is_race else "P1", res.iloc[0]["FullName"])
if not laps.empty:
    fl = laps.pick_fastest()
    if fl is not None and not pd.isna(fl.get("LapTime")):
        m[1].metric("Fastest lap", fmt_laptime(fl["LapTime"]), f"{fl['Driver']} · L{int(fl['LapNumber'])}",
                    delta_color="off")
    m[2].metric("Laps", int(laps["LapNumber"].max()))
    top_speed = laps.groupby("Driver")["SpeedST"].max().dropna()
    if not top_speed.empty:
        m[3].metric("Top speed trap", f"{top_speed.max():.0f} km/h", top_speed.idxmax(), delta_color="off")
w = session.weather_data
if w is not None and not w.empty:
    m[4].metric("Track temp", f"{w['TrackTemp'].mean():.1f} °C", "🌧 Rain" if w["Rainfall"].any() else "Dry",
                delta_color="off")

tabs = st.tabs(["🏁 Results", "⏱ Lap times", "📊 Positions & gaps", "🛞 Strategy", "🔧 Pit stops",
                "🧩 Sectors & speed", "🌦 Weather", "🚩 Race control"])

# ---------------------------------------------------------------- results
with tabs[0]:
    tbl = f1_data.results_table(session)
    if tbl.empty:
        st.info("No classification available.")
    else:
        tc = list(tbl.pop("TeamColor").map(ensure_hash))
        styled = tbl.style.apply(lambda col: [f"border-left: 6px solid {c}" for c in tc], subset=["Driver"])
        st.dataframe(styled, hide_index=True, width="stretch", height=min(36 * (len(tbl) + 1), 760))
        if is_race and "Grid" in tbl:
            moved = tbl.dropna(subset=["Pos", "Grid"]).copy()
            moved["Grid"] = moved["Grid"].replace(0, 20)
            moved["Gained"] = (moved["Grid"] - moved["Pos"]).astype(int)
            st.plotly_chart(
                charts.bar_ranked(moved, "Gained", "Code", lambda d: [colors.get(c, "#888") for c in d["Code"]],
                                  "Places gained / lost vs grid", fmt="{:+d}"), width="stretch")
    if is_quali and not laps.empty:
        fastest = laps.groupby("Driver")["LapTime"].min().dropna().reset_index()
        fastest["s"] = td_seconds(fastest["LapTime"])
        fastest["color"] = fastest["Driver"].map(colors)
        st.plotly_chart(charts.quali_gaps(fastest), width="stretch")

# ---------------------------------------------------------------- lap times
with tabs[1]:
    if laps.empty:
        st.info("No lap data.")
    else:
        pick = st.multiselect("Drivers", order, default=order[:5] if is_race else order[:3], key="lt_drivers")
        clean = st.toggle("Hide slow laps (pit in/out, SC, outliers)", value=True)
        use = laps.pick_drivers(pick)
        if clean:
            use = use.pick_wo_box().pick_quicklaps(1.07)
        if pick and not use.empty:
            st.plotly_chart(charts.lap_times(use, pick, colors), width="stretch")
            st.plotly_chart(charts.pace_distribution(use, pick, colors), width="stretch")
            summ = (use.assign(s=td_seconds(use["LapTime"]))
                    .groupby("Driver")["s"].agg(["min", "median", "mean", "std", "count"])
                    .reindex(pick))
            for c in ("min", "median", "mean"):
                summ[c] = summ[c].map(fmt_laptime)
            summ["std"] = summ["std"].round(3)
            st.dataframe(summ.rename(columns={"min": "Best", "median": "Median", "mean": "Mean",
                                              "std": "Std dev (s)", "count": "Laps"}), width="stretch")

# ---------------------------------------------------------------- positions & gaps
with tabs[2]:
    if is_race and not laps.empty:
        st.plotly_chart(charts.position_changes(laps, colors, order), width="stretch")
        st.plotly_chart(charts.gap_to_leader(laps, colors, order), width="stretch")
    else:
        st.info("Position and gap charts are available for races and sprints.")

# ---------------------------------------------------------------- strategy
with tabs[3]:
    if laps.empty:
        st.info("No stint data.")
    else:
        stints = f1_data.stint_table(laps)
        st.plotly_chart(charts.tyre_strategy(stints, order), width="stretch")

        deg = laps.pick_wo_box().pick_quicklaps(1.07).copy()
        deg["s"] = td_seconds(deg["LapTime"])
        deg = deg.dropna(subset=["s", "TyreLife", "Compound"])
        if not deg.empty:
            fig = go.Figure()
            rows = []
            for comp, d in deg.groupby("Compound"):
                col = COMPOUND_COLORS.get(str(comp), "#888")
                fig.add_trace(go.Scatter(x=d["TyreLife"], y=d["s"], mode="markers", name=str(comp),
                                         marker=dict(color=col, size=5, opacity=.55), text=d["Driver"],
                                         hovertemplate="%{text} · age %{x} · %{y:.3f}s<extra></extra>"))
                if d["TyreLife"].nunique() > 3:
                    slope, icpt = np.polyfit(d["TyreLife"], d["s"], 1)
                    xs = np.array([d["TyreLife"].min(), d["TyreLife"].max()])
                    fig.add_trace(go.Scatter(x=xs, y=icpt + slope * xs, mode="lines", showlegend=False,
                                             line=dict(color=col, width=3, dash="dash"), hoverinfo="skip"))
                    rows.append({"Compound": comp, "Deg (s / lap)": round(slope, 3), "Laps": len(d)})
            fig.update_layout(title="Tyre degradation – lap time vs tyre age (linear fit)",
                              xaxis_title="Tyre age (laps)", yaxis_title="Lap time (s)", height=460)
            st.plotly_chart(fig, width="stretch")
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True)

        compound_use = stints.groupby("Compound")["Laps"].sum().sort_values(ascending=False)
        st.plotly_chart(charts.bar_simple(list(compound_use.index), list(compound_use.values),
                                          [COMPOUND_COLORS.get(c, "#888") for c in compound_use.index],
                                          "Total laps per compound", height=320), width="stretch")

# ---------------------------------------------------------------- pit stops
with tabs[4]:
    if not is_race:
        st.info("Pit-stop timing is available for races.")
    else:
        try:
            ps = jolpica.pit_stops(year, rnd) if sess_name == "Race" else pd.DataFrame()
        except Exception:
            ps = pd.DataFrame()
        if ps.empty:
            # fall back to FastF1 pit lane times
            pit = laps[laps["PitInTime"].notna()][["Driver", "LapNumber", "Stint"]]
            st.caption("Official pit-stop durations unavailable – showing pit laps from timing data.")
            st.dataframe(pit, hide_index=True, width="stretch")
        else:
            id_to_code = {}
            for _, r in session.results.iterrows():
                id_to_code[str(r.get("DriverId", "")).lower()] = r["Abbreviation"]
            ps["Driver"] = ps["driverId"].map(lambda x: id_to_code.get(x, x[:3].upper()))
            ps = ps.dropna(subset=["duration"])
            fastest = ps.sort_values("duration").head(15)
            st.plotly_chart(
                charts.bar_ranked(fastest.assign(label=fastest["Driver"] + " L" + fastest["lap"].astype(str)),
                                  "duration", "label", lambda d: [colors.get(c, "#888") for c in d["Driver"]],
                                  "Fastest pit-lane times (entry → exit, s)", fmt="{:.2f}s", ascending=True),
                width="stretch")
            agg = ps.groupby("Driver")["duration"].agg(["count", "sum", "min"]).reindex(
                [o for o in order if o in set(ps["Driver"])])
            agg.columns = ["Stops", "Total pit time (s)", "Best stop (s)"]
            st.dataframe(agg.round(3), width="stretch")

# ---------------------------------------------------------------- sectors & speed
with tabs[5]:
    if laps.empty:
        st.info("No lap data.")
    else:
        sec = laps.groupby("Driver")[["Sector1Time", "Sector2Time", "Sector3Time", "LapTime"]].min()
        secs = sec.apply(td_seconds)
        secs["Ideal lap"] = secs[["Sector1Time", "Sector2Time", "Sector3Time"]].sum(axis=1)
        secs["Lost vs ideal"] = secs["LapTime"] - secs["Ideal lap"]
        secs = secs.sort_values("Ideal lap")
        best = {c: secs[c].min() for c in ["Sector1Time", "Sector2Time", "Sector3Time"]}
        show = secs.copy()
        for c in ["Sector1Time", "Sector2Time", "Sector3Time", "LapTime", "Ideal lap"]:
            show[c] = show[c].map(fmt_laptime)
        show["Lost vs ideal"] = show["Lost vs ideal"].map(lambda v: f"{v:+.3f}" if pd.notna(v) else "—")
        purple = "background-color: #7b2cbf; color: white"

        def hl(col):
            if col.name in best:
                return [purple if pd.notna(v) and abs(v - best[col.name]) < 1e-6 else "" for v in secs[col.name]]
            return [""] * len(col)

        st.markdown("**Best sectors & theoretical ideal lap** (purple = fastest overall)")
        st.dataframe(show.rename(columns={"Sector1Time": "S1", "Sector2Time": "S2", "Sector3Time": "S3",
                                          "LapTime": "Best lap"}).style.apply(hl),
                     width="stretch")
        speeds = laps.groupby("Driver")[["SpeedI1", "SpeedI2", "SpeedFL", "SpeedST"]].max().dropna(how="all")
        c1, c2 = st.columns(2)
        st_ = speeds["SpeedST"].dropna().reset_index()
        c1.plotly_chart(charts.bar_ranked(st_, "SpeedST", "Driver",
                                          lambda d: [colors.get(c, "#888") for c in d["Driver"]],
                                          "Speed trap (km/h)", fmt="{:.0f}"), width="stretch")
        fl_ = speeds["SpeedFL"].dropna().reset_index()
        c2.plotly_chart(charts.bar_ranked(fl_, "SpeedFL", "Driver",
                                          lambda d: [colors.get(c, "#888") for c in d["Driver"]],
                                          "Finish-line speed (km/h)", fmt="{:.0f}"), width="stretch")

# ---------------------------------------------------------------- weather
with tabs[6]:
    if w is None or w.empty:
        st.info("No weather data.")
    else:
        st.plotly_chart(charts.weather_chart(w), width="stretch")
        c = st.columns(4)
        c[0].metric("Air temp (avg)", f"{w['AirTemp'].mean():.1f} °C")
        c[1].metric("Track temp (max)", f"{w['TrackTemp'].max():.1f} °C")
        c[2].metric("Humidity (avg)", f"{w['Humidity'].mean():.0f} %")
        c[3].metric("Rain", "Yes 🌧" if w["Rainfall"].any() else "No ☀️")

# ---------------------------------------------------------------- race control
with tabs[7]:
    rc = session.race_control_messages
    if rc is None or rc.empty:
        st.info("No race-control messages.")
    else:
        flt = st.multiselect("Category", sorted(rc["Category"].dropna().unique()),
                             default=sorted(rc["Category"].dropna().unique()))
        q = st.text_input("Search messages", "")
        view = rc[rc["Category"].isin(flt)]
        if q:
            view = view[view["Message"].str.contains(q, case=False, na=False)]
        flag_icon = {"GREEN": "🟢", "YELLOW": "🟡", "DOUBLE YELLOW": "🟡🟡", "RED": "🔴", "BLUE": "🔵",
                     "CHEQUERED": "🏁", "CLEAR": "⚪", "BLACK AND WHITE": "🏴"}
        view = view.assign(Flag=view["Flag"].map(lambda f: f"{flag_icon.get(f, '')} {f}" if isinstance(f, str)
                                                  else ""))
        cols = [c for c in ["Time", "Lap", "Category", "Flag", "Message"] if c in view]
        st.dataframe(view[cols], hide_index=True, width="stretch", height=560)
        n_sc = rc["Message"].str.contains("SAFETY CAR DEPLOYED", na=False).sum()
        n_vsc = rc["Message"].str.contains("VIRTUAL SAFETY CAR DEPLOYED", na=False).sum()
        n_pen = rc["Message"].str.contains("PENALTY", na=False).sum()
        c = st.columns(3)
        c[0].metric("Safety cars", int(n_sc - n_vsc))
        c[1].metric("Virtual safety cars", int(n_vsc))
        c[2].metric("Penalty messages", int(n_pen))
