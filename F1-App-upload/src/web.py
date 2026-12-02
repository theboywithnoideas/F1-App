"""Other free web sources: news RSS, Open-Meteo weather, Wikipedia summaries."""
from __future__ import annotations

import email.utils
import re
import urllib.parse
import xml.etree.ElementTree as ET

import pandas as pd
import requests
import streamlit as st

_http = requests.Session()
_http.headers["User-Agent"] = "F1-Dashboard/2.0 (+https://github.com/theboywithnoideas/F1-App)"

NEWS_FEEDS = {
    "Formula1.com": "https://www.formula1.com/en/latest/all.xml",
    "Motorsport.com": "https://www.motorsport.com/rss/f1/news/",
    "Autosport": "https://www.autosport.com/rss/f1/news/",
    "BBC Sport": "https://feeds.bbci.co.uk/sport/formula1/rss.xml",
    "The Race": "https://www.the-race.com/category/formula-1/feed/",
    "RaceFans": "https://www.racefans.net/feed/",
}

WEATHER_CODES = {
    0: ("Clear", "☀️"), 1: ("Mainly clear", "🌤️"), 2: ("Partly cloudy", "⛅"), 3: ("Overcast", "☁️"),
    45: ("Fog", "🌫️"), 48: ("Rime fog", "🌫️"), 51: ("Light drizzle", "🌦️"), 53: ("Drizzle", "🌦️"),
    55: ("Heavy drizzle", "🌧️"), 61: ("Light rain", "🌦️"), 63: ("Rain", "🌧️"), 65: ("Heavy rain", "🌧️"),
    66: ("Freezing rain", "🌧️"), 67: ("Freezing rain", "🌧️"), 71: ("Light snow", "🌨️"), 73: ("Snow", "🌨️"),
    75: ("Heavy snow", "❄️"), 80: ("Rain showers", "🌦️"), 81: ("Rain showers", "🌧️"),
    82: ("Violent showers", "⛈️"), 95: ("Thunderstorm", "⛈️"), 96: ("Thunderstorm + hail", "⛈️"),
    99: ("Thunderstorm + hail", "⛈️"),
}


def _strip_html(s: str | None) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


@st.cache_data(ttl=900, show_spinner=False)
def news(sources: tuple[str, ...] = tuple(NEWS_FEEDS)) -> pd.DataFrame:
    rows = []
    for name in sources:
        url = NEWS_FEEDS.get(name)
        if not url:
            continue
        try:
            r = _http.get(url, timeout=10)
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception:
            continue
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title or not link:
                continue
            published = item.findtext("pubDate")
            try:
                ts = pd.Timestamp(email.utils.parsedate_to_datetime(published)).tz_convert("UTC")
            except Exception:
                ts = pd.NaT
            img = None
            enc = item.find("enclosure")
            if enc is not None and "image" in (enc.get("type") or "image"):
                img = enc.get("url")
            for child in item:
                if child.tag.endswith("thumbnail") or child.tag.endswith("content"):
                    img = img or child.get("url")
            rows.append(
                {
                    "source": name,
                    "title": title,
                    "link": link,
                    "published": ts,
                    "summary": _strip_html(item.findtext("description"))[:240],
                    "image": img,
                }
            )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.drop_duplicates("title").sort_values("published", ascending=False, na_position="last")


@st.cache_data(ttl=1800, show_spinner=False)
def forecast(lat: float, lon: float) -> pd.DataFrame:
    """16-day daily forecast from Open-Meteo (free, no key)."""
    try:
        r = _http.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,wind_speed_10m_max",
                "timezone": "auto",
                "forecast_days": 16,
            },
            timeout=10,
        )
        r.raise_for_status()
        d = r.json()["daily"]
    except Exception:
        return pd.DataFrame()
    df = pd.DataFrame(d)
    df["date"] = pd.to_datetime(df["time"]).dt.date
    df["desc"] = df["weather_code"].map(lambda c: WEATHER_CODES.get(int(c), ("?", "❔"))[0])
    df["icon"] = df["weather_code"].map(lambda c: WEATHER_CODES.get(int(c), ("?", "❔"))[1])
    return df


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def wiki_summary(wiki_url: str | None) -> dict:
    """Wikipedia REST summary (title, extract, thumbnail) for an en.wikipedia URL."""
    if not wiki_url or "wikipedia.org/wiki/" not in wiki_url:
        return {}
    title = wiki_url.split("/wiki/", 1)[1]
    title = urllib.parse.quote(urllib.parse.unquote(title), safe="")
    try:
        r = _http.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}", timeout=10)
        r.raise_for_status()
        d = r.json()
    except Exception:
        return {}
    return {
        "title": d.get("title"),
        "extract": d.get("extract"),
        "image": (d.get("thumbnail") or {}).get("source"),
        "url": (d.get("content_urls") or {}).get("desktop", {}).get("page", wiki_url),
    }
