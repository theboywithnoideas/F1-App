import pandas as pd
import streamlit as st
from fastf1 import utils as ff1_utils

from src import charts, f1_data
from src.f1_data import fmt_laptime
from src.ui import load_or_stop, session_picker

year, rnd, event_name, sess_name = session_picker(key_prefix="tel")
st.title("Telemetry Lab")
st.caption(f"{year} {event_name} · {sess_name}")

session = load_or_stop(year, rnd, sess_name, telemetry=True)
laps = session.laps
if laps.empty:
    st.info("No laps in this session.")
    st.stop()

order = f1_data.driver_order(session)
colors = {d: f1_data.driver_color(session, d) for d in order}
ci = f1_data.circuit_info(session)
rotation = float(ci.rotation) if ci is not None else 0.0
corners = ci.corners if ci is not None else None

c1, c2, c3 = st.columns([3, 2, 2])
picked = c1.multiselect("Compare drivers (2–4 works best)", order, default=order[:2], max_selections=6)
lap_mode = c2.radio("Lap", ["Fastest lap", "Specific lap"], horizontal=True)
lap_no = None
if lap_mode == "Specific lap":
    lap_no = c3.number_input("Lap number", 1, int(laps["LapNumber"].max()), 1)

if not picked:
    st.info("Pick at least one driver.")
    st.stop()


def get_lap(code):
    dl = laps.pick_drivers(code)
    if lap_no is None:
        return dl.pick_fastest()
    sel = dl[dl["LapNumber"] == lap_no]
    return sel.iloc[0] if not sel.empty else None


lap_objs, tels = {}, {}
for d in picked:
    lap = get_lap(d)
    if lap is None or getattr(lap, "empty", False) or pd.isna(lap.get("LapTime")):
        st.warning(f"No valid timed lap for {d}.")
        continue
    try:
        tel = lap.get_telemetry()  # car data + position, merged, with Distance
        if "Distance" not in tel:
            tel = tel.add_distance()
        lap_objs[d], tels[d] = lap, tel
    except Exception as exc:
        st.warning(f"Telemetry unavailable for {d}: {exc}")

if not tels:
    st.stop()

# ---------------------------------------------------------------- lap summary cards
cols = st.columns(len(lap_objs))
ref_code = next(iter(lap_objs))
ref_time = lap_objs[ref_code]["LapTime"]
for col, (d, lap) in zip(cols, lap_objs.items()):
    delta = (lap["LapTime"] - ref_time).total_seconds() if pd.notna(lap["LapTime"]) else None
    col.markdown(f"<div class='f1-card' style='border-left:4px solid {colors[d]}'>"
                 f"<div class='label'>{d} · Lap {int(lap['LapNumber'])} · {lap['Compound']}</div>"
                 f"<div class='big'>{fmt_laptime(lap['LapTime'])}</div>"
                 f"<div style='color:#9aa0aa'>{'' if d == ref_code or delta is None else f'{delta:+.3f}s'}"
                 f" · top {tels[d]['Speed'].max():.0f} km/h</div></div>", unsafe_allow_html=True)

tab_tr, tab_map, tab_dom, tab_tbl = st.tabs(["📈 Traces", "🗺 Speed / gear map", "🏆 Dominance", "🔢 Data"])

with tab_tr:
    delta = None
    if len(lap_objs) >= 2:
        comp_code = list(lap_objs)[1]
        try:
            d_series, ref_tel, _ = ff1_utils.delta_time(lap_objs[ref_code], lap_objs[comp_code])
            delta = (d_series, ref_tel, comp_code, ref_code)
            st.caption(f"Δ time: {comp_code} relative to {ref_code} (positive = {comp_code} slower)")
        except Exception:
            delta = None
    st.plotly_chart(charts.telemetry_compare(tels, colors, delta, corners), width="stretch")

with tab_map:
    a, b = st.columns([1, 3])
    who = a.radio("Driver", list(tels), key="map_driver")
    by = a.radio("Colour by", ["Speed", "nGear", "Throttle", "RPM"], format_func=lambda x: {
        "nGear": "Gear"}.get(x, x))
    tel = tels[who]
    if "X" in tel:
        b.plotly_chart(charts.track_map(tel, by, rotation, corners, f"{who} – {by}"), width="stretch")
    else:
        b.info("No position data for this lap.")

with tab_dom:
    if len(tels) < 2:
        st.info("Select at least two drivers to see who's fastest where.")
    else:
        n = st.slider("Minisectors", 10, 60, 25)
        if all("X" in t for t in tels.values()):
            ref, ms, fastest = f1_data.minisector_dominance(tels, n)
            st.plotly_chart(charts.dominance_map(ref, ms, fastest, colors, rotation, corners), width="stretch")
            share = fastest.value_counts().reindex(list(tels), fill_value=0)
            cols = st.columns(len(share))
            for col, (d, v) in zip(cols, share.items()):
                col.metric(f"{d} fastest in", f"{v}/{n} minisectors")

with tab_tbl:
    who = st.selectbox("Driver", list(tels), key="tbl_driver")
    t = tels[who]
    keep = [c for c in ["Distance", "Speed", "RPM", "nGear", "Throttle", "Brake", "DRS", "X", "Y", "Z"] if c in t]
    st.dataframe(t[keep].round(2), width="stretch", height=420)
    st.download_button("⬇ Download CSV", t[keep].to_csv(index=False), f"{year}_R{rnd}_{sess_name}_{who}.csv",
                       "text/csv")
