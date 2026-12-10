import streamlit as st
import streamlit.components.v1 as components

from src import f1_data, race_mode, voice
from src.ui import load_or_stop, session_picker

year, rnd, event_name, sess_name = session_picker(session_filter=("Race", "Sprint"), key_prefix="rm")
st.title("Race Mode")
st.caption("Jump into a real race: the other 19 cars drive exactly what they did on the day, from the official "
           "GPS feed. Tyre-slip physics (spins, lock-ups, wheelspin), crash damage, tyre wear, pit stops, a live "
           "commentator and your race engineer on the radio.")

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
    st.markdown("**Driving assists** – switch them off for full realism (lock-ups, wheelspin, spins)")
    a1, a2, a3 = st.columns(3)
    abs_ = a1.toggle("ABS (no lock-ups)", value=False)
    tc = a2.toggle("Traction control", value=True)
    stab = a3.toggle("Stability assist", value=True)
    go = st.form_submit_button("🏁 Build race", type="primary")

if go:
    st.session_state["rm_cfg"] = (year, rnd, sess_name, driver, int(start_lap), int(n_laps), show_ghost,
                                  {"abs": abs_, "tc": tc, "stab": stab})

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

bank = {}
if voice.enabled():
    lines = voice.commentary_lines(payload)
    bar = st.progress(0.0, text="🎙 Recording the commentator…")
    bank, verr = voice.build_bank(lines, lambda d, n: bar.progress(d / max(n, 1),
                                                                    text=f"🎙 Recording the commentator… {d}/{n} lines"))
    bar.empty()
    if verr:
        st.warning(f"Commentator voice: {verr} – lines that couldn't be voiced use your browser's voice.")

st.caption("Click the game once so it receives your keyboard. Press **F** for fullscreen.")
components.html(race_mode.render_html(payload, cfg[6], cfg[7] if len(cfg) > 7 else None, bank), height=720,
                scrolling=False)

with st.expander("How it works"):
    st.markdown(
        "- **Track**: the circuit is built from the GPS trace of the fastest lap, including elevation.\n"
        "- **Rivals**: every car's real position is turned into distance along the track and offset from the "
        "racing line every 0.5 s, so they take each corner exactly as on the day. They don't react to you – "
        "you're racing history.\n"
        "- **Your car**: you replace the driver you pick – their name, team colours, tyres and grid slot. The car "
        "uses that season's regulations (weight, power, drag, downforce) and is then tuned so a *perfect* lap "
        "equals that driver's best lap of the race. You can match them, but you can't out-run history.\n"
        "- **Contact**: you can hit the real cars, but they can't see you – a car coming from behind or "
        "overtaking you passes through, as the real driver would have gone around.\n"
        "- **Physics**: a two-axle tyre model with slip angles, weight transfer and downforce split front/rear. "
        "Brake too hard without ABS and the fronts lock (and flat-spot); too much throttle without traction "
        "control and the rears spin up; carry too much speed and the car will spin.\n"
        "- **Damage**: hit the wall or another car and you can lose the front or rear wing (less downforce on "
        "that axle), damage the suspension, or crash out.\n"
        "- **Tyres & pit stops**: tyres wear with distance and sliding. Press **B** (or answer your engineer "
        "with **Y**) to box, then pick **1** soft / **2** medium / **3** hard. The pit crew also fixes wings.\n"
        "- **Commentary & radio**: real pit stops, retirements, safety cars and penalties from the race, plus "
        "your overtakes, spins and crashes, spoken by your browser's voice. **V** toggles voices.\n"
        "- **Timing**: your lap times are compared with what the real driver did on the same lap."
    )
