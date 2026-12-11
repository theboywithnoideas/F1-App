"""Race Mode commentator voice via Fish Audio (https://fish.audio).

The game runs in the browser and can't call Python mid-race, and the API key must never reach the browser.
So when a race is built, we list every line the commentator can say in *that* race (real names, real pit
stops/retirements/flags, your positions), voice them with Fish Audio on the server, and save the MP3s in
./static/voice (served by Streamlit at app/static/voice/). Clips are cached by text, so a line is only ever
paid for once. Lines that aren't pre-voiced fall back to the browser's own voice.

Secrets (.streamlit/secrets.toml or the Streamlit Cloud "Secrets" box):
    FISH_API_KEY = "..."            # required to enable the voice
    FISH_VOICE_ID = "..."           # optional, defaults to the voice below
    FISH_MODEL = "s1"               # optional Fish model header
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import os
import re
from pathlib import Path

import requests

VOICE_DIR = Path(__file__).resolve().parent.parent / "static" / "voice"
DEFAULT_VOICE_ID = "7c333eb1097a48cb8bcb301c89ccd8e2"
API = "https://api.fish.audio/v1/tts"
COMP_NAMES = {"SOFT": "soft", "MEDIUM": "medium", "HARD": "hard", "INTERMEDIATE": "intermediate", "WET": "full wet"}


def _secret(name: str):
    try:
        import streamlit as st

        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name)


def enabled() -> bool:
    return bool(_secret("FISH_API_KEY"))


def _last(name) -> str:
    parts = str(name or "").strip().split()
    return parts[-1] if parts else ""


def _comp(c) -> str:
    return COMP_NAMES.get(str(c or "MEDIUM").upper(), "medium")


def _rc_text(msg: str, short_by_code: dict) -> str:
    s = re.sub(r"\bcar (\d+) \((\w+)\)", lambda m: short_by_code.get(m.group(2).upper(), m.group(2).upper()), msg.lower())
    return s[:1].upper() + s[1:]


def commentary_lines(payload: dict) -> list[str]:
    """Every commentator line the game can say in this race – must match the strings in race_mode.html."""
    ghosts = payload["ghosts"]
    short = {g["code"]: _last(g["name"]) for g in ghosts}
    me_code = payload["player"]
    ME = short.get(me_code, me_code)
    me = next(g for g in ghosts if g["code"] == me_code)
    others = [s for c, s in short.items() if c != me_code]
    L: list[str] = []
    add = L.append
    # crashes, damage, spins
    for t in ("{ME} is into the wall!", "Big impact for {ME}!", "Oh, that's a heavy one for {ME}!",
              "{ME} clips the barrier.", "{ME} kisses the wall there.",
              "And the front wing is gone for {ME}!", "{ME} has lost the front wing! Bits everywhere!",
              "{ME} has lost the rear wing! That car will be a handful now.",
              "And that's the end of the race for {ME}.", "{ME} is out! What a disappointment.",
              "{ME} has spun it!", "Oh! {ME} loses it and spins!", "Around goes {ME}!",
              "Big lock-up from {ME}!", "Smoke from the fronts, {ME} locks up!", "{ME} locks up and goes deep!",
              "Personal best for {ME}!", "Quickest lap yet from {ME}!",
              "{ME} runs wide into the gravel!", "{ME} is through the gravel!", "Off goes {ME}, into the gravel trap!",
              "{ME} is beached in the gravel!"):
        add(t.format(ME=ME))
    for c in COMP_NAMES.values():
        add(f"{ME} pits for {c} tyres.")
        add(f"{ME} pits for a new front wing and {c} tyres.")
    # you vs the field
    for o in others:
        add(f"Contact between {ME} and {o}!")
        add(f"They touch! {ME} and {o}.")
        add(f"{ME} moves up a place as {o} pits.")
        add(f"{ME} gets past {o}!")
        add(f"What a move from {ME} on {o}!")
        add(f"{o} gets by {ME}.")
        add(f"{ME} loses a place to {o}.")
    # start / finish
    order = sorted((g for g in ghosts if g["s"] and g["s"][0] is not None), key=lambda g: -g["s"][0])
    start_pos = next((i + 1 for i, g in enumerate(order) if g["code"] == me_code), 1)
    event_name = payload["event"].split("·")[0].strip()
    add(f"Welcome to the {event_name}. {ME} lines up P{start_pos} on the grid.")
    add("And it's lights out and away they go!")
    add(f"We join the race on lap {payload['startLap']}, {ME} running in P{start_pos} on {_comp(me.get('compound'))}s.")
    for p in range(1, len(ghosts) + 1):
        add(f"Chequered flag! {ME} finishes in P{p}!")
    # the real race's events in this window
    for e in payload.get("events", []):
        s = short.get(e.get("code"), e.get("code"))
        if e["type"] == "pit" and e.get("code") != me_code:
            if e.get("compound"):
                cn = _comp(e["compound"])
                add(f"Pit stop for {s}, switching to the {cn}s.")
                add(f"{s} dives into the pit lane for {cn}s.")
            else:
                add(f"Pit stop for {s}.")
                add(f"{s} dives into the pit lane.")
        elif e["type"] == "retire" and e.get("code") != me_code:
            add(f"Oh no! {s} is out of the race, {e['msg'].lower()}." if e.get("msg") else f"Oh no! {s} is out of the race.")
        elif e["type"] == "rc":
            k = e.get("kind")
            add({"sc": "The safety car has been deployed!", "vsc": "Virtual safety car deployed.",
                 "red": "Red flag! The session is stopped!", "green": "And we are green again!"}.get(k)
                or _rc_text(e.get("msg", ""), short))
    seen, out = set(), []
    for t in L:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _clip_name(text: str, voice_id: str) -> str:
    return hashlib.sha1(f"{voice_id}|{text}".encode()).hexdigest()[:20] + ".mp3"


class FishError(RuntimeError):
    pass


def _synth(text: str, key: str, voice_id: str, model: str | None) -> bytes:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if model:
        headers["model"] = model
    r = requests.post(API, headers=headers, timeout=60, json={
        "text": text, "reference_id": voice_id, "format": "mp3", "mp3_bitrate": 64, "latency": "normal",
    })
    if r.status_code in (401, 402, 403):
        raise FishError(f"Fish Audio refused the request ({r.status_code}): {r.text[:200]}")
    r.raise_for_status()
    data = r.content
    if len(data) < 500 or not (data[:3] == b"ID3" or data[0] == 0xFF):
        raise RuntimeError(f"unexpected response: {data[:120]!r}")
    return data


def build_bank(lines: list[str], progress=None) -> tuple[dict, str | None]:
    """Voices any lines not cached yet. Returns ({text: file name}, error message or None)."""
    key = _secret("FISH_API_KEY")
    if not key:
        return {}, None
    voice_id = _secret("FISH_VOICE_ID") or DEFAULT_VOICE_ID
    model = _secret("FISH_MODEL")
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    bank, todo = {}, []
    for t in lines:
        name = _clip_name(t, voice_id)
        if (VOICE_DIR / name).exists():
            bank[t] = name
        else:
            todo.append((t, name))
    err, done = None, 0

    def job(item):
        t, name = item
        (VOICE_DIR / name).write_bytes(_synth(t, key, voice_id, model))
        return t, name

    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(job, it) for it in todo]
        for f in cf.as_completed(futs):
            done += 1
            try:
                t, name = f.result()
                bank[t] = name
            except FishError as e:          # bad key / out of credit: stop asking
                err = str(e)
                for g in futs:
                    g.cancel()
            except Exception as e:
                err = err or f"some lines failed: {e}"
            if progress:
                progress(done, len(todo))
    return bank, err
