import streamlit as st

from src import charts, f1_data
from src.ui import load_or_stop, session_picker

year, rnd, event_name, sess_name = session_picker(key_prefix="rep")
st.title("Race Replay")
st.caption(f"{year} {event_name} · {sess_name} — every car's real GPS position, animated")

session = load_or_stop(year, rnd, sess_name, telemetry=True)
laps = session.laps
try:
    has_pos = bool(session.pos_data)
except Exception:
    has_pos = False
if laps.empty or not has_pos:
    st.info("No position data for this session.")
    st.stop()

total = int(laps["LapNumber"].max())
c1, c2, c3 = st.columns([3, 1, 1])
lap_range = c1.slider("Laps to replay", 1, total, (1, min(total, 10)))
speed = c2.select_slider("Playback", ["0.5×", "1×", "2×", "4×"], value="1×")
frames = c3.select_slider("Smoothness (frames)", [150, 300, 450, 600], value=300)
st.caption("Tip: keep the window to ~10–15 laps for a smooth animation; use the slider to scrub.")

order = f1_data.driver_order(session)
colors = {d: f1_data.driver_color(session, d) for d in order}
ci = f1_data.circuit_info(session)
rotation = float(ci.rotation) if ci is not None else 0.0


@st.cache_data(show_spinner=False, max_entries=6)
def _build(year, rnd, sess, lap_from, lap_to, max_frames):
    s = f1_data.load_session(year, rnd, sess, True)
    out = f1_data.build_replay_frames(s, lap_from, lap_to, max_frames)
    fastest = s.laps.pick_fastest()
    track = fastest.get_pos_data()[["X", "Y"]].to_numpy()
    return out, track, s.laps["LapStartTime"].min().total_seconds()


with st.spinner("Building replay…"):
    built, track_xy, t_offset = _build(year, rnd, sess_name, lap_range[0], lap_range[1], frames)

if built is None:
    st.warning("Not enough timing data in that window.")
    st.stop()
grid, cars = built
ordered = {c: cars[c] for c in order if c in cars}
ms = {"0.5×": 220, "1×": 110, "2×": 55, "4×": 28}[speed]
fig = charts.replay_figure(track_xy, grid, ordered, colors, rotation, t_offset, ms)
st.plotly_chart(fig, width="stretch")

with st.expander("What am I looking at?"):
    st.markdown(
        "Car positions come from the official live-timing GPS feed (≈4 Hz) via FastF1 and are interpolated "
        "onto a common clock. The leaderboard on the right orders cars by laps completed and the moment they "
        "last crossed the line, so it updates once per lap. Retired cars disappear from the map."
    )
