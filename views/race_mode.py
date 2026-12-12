import streamlit as st
import streamlit.components.v1 as components

from src import f1_data, race_mode, voice
from src.ui import session_picker

year, rnd, event_name, sess_name = session_picker(session_filter=("Race", "Sprint"), key_prefix="rm")
st.title("Race Mode")
st.caption("Jump into a real race: the other 19 cars drive exactly what they did on the day, from the official "
           "GPS feed. Tyre-slip physics (spins, lock-ups, wheelspin), crash damage, tyre wear, pit stops, a live "
           "commentator and your race engineer on the radio.")

if sess_name not in ("Race", "Sprint"):
    st.info("Pick a Race or Sprint session in the sidebar.")
    st.stop()

def _embed(html: str):
    """The game in an iframe (st.iframe replaces components.html in newer Streamlit)."""
    if hasattr(st, "iframe"):
        st.iframe(html, height=720)
    else:
        components.html(html, height=720, scrolling=False)


def _voice_bank(payload):
    if not voice.enabled():
        return {}
    lines = voice.commentary_lines(payload)
    bar = st.progress(0.0, text="🎙 Recording the commentator…")
    bank, verr = voice.build_bank(lines, lambda d, n: bar.progress(d / max(n, 1),
                                                                    text=f"🎙 Recording the commentator… {d}/{n} lines"))
    bar.empty()
    if verr:
        st.warning(f"Commentator voice: {verr} – lines that couldn't be voiced use your browser's voice.")
    return bank


def _steer_slider() -> int:
    """Steering sensitivity in %, remembered for the session (key= keeps it between races)."""
    return st.slider("Steering sensitivity", 50, 150, 100, 10, format="%d%%", key="rm_steer",
                     help="How quickly the keys turn the wheel and how much lock they give (also scales a "
                          "gamepad stick). Lower = calmer at speed, higher = sharper. Change it in-game "
                          "with [ and ].")


def free_drive(reason: str):
    """No timing data for this session: drive the real circuit on your own instead."""
    ev = f1_data.event_schedule(year)
    row = ev[ev["RoundNumber"] == rnd]
    loc = str(row["Location"].iloc[0]) if not row.empty else ""
    country = str(row["Country"].iloc[0]) if not row.empty else ""
    lay = race_mode.find_layout(event_name, loc, country)
    st.warning(f"⚠️ **Race data not found** for {year} {event_name} · {sess_name} ({reason}).")
    if lay is None:
        st.info("This circuit's layout isn't bundled either, so there's nothing to drive here yet – pick another race.")
        st.stop()
    st.markdown(f"You can still drive the real **{lay.get('name') or event_name}** layout on your own – "
                "no rivals, just you, the lap timer and the fastest real race lap to chase.")
    with st.form("free_drive"):
        a, b, c = st.columns([2, 2, 1])
        name = a.text_input("Your name", "Rookie", max_chars=20)
        team = b.selectbox("Team", list(race_mode.SOLO_TEAMS))
        laps_n = c.number_input("Laps", 1, 20, 3)
        x1, x2, x3 = st.columns(3)
        abs_ = x1.toggle("ABS (no lock-ups)", value=False)
        tc = x2.toggle("Traction control", value=True)
        stab = x3.toggle("Stability assist", value=True)
        steer = _steer_slider()
        go_free = st.form_submit_button("🏁 Drive the track", type="primary")
    if go_free:
        st.session_state["rm_free"] = (year, rnd, sess_name, name.strip() or "Rookie", team, int(laps_n),
                                       {"abs": abs_, "tc": tc, "stab": stab, "steer": steer / 100})
    cfg_f = st.session_state.get("rm_free")
    if not cfg_f or cfg_f[:3] != (year, rnd, sess_name):
        st.stop()
    payload = race_mode.build_solo_payload(year, event_name, loc, country, cfg_f[5], cfg_f[3], cfg_f[4])
    bank = _voice_bank(payload)
    st.caption("Click the game once so it receives your keyboard. Press **F** for fullscreen.")
    _embed(race_mode.render_html(payload, False, cfg_f[6], bank))
    st.stop()


with st.spinner(f"Loading {year} R{rnd} {sess_name} timing data (first load can take ~30–60 s)…"):
    try:
        session = f1_data.load_session(year, rnd, sess_name, True)
        laps = session.laps
    except Exception as exc:
        if f1_data.is_rate_limited(exc):
            st.warning(f1_data.RATE_LIMIT_MSG)
            st.stop()
        session, laps, load_err = None, None, str(exc)
if session is None or laps is None or laps.empty:
    free_drive(load_err if session is None else "no laps in this session")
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
    steer = _steer_slider()
    go = st.form_submit_button("🏁 Build race", type="primary")

if go:
    st.session_state["rm_cfg"] = (year, rnd, sess_name, driver, int(start_lap), int(n_laps), show_ghost,
                                  {"abs": abs_, "tc": tc, "stab": stab, "steer": steer / 100})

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

bank = _voice_bank(payload)

st.caption("Click the game once so it receives your keyboard. Press **F** for fullscreen.")
_embed(race_mode.render_html(payload, cfg[6], cfg[7] if len(cfg) > 7 else None, bank))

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
        "- **Grip**: the racing line has the most grip – off it the tarmac is dusty and full of marbles. "
        "Braking while turning shares the tyre's grip, so trail-braking too hard locks a front or spins you. "
        "Tyres lose grip per kg as they're loaded, so weight rolling onto the outside tyres costs grip. "
        "Tyres also have a temperature: best at 85–110 °C, cold out of the pits, greasy when overheated.\n"
        "- **Barriers**: concrete walls on the straights (short, violent hits, you scrape along them) and tyre/"
        "TecPro barriers on the outside of corners (softer, lower g, less damage). The corner of the car that "
        "hits takes the impact, so glancing blows spin you. Big hits are shown in g, and 40 g or more ends your race.\n"
        "- **Flags** follow the real race control messages: yellow and double yellow per marshal sector (with "
        "light panels by the track), green once cleared, safety car, VSC and red flags for the whole track, "
        "and a blue flag when a leader is about to lap you. Overtake under yellow, SC or VSC and you must give the "
        "place back within 15 s or take a 5 s penalty.\n"
        "- **Pit stops** play as a cutscene: the crew jacks the car up, changes the tyres and fits a new nose or "
        "rear wing if it's damaged.\n"
        "- **Other cars** are solid. They replay their real race, but one that comes up behind you drives round "
        "you, or backs off if there's no room, then makes the time back. Run into one and you'll take damage.\n"
        "- **Run-off**: gravel bogs you down fast (dust, stones, dirty tyres for half a lap) and can beach the "
        "car (press **R** for the marshals); grass is slippery; kerbs rumble and unsettle the car. "
        "Silverstone uses the real circuit with its real gravel traps and barriers.\n"
        "- **No data yet?** If a session's timing hasn't been published, you can still drive its circuit on "
        "your own (free drive).\n"
        "- **Damage**: hit the wall or another car and you can lose the front or rear wing (less downforce on "
        "that axle), damage the suspension, or crash out.\n"
        "- **Tyres & pit stops**: tyres wear with distance and sliding. Press **B** (or answer your engineer "
        "with **Y**) to box, then pick **1** soft / **2** medium / **3** hard. The pit crew also fixes wings.\n"
        "- **Commentary & radio**: real pit stops, retirements, safety cars and penalties from the race, plus "
        "your overtakes, spins and crashes, spoken by your browser's voice. **V** toggles voices.\n"
        "- **Timing**: your lap times are compared with what the real driver did on the same lap."
    )
