from functools import lru_cache
import re
from unicodedata import category, normalize

from indic_numtowords import num2words


DECIMAL_WORDS = {"hi": "दशमलव", "kn": "ಬಿಂದು", "ta": "புள்ளி", "te": "చుక్క", "ml": "ദശാംശം"}


# Observed IndicConformer misspellings from the fresh microphone comparison.
# The script ranges keep these replacements at whole phrase boundaries.
NUMBER_PHRASE_FIXES = {
    "ta": (re.compile(r"(?<![\w\u0b80-\u0bff])இருப்பத்தைந்து(?![\w\u0b80-\u0bff])"), "இருபத்தைந்து"),
    "ml": (re.compile(r"(?<![\w\u0d00-\u0d7f])നാ(?:ൽപ്പ|ല്പ)ത്തി\s+അഞ്ച്ു(?![\w\u0d00-\u0d7f])"), "നാല്പത്തിയഞ്ച്"),
}


def suggest_number_phrase(text, language):
    rule = NUMBER_PHRASE_FIXES.get(language)
    if rule is None:
        return text
    pattern, corrected = rule
    return pattern.sub(corrected, text)


def word_form(text):
    return "".join(char for char in normalize("NFC", text).casefold()
                   if char.isalnum() or category(char).startswith("M"))


def distance(left, right):
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


@lru_cache(maxsize=5)
def number_words(language):
    protected = {DECIMAL_WORDS[language]}
    for value in range(1000):
        variants = num2words(value, lang=language, variations=True)
        for spelling in variants if isinstance(variants, list) else [variants]:
            protected.update(map(word_form, spelling.split()))
    if language in NUMBER_PHRASE_FIXES:
        protected.add(word_form(NUMBER_PHRASE_FIXES[language][1]))
    return protected


def suggest_spelling(text, words, language):
    if not words or not text.strip():
        return text
    entries = {word_form(word): word for word in words}
    protected = number_words(language)
    chunks = re.split(r"(\s+)", text)
    for index in range(0, len(chunks), 2):
        raw = chunks[index]
        word = word_form(raw)
        if len(word) < 4 or word in entries or word in protected or any(c.isdecimal() for c in word):
            continue
        matches = []
        for candidate, original in entries.items():
            if candidate in protected or abs(len(word) - len(candidate)) > 2:
                continue
            score = 1 - distance(word, candidate) / max(len(word), len(candidate))
            if score >= .67:
                matches.append((score, candidate, original))
        if not matches:
            continue
        matches.sort(reverse=True)
        score, candidate, replacement = matches[0]
        margin = score - matches[1][0] if len(matches) > 1 else 1
        if score >= .76 and margin >= .09 and round((1 - score) * max(len(word), len(candidate))) <= 2:
            letters = [i for i, c in enumerate(raw) if c.isalnum() or category(c).startswith("M")]
            chunks[index] = raw[:letters[0]] + replacement + raw[letters[-1] + 1:]
    return "".join(chunks)
