from pathlib import Path

import streamlit as st


LOCALES = {"en": "English", "hi": "हिन्दी", "kn": "ಕನ್ನಡ", "ta": "தமிழ்", "te": "తెలుగు", "ml": "മലയാളം"}
NAVIGATION = ("Home", "Ask Documents", "Performance", "History")
CATALOG = {
    key: dict(zip(tuple(LOCALES)[1:], translations, strict=True))
    for key, *translations in (
        line.split("|") for line in Path(__file__).with_name("ui_languages.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    )
}


def tr(text, *, fallback=None, **values):
    locale = st.session_state.get("website_language", "en")
    localized = CATALOG.get(text, {}).get(locale, text if fallback is None else fallback)
    return localized.format(**values) if values else localized


def choice_translation(overrides=None):
    locale = st.session_state.get("website_language", "en")
    labels = overrides or {}

    def format_choice(text):
        return labels.get(text, CATALOG.get(text, {}).get(locale, text))

    return format_choice


def open_tab(tab):
    st.session_state.navigation = tr(tab)


def update_navigation():
    selected = st.session_state.get("navigation")
    original = next(
        (tab for tab in NAVIGATION if selected == tab or selected in CATALOG[tab].values()), "Home"
    )
    open_tab(original)
