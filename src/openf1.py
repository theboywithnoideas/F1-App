"""OpenF1 API client (https://openf1.org) – live & historical timing since 2023.

Historical data is free. Real-time data *during* a live session requires an
OpenF1 account: set OPENF1_USERNAME / OPENF1_PASSWORD as environment variables
or in .streamlit/secrets.toml and the app will fetch an access token.
"""
from __future__ import annotations

import os
import time

import pandas as pd
import requests
import streamlit as st

BASE = "https://api.openf1.org/v1"
_http = requests.Session()
_http.headers["User-Agent"] = "F1-Dashboard/2.0 (+https://github.com/theboywithnoideas/F1-App)"


class OpenF1Error(RuntimeError):
    pass


def _secret(name: str) -> str | None:
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name)


@st.cache_data(ttl=3000, show_spinner=False)
def _token(username: str, password: str) -> str | None:
    try:
        r = requests.post(
            "https://api.openf1.org/token",
            data={"username": username, "password": password},
            timeout=15,
        )
        r.raise_for_status()
        return r.json().get("access_token")
    except Exception:
        return None


def has_credentials() -> bool:
    return bool(_secret("OPENF1_USERNAME") and _secret("OPENF1_PASSWORD"))


def _headers() -> dict:
    user, pwd = _secret("OPENF1_USERNAME"), _secret("OPENF1_PASSWORD")
    if user and pwd:
        tok = _token(user, pwd)
        if tok:
            return {"Authorization": f"Bearer {tok}"}
    return {}


def get(endpoint: str, **params) -> pd.DataFrame:
    """GET an OpenF1 endpoint. Filters like date>X are passed as 'date>': value."""
    query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
    url = f"{BASE}/{endpoint}" + (f"?{query}" if query else "")
    for attempt in range(3):
        try:
            r = _http.get(url, headers=_headers(), timeout=20)
        except requests.RequestException as exc:
            if attempt == 2:
                raise OpenF1Error(str(exc)) from exc
            time.sleep(1)
            continue
        if r.status_code == 429:
            time.sleep(1.2 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            raise OpenF1Error(
                "OpenF1 requires an account for real-time data while a session is live. "
                "Add OPENF1_USERNAME and OPENF1_PASSWORD to .streamlit/secrets.toml."
            )
        if r.status_code == 404:
            return pd.DataFrame()
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):  # error payload
            detail = data.get("detail") or data.get("error") or str(data)
            raise OpenF1Error(str(detail))
        return pd.DataFrame(data)
    raise OpenF1Error("OpenF1 rate limit hit, try again in a few seconds.")


@st.cache_data(ttl=600, show_spinner=False)
def meetings(year: int) -> pd.DataFrame:
    return get("meetings", year=year)


@st.cache_data(ttl=600, show_spinner=False)
def sessions(meeting_key) -> pd.DataFrame:
    return get("sessions", meeting_key=meeting_key)


@st.cache_data(ttl=60, show_spinner=False)
def latest_session() -> pd.DataFrame:
    return get("sessions", session_key="latest")


@st.cache_data(ttl=600, show_spinner=False)
def drivers(session_key) -> pd.DataFrame:
    df = get("drivers", session_key=session_key)
    if not df.empty:
        df = df.drop_duplicates("driver_number", keep="last")
    return df


def latest_per_driver(df: pd.DataFrame, sort_col: str = "date") -> pd.DataFrame:
    if df.empty or "driver_number" not in df:
        return df
    return df.sort_values(sort_col).groupby("driver_number").tail(1)
