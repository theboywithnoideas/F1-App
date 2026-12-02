import pandas as pd
import streamlit as st

from src import web

st.title("F1 News")

sources = st.multiselect("Sources", list(web.NEWS_FEEDS), default=list(web.NEWS_FEEDS))
q = st.text_input("🔎 Filter headlines", placeholder="e.g. Verstappen, Ferrari, contract…")

if st.button("↻ Refresh"):
    web.news.clear()

items = web.news(tuple(sources)) if sources else pd.DataFrame()
if items.empty:
    st.info("No articles found (feeds may be temporarily unavailable).")
    st.stop()
if q:
    mask = items["title"].str.contains(q, case=False, na=False) | items["summary"].str.contains(q, case=False,
                                                                                                  na=False)
    items = items[mask]

st.caption(f"{len(items)} articles")
for _, n in items.head(80).iterrows():
    when = n["published"].strftime("%d %b %Y · %H:%M UTC") if pd.notna(n["published"]) else ""
    with st.container(border=True):
        a, b = st.columns([1, 5]) if n.get("image") else (None, st.container())
        if a is not None:
            try:
                a.image(n["image"], width="stretch")
            except Exception:
                pass
        b.markdown(f"<div class='news'><a href='{n['link']}' target='_blank'>{n['title']}</a>"
                   f"<div class='meta'>{n['source']} · {when}</div></div>", unsafe_allow_html=True)
        if n["summary"]:
            b.caption(n["summary"])
