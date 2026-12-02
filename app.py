"""F1 Arcade Dashboard – entry point.

Run with:  streamlit run app.py
"""
import streamlit as st

st.set_page_config(page_title="F1 Arcade Dashboard", page_icon="🏎️", layout="wide",
                   initial_sidebar_state="expanded")

from src.theme import apply_style  # noqa: E402  (must come after set_page_config)

apply_style()

pages = {
    "Overview": [
        st.Page("views/home.py", title="Home", icon="🏠", default=True),
        st.Page("views/calendar.py", title="Calendar & Weather", icon="📅"),
        st.Page("views/news.py", title="News", icon="📰"),
    ],
    "Race weekend": [
        st.Page("views/live.py", title="Live Timing", icon="🔴"),
        st.Page("views/session.py", title="Session Analysis", icon="🏁"),
        st.Page("views/telemetry.py", title="Telemetry Lab", icon="📈"),
        st.Page("views/replay.py", title="Race Replay", icon="🎬"),
        st.Page("views/race_mode.py", title="Race Mode (play)", icon="🎮"),
    ],
    "Championship": [
        st.Page("views/standings.py", title="Standings", icon="🏆"),
        st.Page("views/drivers.py", title="Drivers", icon="👤"),
        st.Page("views/history.py", title="History & Records", icon="📚"),
    ],
}

nav = st.navigation(pages)
st.sidebar.caption(
    "Data: [FastF1](https://docs.fastf1.dev) · [Jolpica-F1](https://github.com/jolpica/jolpica-f1) · "
    "[OpenF1](https://openf1.org) · [Open-Meteo](https://open-meteo.com) · Wikipedia · news RSS.  \n"
    "Unofficial fan project, not associated with Formula 1."
)
nav.run()
