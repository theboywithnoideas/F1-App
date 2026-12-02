# 🏎️ F1 Arcade Dashboard

A Formula 1 dashboard built with Streamlit. It pulls together several free, public F1 data sources so you can follow
a live session, take apart any race since 2018 lap by lap, and look back over every season since 1950.

## Features

| Page | What you get |
|---|---|
| 🏠 **Home** | Countdown to the next session, weekend schedule in your time zone, race-weekend weather forecast, championship leader and top 10, last race podium with fastest lap / biggest climber / retirements, latest headlines |
| 📅 **Calendar & Weather** | Season map on a globe, every session time, circuit info and photo from Wikipedia, 16-day forecast for upcoming races, past winners, **export every session to your calendar (.ics)**. Any season back to 1950 |
| 📰 **News** | Combined headlines from Formula1.com, Motorsport.com, Autosport, BBC Sport, The Race and RaceFans, with search |
| 🔴 **Live Timing** | Live leaderboard (gaps, intervals, last/best lap, sectors, tyre and tyre age), live car positions on a track map, weather, race-control messages, **team radio audio**, pit stops. Auto-refreshes. Also replays any session since 2023 |
| 🏁 **Session Analysis** | Results with team colours, places gained, quali gap to pole, lap-time charts and race-pace violins, position changes, gap to leader, tyre strategy, **tyre degradation per compound**, pit-stop times, best sectors and ideal lap, speed traps, weather, flags and safety cars |
| 📈 **Telemetry Lab** | Compare up to 6 drivers' fastest (or any) lap: speed, throttle, brake, gear, RPM, DRS and **delta time**, with corners marked. Track maps coloured by speed or gear, **minisector dominance map**, CSV export |
| 🎬 **Race Replay** | Animated replay of real car GPS positions with a live leaderboard, play/pause/scrub, choose laps and speed |
| 🎮 **Race Mode** | Drive any race since 2018 in 3D: the real circuit (with elevation) and the other 19 cars replaying exactly what they did that day. Standing start with lights, chase/cockpit/TV cameras, speed-based grip and downforce, live position and gaps, lap times compared with the real driver, engine sound, keyboard or gamepad |
| 🏆 **Standings** | Driver and constructor tables, points progression, results heatmap, **teammate head-to-heads** (quali, race, points), **title calculator** showing who can still win |
| 👤 **Drivers** | Wikipedia bio and photo, career totals (titles, wins, podiums, poles, fastest laps, DNFs, rates), season-by-season charts, grid vs finish, record at every circuit, full results with CSV export |
| 📚 **History & Records** | All champions since 1950, most titles by driver, team and nationality, every circuit on a map with its winners, browse any season |

## Data sources (all free)

- **[FastF1](https://docs.fastf1.dev)**: official F1 live-timing archive (laps, telemetry, GPS, weather, race control) from 2018
- **[Jolpica-F1](https://github.com/jolpica/jolpica-f1)**: the Ergast-compatible API (results, standings, calendars, pit stops) from 1950
- **[OpenF1](https://openf1.org)**: live and historical timing, positions, team radio, from 2023
- **[Open-Meteo](https://open-meteo.com)**: weather forecasts for each circuit
- **Wikipedia REST API**: driver and circuit bios and photos
- **RSS feeds**: F1 news

## Run it locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

The first time you load a session, FastF1 downloads it (about 30–60 s) and saves it in `cache/`. After that it loads in seconds.

### Optional: real-time OpenF1 during live sessions

OpenF1 only gives real-time data **while a session is running** to account holders. Everything else is free. If you have
an account, create `.streamlit/secrets.toml`:

```toml
OPENF1_USERNAME = "you@example.com"
OPENF1_PASSWORD = "your-password"
```

## Deploy free on Streamlit Community Cloud

1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io), click **New app**, pick this repo and choose `app.py` as the main file.
3. Optionally add the OpenF1 secrets in the app's **Settings → Secrets**.

## Project layout

```
app.py              # entry point + navigation
views/              # one file per page
src/
  f1_data.py        # FastF1 loading, telemetry, replay frames
  jolpica.py        # Jolpica/Ergast API client
  openf1.py         # OpenF1 API client
  web.py            # news RSS, Open-Meteo, Wikipedia
  charts.py         # Plotly figures
  theme.py          # colours, CSS, Plotly template
  ui.py             # shared sidebar widgets
.streamlit/config.toml
```

*Unofficial fan project. Not associated with Formula 1 companies. F1, FORMULA ONE and related marks are trademarks of
Formula One Licensing B.V.*
