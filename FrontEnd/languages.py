from collections import Counter
from unicodedata import name

LANGUAGES = {"हिन्दी": "Hindi", "ಕನ್ನಡ": "Kannada", "தமிழ்": "Tamil",
             "తెలుగు": "Telugu", "മലയാളം": "Malayalam"}

SCRIPT_LANGUAGES = {
    "DEVANAGARI": "Hindi",
    "KANNADA": "Kannada",
    "TAMIL": "Tamil",
    "TELUGU": "Telugu",
    "MALAYALAM": "Malayalam",
}

def detect_question_language(question: str) -> str | None:
    counts = Counter(
        SCRIPT_LANGUAGES[script]
        for char in question if char.isalpha()
        if (script := name(char, "").partition(" ")[0]) in SCRIPT_LANGUAGES
    )
    most_common = counts.most_common(2)
    if not most_common or (len(most_common) == 2 and most_common[0][1] == most_common[1][1]):
        return None
    return most_common[0][0]
