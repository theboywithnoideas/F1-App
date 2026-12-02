"""Shared look & feel: colours, CSS and the Plotly template."""
import hashlib

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

F1_RED = "#E10600"
BG = "#0e1117"
PANEL = "#161a23"
GRID = "#262b36"
TEXT = "#e8e8e8"
MUTED = "#9aa0aa"

COMPOUND_COLORS = {
    "SOFT": "#DA291C",
    "MEDIUM": "#FFD12E",
    "HARD": "#F0F0EC",
    "INTERMEDIATE": "#43B02A",
    "WET": "#0067AD",
    "UNKNOWN": "#888888",
    "TEST_UNKNOWN": "#888888",
    "HYPERSOFT": "#FEB1C1",
    "ULTRASOFT": "#B24BA7",
    "SUPERSOFT": "#FC2B2A",
}

# Jolpica/Ergast constructorId -> colour (recent + common historic teams)
TEAM_COLORS = {
    "red_bull": "#3671C6",
    "ferrari": "#E8002D",
    "mercedes": "#27F4D2",
    "mclaren": "#FF8000",
    "aston_martin": "#229971",
    "alpine": "#0093CC",
    "williams": "#64C4FF",
    "rb": "#6692FF",
    "alphatauri": "#5E8FAA",
    "toro_rosso": "#469BFF",
    "haas": "#B6BABD",
    "sauber": "#52E252",
    "alfa": "#C92D4B",
    "audi": "#BB0A30",
    "cadillac": "#C5A572",
    "racing_point": "#F596C8",
    "force_india": "#F596C8",
    "renault": "#FFF500",
    "lotus_f1": "#FFB800",
    "brawn": "#B8FD6E",
    "toyota": "#CC0000",
    "bmw_sauber": "#6CD3FF",
    "honda": "#CCCCCC",
    "jordan": "#F2D100",
    "benetton": "#00A651",
    "tyrrell": "#1E3D7B",
    "lotus": "#FFD700",
    "team_lotus": "#FFD700",
    "brabham": "#0D4C92",
    "minardi": "#191919",
}


def hash_color(key: str) -> str:
    h = hashlib.md5(str(key).encode()).hexdigest()
    return f"#{h[:6]}"


def team_color(constructor_id: str | None) -> str:
    if not constructor_id:
        return "#888888"
    return TEAM_COLORS.get(constructor_id, hash_color(constructor_id))


def ensure_hash(color) -> str:
    if not color or str(color) in ("nan", "None"):
        return "#888888"
    c = str(color)
    return c if c.startswith("#") else f"#{c}"


def _register_template():
    tpl = go.layout.Template(pio.templates["plotly_dark"])
    tpl.layout.paper_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.plot_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.font = dict(family="Titillium Web, Segoe UI, sans-serif", color=TEXT)
    tpl.layout.xaxis = dict(gridcolor=GRID, zerolinecolor=GRID)
    tpl.layout.yaxis = dict(gridcolor=GRID, zerolinecolor=GRID)
    tpl.layout.margin = dict(l=10, r=10, t=40, b=10)
    tpl.layout.legend = dict(bgcolor="rgba(0,0,0,0)")
    tpl.layout.hoverlabel = dict(bgcolor=PANEL)
    pio.templates["f1"] = tpl
    pio.templates.default = "f1"


_register_template()

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Titillium+Web:wght@400;600;700;900&display=swap');
html, body, [class*="css"], .stMarkdown, .stText {{ font-family: 'Titillium Web', 'Segoe UI', sans-serif; }}
h1, h2, h3 {{ font-weight: 900 !important; letter-spacing: .3px; }}
h1 {{ border-left: 6px solid {F1_RED}; padding-left: 12px; }}
div[data-testid="stMetric"] {{
    background: {PANEL}; border: 1px solid {GRID}; border-radius: 10px; padding: 12px 16px;
}}
div[data-testid="stMetricLabel"] p {{ color: {MUTED}; text-transform: uppercase; font-size: .78rem; letter-spacing: .6px; }}
.f1-card {{
    background: {PANEL}; border: 1px solid {GRID}; border-radius: 12px; padding: 14px 18px; margin-bottom: 10px;
}}
.f1-card .label {{ color: {MUTED}; font-size: .78rem; text-transform: uppercase; letter-spacing: .6px; }}
.f1-card .big {{ font-size: 1.6rem; font-weight: 900; line-height: 1.2; }}
.f1-pill {{ display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .8rem; font-weight: 700; }}
.podium {{ text-align:center; background:{PANEL}; border:1px solid {GRID}; border-radius:12px; padding:14px 8px; }}
.podium .pos {{ font-size: 2.2rem; font-weight: 900; }}
.podium .name {{ font-size: 1.1rem; font-weight: 700; }}
.podium .team {{ color:{MUTED}; font-size:.85rem; }}
.news a {{ color: {TEXT}; text-decoration: none; font-weight: 600; }}
.news a:hover {{ color: {F1_RED}; }}
.news .meta {{ color: {MUTED}; font-size: .78rem; }}
.teamstripe {{ display:inline-block; width:4px; height:1em; margin-right:8px; vertical-align:middle; border-radius:2px; }}
</style>
"""


def apply_style():
    st.markdown(CSS, unsafe_allow_html=True)


def pill(text: str, color: str, fg: str = "#000") -> str:
    return f'<span class="f1-pill" style="background:{color};color:{fg}">{text}</span>'


def card(label: str, value: str, sub: str = "", accent: str = F1_RED) -> str:
    return (
        f'<div class="f1-card" style="border-left:4px solid {accent}">'
        f'<div class="label">{label}</div><div class="big">{value}</div>'
        f'<div style="color:{MUTED}">{sub}</div></div>'
    )
