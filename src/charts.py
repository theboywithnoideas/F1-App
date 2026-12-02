"""Plotly figure builders."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.f1_data import fmt_laptime, rotate, td_seconds
from src.theme import COMPOUND_COLORS, F1_RED, GRID, MUTED, team_color


def _square(fig: go.Figure, height: int = 520) -> go.Figure:
    fig.update_xaxes(visible=False, scaleanchor="y", scaleratio=1)
    fig.update_yaxes(visible=False)
    fig.update_layout(height=height, showlegend=True)
    return fig


# --------------------------------------------------------------------------- track maps
def track_map(tel: pd.DataFrame, color_by: str = "Speed", rotation: float = 0, corners=None,
              title: str = "") -> go.Figure:
    xy = rotate(tel[["X", "Y"]].to_numpy(), rotation)
    vals = tel[color_by].to_numpy()
    discrete = color_by == "nGear"
    fig = go.Figure()
    fig.add_trace(go.Scattergl(x=xy[:, 0], y=xy[:, 1], mode="lines",
                               line=dict(color="#333", width=14), hoverinfo="skip", showlegend=False))
    fig.add_trace(
        go.Scattergl(
            x=xy[:, 0], y=xy[:, 1], mode="markers",
            marker=dict(
                color=vals, size=6,
                colorscale="Turbo" if not discrete else
                [[i / 7, c] for i, c in enumerate(
                    ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725", "#f89540", "#e16462", "#b12a90"])],
                cmin=1 if discrete else None, cmax=8 if discrete else None,
                colorbar=dict(title=color_by, thickness=12),
            ),
            customdata=np.stack([tel["Speed"], tel["nGear"], tel["Throttle"], tel["Distance"]], axis=1),
            hovertemplate="Speed %{customdata[0]:.0f} km/h<br>Gear %{customdata[1]}<br>"
                          "Throttle %{customdata[2]:.0f}%<br>Dist %{customdata[3]:.0f} m<extra></extra>",
            showlegend=False,
        )
    )
    _add_corners(fig, corners, rotation)
    fig.update_layout(title=title)
    return _square(fig)


def _add_corners(fig, corners, rotation):
    if corners is None or corners.empty:
        return
    cxy = rotate(corners[["X", "Y"]].to_numpy(), rotation)
    offset = 500
    ang = np.deg2rad(corners["Angle"].to_numpy())
    off = rotate(np.stack([offset * np.cos(ang), offset * np.sin(ang)], axis=1), rotation)
    labels = [f"{int(n)}{l or ''}" for n, l in zip(corners["Number"], corners["Letter"].fillna(""))]
    fig.add_trace(
        go.Scatter(x=cxy[:, 0] + off[:, 0], y=cxy[:, 1] + off[:, 1], mode="markers+text", text=labels,
                   textfont=dict(size=10, color="#fff"), marker=dict(size=16, color="#444"),
                   hoverinfo="skip", showlegend=False)
    )


def dominance_map(ref: pd.DataFrame, ms: np.ndarray, fastest: pd.Series, colors: dict, rotation: float,
                  corners=None) -> go.Figure:
    xy = rotate(ref[["X", "Y"]].to_numpy(), rotation)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xy[:, 0], y=xy[:, 1], mode="lines", line=dict(color="#333", width=16),
                             hoverinfo="skip", showlegend=False))
    shown = set()
    for sec in np.unique(ms):
        idx = np.where(ms == sec)[0]
        if len(idx) == 0:
            continue
        idx = np.append(idx, min(idx[-1] + 1, len(xy) - 1))
        drv = fastest.get(sec)
        fig.add_trace(go.Scatter(
            x=xy[idx, 0], y=xy[idx, 1], mode="lines", line=dict(color=colors.get(drv, "#888"), width=8),
            name=drv, legendgroup=drv, showlegend=drv not in shown,
            hovertemplate=f"Minisector {sec + 1}: {drv}<extra></extra>"))
        shown.add(drv)
    _add_corners(fig, corners, rotation)
    fig.update_layout(title="Track dominance (fastest average speed per minisector)")
    return _square(fig)


# --------------------------------------------------------------------------- telemetry
def telemetry_compare(tels: dict[str, pd.DataFrame], colors: dict, delta=None, corners=None) -> go.Figure:
    rows = ["Speed (km/h)", "Throttle (%)", "Brake", "Gear", "RPM", "DRS"]
    if delta is not None:
        rows.insert(1, "Δ time (s)")
    heights = [0.3] + [0.7 / (len(rows) - 1)] * (len(rows) - 1)
    fig = make_subplots(rows=len(rows), cols=1, shared_xaxes=True, vertical_spacing=0.02,
                        row_heights=heights, subplot_titles=None)
    cols = {"Speed (km/h)": "Speed", "Throttle (%)": "Throttle", "Brake": "Brake", "Gear": "nGear",
            "RPM": "RPM", "DRS": "DRS"}
    for code, tel in tels.items():
        for i, r in enumerate(rows, start=1):
            if r == "Δ time (s)":
                continue
            col = cols[r]
            if col not in tel:
                continue
            y = tel[col].astype(float)
            if col == "DRS":
                y = (y >= 10).astype(int)
            fig.add_trace(go.Scatter(x=tel["Distance"], y=y, name=code, legendgroup=code, showlegend=i == 1,
                                     line=dict(color=colors[code], width=1.6),
                                     hovertemplate=f"{code} %{{y:.0f}}<extra></extra>"), row=i, col=1)
    if delta is not None:
        d_series, ref_tel, comp_code, ref_code = delta
        fig.add_trace(go.Scatter(x=ref_tel["Distance"], y=d_series, name=f"Δ {comp_code} vs {ref_code}",
                                 line=dict(color=colors[comp_code], width=1.6), showlegend=False,
                                 hovertemplate="Δ %{y:+.3f}s<extra></extra>"), row=2, col=1)
        fig.add_hline(y=0, line=dict(color=MUTED, dash="dot"), row=2, col=1)
    for i, r in enumerate(rows, start=1):
        fig.update_yaxes(title_text=r, row=i, col=1, title_font=dict(size=11))
    if corners is not None and not corners.empty:
        for _, c in corners.iterrows():
            fig.add_vline(x=c["Distance"], line=dict(color=GRID, width=1, dash="dot"))
        fig.update_xaxes(tickvals=corners["Distance"],
                         ticktext=[f"T{int(n)}{l or ''}" for n, l in zip(corners["Number"],
                                                                        corners["Letter"].fillna(""))],
                         row=len(rows), col=1)
    fig.update_layout(height=230 + 150 * len(rows), hovermode="x unified",
                      legend=dict(orientation="h", y=1.02, x=0))
    return fig


# --------------------------------------------------------------------------- race analysis
def lap_times(laps: pd.DataFrame, drivers: list[str], colors: dict) -> go.Figure:
    fig = go.Figure()
    for d in drivers:
        dl = laps[laps["Driver"] == d].copy()
        dl["s"] = td_seconds(dl["LapTime"])
        fig.add_trace(go.Scatter(
            x=dl["LapNumber"], y=dl["s"], mode="lines+markers", name=d,
            line=dict(color=colors.get(d, "#888"), width=1.5),
            marker=dict(size=7, color=[COMPOUND_COLORS.get(str(c), "#888") for c in dl["Compound"]],
                        line=dict(color=colors.get(d, "#888"), width=1.5)),
            customdata=np.stack([dl["Compound"].astype(str), dl["TyreLife"].fillna(0),
                                 dl["s"].map(fmt_laptime)], axis=1),
            hovertemplate=f"{d} L%{{x}} %{{customdata[2]}}<br>%{{customdata[0]}} (%{{customdata[1]:.0f}} laps)"
                          "<extra></extra>"))
    fig.update_layout(title="Lap times (marker = tyre compound)", xaxis_title="Lap", yaxis_title="Seconds",
                      height=480, hovermode="closest")
    return fig


def pace_distribution(laps: pd.DataFrame, drivers: list[str], colors: dict) -> go.Figure:
    fig = go.Figure()
    for d in drivers:
        s = td_seconds(laps[laps["Driver"] == d]["LapTime"]).dropna()
        if s.empty:
            continue
        fig.add_trace(go.Violin(y=s, name=d, line_color=colors.get(d, "#888"), box_visible=True,
                                meanline_visible=True, points="all", pointpos=0, jitter=0.3,
                                marker=dict(size=3), spanmode="hard"))
    fig.update_layout(title="Race pace distribution (quick laps, no pit in/out)", yaxis_title="Seconds",
                      showlegend=False, height=480)
    return fig


def position_changes(laps: pd.DataFrame, colors: dict, order: list[str]) -> go.Figure:
    fig = go.Figure()
    for d in order:
        dl = laps[laps["Driver"] == d]
        if dl.empty:
            continue
        fig.add_trace(go.Scatter(x=dl["LapNumber"], y=dl["Position"], mode="lines", name=d,
                                 line=dict(color=colors.get(d, "#888"), width=2),
                                 hovertemplate=f"{d} L%{{x}}: P%{{y}}<extra></extra>"))
        last = dl.iloc[-1]
        fig.add_annotation(x=last["LapNumber"], y=last["Position"], text=d, showarrow=False, xanchor="left",
                           xshift=6, font=dict(size=10, color=colors.get(d, "#888")))
    fig.update_yaxes(autorange="reversed", dtick=1, title="Position")
    fig.update_layout(title="Position changes", xaxis_title="Lap", height=620, showlegend=False)
    return fig


def gap_to_leader(laps: pd.DataFrame, colors: dict, order: list[str]) -> go.Figure:
    df = laps[["Driver", "LapNumber", "Time"]].dropna().copy()
    df["t"] = td_seconds(df["Time"])
    leader = df.groupby("LapNumber")["t"].min()
    df["gap"] = df["t"] - df["LapNumber"].map(leader)
    fig = go.Figure()
    for d in order:
        dl = df[df["Driver"] == d]
        fig.add_trace(go.Scatter(x=dl["LapNumber"], y=dl["gap"], name=d, mode="lines",
                                 line=dict(color=colors.get(d, "#888"), width=1.8),
                                 hovertemplate=f"{d} L%{{x}}: +%{{y:.1f}}s<extra></extra>"))
    fig.update_yaxes(autorange="reversed", title="Gap to leader (s)")
    fig.update_layout(title="Gap to leader", xaxis_title="Lap", height=520)
    return fig


def tyre_strategy(stints: pd.DataFrame, order: list[str]) -> go.Figure:
    fig = go.Figure()
    shown = set()
    for d in order:
        ds = stints[stints["Driver"] == d].sort_values("Stint")
        for _, s in ds.iterrows():
            comp = str(s["Compound"])
            fig.add_trace(go.Bar(
                y=[d], x=[s["Laps"]], base=[s["StartLap"] - 1], orientation="h",
                marker=dict(color=COMPOUND_COLORS.get(comp, "#888"), line=dict(color="#000", width=1)),
                name=comp, legendgroup=comp, showlegend=comp not in shown,
                hovertemplate=f"{d} stint {int(s['Stint']) if pd.notna(s['Stint']) else '?'}: {comp}<br>"
                              f"Laps {int(s['StartLap'])}–{int(s['EndLap'])} ({int(s['Laps'])})"
                              f"{'' if s['FreshTyre'] else ' · used set'}<extra></extra>"))
            shown.add(comp)
    fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(order)))
    fig.update_layout(barmode="overlay", title="Tyre strategy", xaxis_title="Lap",
                      height=max(400, 26 * len(order) + 120), legend=dict(orientation="h", y=1.05))
    return fig


def weather_chart(w: pd.DataFrame) -> go.Figure:
    t = td_seconds(w["Time"]) / 60
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        subplot_titles=("Temperatures (°C)", "Humidity (%) & rain", "Wind speed (m/s)"))
    fig.add_trace(go.Scatter(x=t, y=w["TrackTemp"], name="Track", line=dict(color=F1_RED)), 1, 1)
    fig.add_trace(go.Scatter(x=t, y=w["AirTemp"], name="Air", line=dict(color="#64C4FF")), 1, 1)
    fig.add_trace(go.Scatter(x=t, y=w["Humidity"], name="Humidity", line=dict(color="#9aa0aa")), 2, 1)
    rain = w["Rainfall"].astype(bool)
    if rain.any():
        fig.add_trace(go.Bar(x=t[rain], y=[100] * rain.sum(), name="Rain", marker_color="rgba(0,103,173,.4)"),
                      2, 1)
    fig.add_trace(go.Scatter(x=t, y=w["WindSpeed"], name="Wind", line=dict(color="#FFD12E")), 3, 1)
    fig.update_xaxes(title_text="Session time (min)", row=3, col=1)
    fig.update_layout(height=620)
    return fig


def quali_gaps(fastest: pd.DataFrame) -> go.Figure:
    pole = fastest["s"].min()
    fastest = fastest.assign(gap=fastest["s"] - pole).sort_values("gap")
    fig = go.Figure(go.Bar(
        y=fastest["Driver"], x=fastest["gap"], orientation="h", marker_color=fastest["color"],
        text=[f"+{g:.3f}" if g else fmt_laptime(pole) for g in fastest["gap"]], textposition="outside",
        hovertemplate="%{y}: +%{x:.3f}s<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(title="Gap to fastest lap", xaxis_title="Seconds", height=max(380, 24 * len(fastest) + 100))
    return fig


def bar_ranked(df: pd.DataFrame, x: str, y: str, colors, title: str, fmt: str = "{:.1f}",
               ascending: bool = False) -> go.Figure:
    df = df.sort_values(x, ascending=ascending)
    fig = go.Figure(go.Bar(y=df[y], x=df[x], orientation="h", marker_color=colors(df) if callable(colors) else colors,
                           text=[fmt.format(v) for v in df[x]], textposition="outside",
                           hovertemplate="%{y}: %{x}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(title=title, height=max(360, 24 * len(df) + 100))
    return fig


# --------------------------------------------------------------------------- standings
def points_progression(prog: pd.DataFrame, top_n: int = 10) -> go.Figure:
    final = prog.groupby("driverId")["cumPoints"].max().sort_values(ascending=False)
    keep = final.head(top_n).index
    fig = go.Figure()
    for did in keep:
        d = prog[prog["driverId"] == did]
        fig.add_trace(go.Scatter(x=d["round"], y=d["cumPoints"], name=d["code"].iloc[0], mode="lines+markers",
                                 line=dict(color=team_color(d["constructorId"].iloc[-1]), width=2),
                                 marker=dict(size=5), customdata=d["raceName"],
                                 hovertemplate=f"{d['driver'].iloc[0]}<br>R%{{x}} %{{customdata}}: "
                                               "%{y:.0f} pts<extra></extra>"))
    fig.update_layout(title="Championship points progression", xaxis_title="Round", yaxis_title="Points",
                      height=520, hovermode="x unified")
    return fig


def constructor_progression(prog: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    for cid, d in prog.groupby("constructorId"):
        fig.add_trace(go.Scatter(x=d["round"], y=d["cumPoints"], name=d["constructor"].iloc[0], mode="lines",
                                 line=dict(color=team_color(cid), width=2.5)))
    fig.update_layout(title="Constructors' points progression", xaxis_title="Round", yaxis_title="Points",
                      height=480, hovermode="x unified")
    return fig


def results_heatmap(res: pd.DataFrame, order: list[str]) -> go.Figure:
    piv = res.pivot_table(index="code", columns="round", values="position", aggfunc="first").reindex(order)
    status = res.pivot_table(index="code", columns="round", values="positionText", aggfunc="first").reindex(order)
    names = res.drop_duplicates("round").set_index("round")["raceName"].str.replace(" Grand Prix", "")
    fig = go.Figure(go.Heatmap(
        z=piv.values, x=[names.get(c, c) for c in piv.columns], y=piv.index, text=status.values,
        texttemplate="%{text}", colorscale=[[0, "#FFD700"], [0.1, "#3ddc84"], [0.5, "#2a4d69"], [1, "#1a1c24"]],
        zmin=1, zmax=20, showscale=False, hovertemplate="%{y} @ %{x}: %{text}<extra></extra>"))
    fig.update_layout(title="Finishing positions by race", height=max(420, 24 * len(order) + 140))
    fig.update_xaxes(tickangle=-45)
    return fig


def bar_simple(x, y, color=F1_RED, title="", horizontal=False, text=None, height=420):
    fig = go.Figure(go.Bar(x=y if horizontal else x, y=x if horizontal else y, orientation="h" if horizontal else "v",
                           marker_color=color, text=text, textposition="outside"))
    if horizontal:
        fig.update_yaxes(autorange="reversed")
    fig.update_layout(title=title, height=height)
    return fig


def circuit_globe(df: pd.DataFrame, highlight_round: int | None = None) -> go.Figure:
    colors = [F1_RED if r == highlight_round else "#ffffff" for r in df["round"]]
    fig = go.Figure(go.Scattergeo(
        lon=df["lon"], lat=df["lat"], mode="markers+text",
        text=df["round"].astype(str), textposition="top center", textfont=dict(color="#fff", size=10),
        marker=dict(size=[14 if r == highlight_round else 8 for r in df["round"]], color=colors,
                    line=dict(color=F1_RED, width=1)),
        customdata=np.stack([df["raceName"], df["locality"], df["country"]], axis=1),
        hovertemplate="R%{text} %{customdata[0]}<br>%{customdata[1]}, %{customdata[2]}<extra></extra>"))
    fig.add_trace(go.Scattergeo(lon=df["lon"], lat=df["lat"], mode="lines",
                                line=dict(color="rgba(225,6,0,.35)", width=1), hoverinfo="skip"))
    fig.update_geos(projection_type="natural earth", showcountries=True, countrycolor="#333",
                    showland=True, landcolor="#1a1c24", showocean=True, oceancolor="#0e1117",
                    coastlinecolor="#444", bgcolor="rgba(0,0,0,0)")
    fig.update_layout(height=460, showlegend=False, margin=dict(l=0, r=0, t=10, b=0))
    return fig


def replay_figure(track_xy: np.ndarray, grid: np.ndarray, cars: dict, colors: dict, rotation: float,
                  t_offset: float, frame_ms: int = 120) -> go.Figure:
    codes = list(cars)
    txy = rotate(track_xy, rotation)

    def frame_data(i):
        xs, ys = [], []
        for c in codes:
            p = rotate(np.array([[cars[c]["x"][i], cars[c]["y"][i]]]), rotation)[0]
            xs.append(p[0])
            ys.append(p[1])
        return xs, ys

    def leaderboard(i):
        rows = []
        for c in codes:
            if np.isnan(cars[c]["x"][i]) and cars[c]["completed"][i] == 0:
                continue
            rows.append((-cars[c]["completed"][i], cars[c]["last_cross"][i], c))
        rows.sort()
        lap = max((-r[0] for r in rows), default=0)
        lines = [f"<b>LAP {min(lap + 1, int(max(v['completed'].max() for v in cars.values())))}</b>"]
        lines += [f"<span style='color:{colors.get(c, '#fff')}'>■</span> {n + 1:>2}. {c}"
                  for n, (_, _, c) in enumerate(rows)]
        return "<br>".join(lines)

    x0, y0 = frame_data(0)
    marker = dict(size=14, color=[colors.get(c, "#888") for c in codes], line=dict(color="#000", width=1))
    fig = go.Figure(
        data=[
            go.Scatter(x=txy[:, 0], y=txy[:, 1], mode="lines", line=dict(color="#444", width=10),
                       hoverinfo="skip", showlegend=False),
            go.Scatter(x=x0, y=y0, mode="markers+text", text=codes, textposition="top center",
                       textfont=dict(size=9, color="#fff"), marker=marker, hoverinfo="text", showlegend=False),
        ],
    )
    frames, steps = [], []
    for i in range(len(grid)):
        xs, ys = frame_data(i)
        name = str(i)
        frames.append(go.Frame(
            data=[go.Scatter(x=xs, y=ys)], traces=[1], name=name,
            layout=go.Layout(annotations=[dict(text=leaderboard(i), x=1.0, y=1.0, xref="paper", yref="paper",
                                               xanchor="left", yanchor="top", align="left", showarrow=False,
                                               font=dict(family="Consolas, monospace", size=11),
                                               bgcolor="rgba(22,26,35,.85)", bordercolor=GRID, borderpad=6)])))
        mins = (grid[i] - t_offset) / 60
        steps.append(dict(method="animate", label=f"{mins:.0f}′",
                          args=[[name], dict(mode="immediate", frame=dict(duration=0, redraw=False),
                                             transition=dict(duration=0))]))
    fig.frames = frames
    play = dict(frame=dict(duration=frame_ms, redraw=False), transition=dict(duration=frame_ms * 0.9,
                                                                            easing="linear"),
                fromcurrent=True, mode="immediate")
    fig.update_layout(
        height=640, margin=dict(l=10, r=170, t=30, b=10),
        annotations=frames[0].layout.annotations if frames else None,
        updatemenus=[dict(type="buttons", direction="left", x=0, y=-0.02, xanchor="left", yanchor="top",
                          buttons=[dict(label="▶ Play", method="animate", args=[None, play]),
                                   dict(label="⏸ Pause", method="animate",
                                        args=[[None], dict(mode="immediate", frame=dict(duration=0))])])],
        sliders=[dict(active=0, steps=steps, x=0.12, len=0.88, y=-0.02, pad=dict(t=0),
                      currentvalue=dict(prefix="Race time ", font=dict(color=MUTED)))],
    )
    fig.update_xaxes(visible=False, scaleanchor="y", scaleratio=1)
    fig.update_yaxes(visible=False)
    return fig
