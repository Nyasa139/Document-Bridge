from pathlib import Path
from unicodedata import category

import streamlit as st

from ui_language import tr, choice_translation

from languages import LANGUAGES

KEYBOARD_LAYOUTS = {
    "Hindi": (
        "अ आ इ ई उ ऊ ऋ ए ऐ ओ औ",
        "क ख ग घ ङ च छ ज झ ञ ट ठ ड ढ ण त थ द ध न प फ ब भ म य र ल व श ष स ह ळ",
        "ा ि ी ु ू ृ े ै ो ौ ् ं ँ ः ़",
    ),
    "Kannada": (
        "ಅ ಆ ಇ ಈ ಉ ಊ ಋ ಎ ಏ ಐ ಒ ಓ ಔ",
        "ಕ ಖ ಗ ಘ ಙ ಚ ಛ ಜ ಝ ಞ ಟ ಠ ಡ ಢ ಣ ತ ಥ ದ ಧ ನ ಪ ಫ ಬ ಭ ಮ ಯ ರ ಲ ವ ಶ ಷ ಸ ಹ ಳ",
        "ಾ ಿ ೀ ು ೂ ೃ ೆ ೇ ೈ ೊ ೋ ೌ ್ ಂ ಃ",
    ),
    "Tamil": (
        "அ ஆ இ ஈ உ ஊ எ ஏ ஐ ஒ ஓ ஔ ஃ",
        "க ங ச ஞ ட ண த ந ப ம ய ர ல வ ழ ள ற ன ஜ ஷ ஸ ஹ",
        "ா ி ீ ு ூ ெ ே ை ொ ோ ௌ ்",
    ),
    "Telugu": (
        "అ ఆ ఇ ఈ ఉ ఊ ఋ ఎ ఏ ఐ ఒ ఓ ఔ",
        "క ఖ గ ఘ ఙ చ ఛ జ ఝ ఞ ట ఠ డ ఢ ణ త థ ద ధ న ప ఫ బ భ మ య ర ఱ ల ళ వ శ ష స హ",
        "ా ి ీ ు ూ ృ ె ే ై ొ ో ౌ ్ ం ఁ ః",
    ),
    "Malayalam": (
        "അ ആ ഇ ഈ ഉ ഊ ഋ എ ഏ ഐ ഒ ഓ ഔ",
        "ക ഖ ഗ ഘ ങ ച ഛ ജ ഝ ഞ ട ഠ ഡ ഢ ണ ത ഥ ദ ധ ന പ ഫ ബ ഭ മ യ ര റ ല ള ഴ വ ശ ഷ സ ഹ",
        "ാ ി ീ ു ൂ ൃ െ േ ൈ ൊ ോ ൌ ് ം ഃ ൺ ൻ ർ ൽ ൾ ൿ",
    ),
}


def edit_draft(character: str | None) -> None:
    current = st.session_state["keyboard_draft"]
    st.session_state["keyboard_draft"] = current[:-1] if character is None else current + character


def use_draft(target_key) -> None:
    if "keyboard_draft" in st.session_state:
        st.session_state[target_key] = st.session_state["keyboard_draft"]


def keyboard_panel(target_key) -> None:
    with st.container(key="keyboard_panel"):
        st.html(Path(__file__).with_name("keyboard.css"))
        with st.container(key="keyboard_toolbar"):
            language_column, layout_column = st.columns(2, vertical_alignment="bottom")
            options = list(LANGUAGES)
            previous = st.session_state.get("preferred_keyboard", "தமிழ்")
            selected = language_column.selectbox(tr("Keyboard language"), options, index=options.index(previous),
                                                 key="keyboard_language", label_visibility="collapsed")
            st.session_state["preferred_keyboard"] = selected
            layout = layout_column.segmented_control("Keyboard layout", ["Letters", "Marks & numbers"],
                                                      default="Letters", required=True, format_func=choice_translation(),
                                                      label_visibility="collapsed")
        st.text_area("Question draft", key="keyboard_draft", height=68, label_visibility="collapsed",
                     placeholder="Type your question")

        vowels, consonants, marks = KEYBOARD_LAYOUTS[LANGUAGES[selected]]
        keys = (vowels + " " + consonants if layout == "Letters" else marks + " 0 1 2 3 4 5 6 7 8 9 , .").split()
        with st.container(key="keyboard_deck"):
            with st.container(key="keyboard_keys"):
                for character in keys:
                    label = "◌" + character if category(character).startswith("M") else character
                    st.button(label, key=f"keyboard_{ord(character)}", width="stretch",
                              on_click=edit_draft, args=(character,))
            with st.container(key="keyboard_actions"):
                punctuation, space, backspace, done = st.columns([1, 5, 2, 2], gap="small")
                punctuation.button("?", width="stretch", on_click=edit_draft, args=("?",))
                space.button(tr("Space"), width="stretch", on_click=edit_draft, args=(" ",))
                backspace.button("⌫", help="Backspace", width="stretch", on_click=edit_draft, args=(None,))
                if done.button(tr("Done"), type="primary", width="stretch", on_click=use_draft, args=(target_key,)):
                    st.rerun()


def show_keyboard(target_key="question_text") -> None:
    st.session_state["keyboard_draft"] = st.session_state.get(target_key, "")
    st.dialog(tr("Virtual keyboard"), width="large", on_dismiss=lambda: use_draft(target_key))(keyboard_panel)(target_key)
