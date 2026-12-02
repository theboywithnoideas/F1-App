import streamlit as st
import streamlit.components.v1 as components

from src import f1_data, race_mode
from src.ui import load_or_stop, session_picker

year, rnd, event_name, sess_name = session_picker(session_filter=("Race", "Sprint"), key_prefix="rm")
st.title("Race Mode")
st.caption("Jump into a real race: the other 19 cars drive exactly what they did on the day, from the official "
           "GPS feed. Stage 1 – driving & racing. Pit stops, flags, damage and commentary are coming next.")

if sess_name not in ("Race", "Sprint"):
    st.info("Pick a Race or Sprint session in the sidebar.")
    st.stop()

session = load_or_stop(year, rnd, sess_name, telemetry=True)
laps = session.laps
if laps.empty:
    st.info("No lap data for this session.")
    st.stop()
total = int(laps["LapNumber"].max())
order = f1_data.driver_order(session)


def _label(code):
    try:
        return f"{code} – {session.get_driver(code)['FullName']}"
    except Exception:
        return code


with st.form("race_setup"):
    c1, c2, c3 = st.columns([2, 1, 1])
    driver = c1.selectbox("Drive as", order, format_func=_label)
    start_lap = c2.number_input("Start on lap", 1, total, 1)
    n_laps = c3.number_input("Laps to race", 1, 25, 3)
    show_ghost = st.toggle("Show the real driver as a see-through ghost car", value=True)
    go = st.form_submit_button("🏁 Build race", type="primary")

if go:
    st.session_state["rm_cfg"] = (year, rnd, sess_name, driver, int(start_lap), int(n_laps), show_ghost)

cfg = st.session_state.get("rm_cfg")
if not cfg or cfg[:3] != (year, rnd, sess_name):
    st.markdown("Pick a driver and a starting lap, then press **Build race**. Tip: lap 1 gives you a standing "
                "start with real start lights.")
    st.stop()


@st.cache_data(show_spinner=False, max_entries=4)
def _payload(year, rnd, sess, driver, start_lap, n_laps):
    s = f1_data.load_session(year, rnd, sess, True)
    return race_mode.build_payload(s, driver, start_lap, n_laps)


with st.spinner("Building the circuit and the field…"):
    try:
        payload = _payload(*cfg[:6])
    except ValueError as exc:
        st.warning(str(exc) + " Pick another driver or lap.")
        st.stop()
    except Exception as exc:
        st.error(f"Couldn't build this race: {exc}")
        st.stop()

st.caption("Click the game once so it receives your keyboard. Press **F** for fullscreen.")
components.html(race_mode.render_html(payload, cfg[6]), height=720, scrolling=False)

with st.expander("How it works"):
    st.markdown(
        "- **Track**: the circuit is built from the GPS trace of the fastest lap, including elevation.\n"
        "- **Rivals**: every car's real position is turned into distance along the track and offset from the "
        "racing line every 0.5 s, so they take each corner exactly as on the day. They don't react to you – "
        "you're racing history.\n"
        "- **Physics**: 798 kg, ~760 kW, real-world drag and downforce figures, grip that grows with speed, and "
        "a friction circle shared between braking and cornering. Grass halves your grip.\n"
        "- **Timing**: your lap times are compared with what the real driver did on the same lap."
    )
