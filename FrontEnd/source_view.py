from collections import defaultdict
from html import escape

import streamlit as st

from ui_language import tr

from citations import has_broken_characters, source_excerpts, verified_excerpts


def show_sources(sources):
    if not sources:
        return

    pages = defaultdict(list)
    for source in sources:
        pages[source["page_number"]].append(source)

    with st.expander(tr("View sources")):
        for page, entries in pages.items():
            quotes = list(dict.fromkeys(
                verified_excerpts(row["text"], page).get(row["excerpt"], row["excerpt"])
                for row in entries if row.get("excerpt")
            ))
            heading = f'<div class="citation-page">{escape(tr("PDF page {page}", page=page))}</div>'
            if quotes:
                quote_html = "".join(f'<p dir="auto"><mark>{escape(quote)}</mark></p>' for quote in quotes)
                note = (
                    '<div class="citation-note">Some PDF characters were extracted incorrectly. '
                    'Check the original page for the exact spelling.</div>'
                    if any(has_broken_characters(quote) for quote in quotes) else ""
                )
            else:
                previews = source_excerpts(entries[0]["text"], page)
                quote_html = f'<p dir="auto">{escape(previews[0])}{"…" if len(previews) > 1 else ""}</p>' if previews else ""
                note = '<div class="citation-note">Passage preview · exact excerpt unavailable</div>'
            st.html(f'<div class="citation-card">{heading}{quote_html}{note}</div>')
