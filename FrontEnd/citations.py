from hashlib import sha256
import json
from pathlib import Path
import re
from unicodedata import category


# Keep decimal values together while treating common sentence punctuation as a boundary.
SENTENCE_BREAK = re.compile(r"(?<=[।॥!?])\s*|(?<=\.)\s+(?=\D)")
WATERMARK = re.compile(r"(?:https?://)?(?:www\.)?instapdf\.in/?", re.IGNORECASE)
MAX_EXCERPT_LENGTH = 210


VERIFIED_PASSAGES = json.loads(Path(__file__).with_name("verified_pdf_excerpts.json").read_text(encoding="utf-8"))["passages"]


def verified_passage(text, page_number):
    fingerprint = sha256(" ".join(text.split()).encode("utf-8")).hexdigest()
    verified = VERIFIED_PASSAGES.get(fingerprint)
    if verified and verified["page"] == page_number:
        return verified
    return {}


def verified_excerpts(text, page_number):
    return verified_passage(text, page_number).get("excerpts", {})


def source_excerpts(text, page_number=None):
    verified = verified_excerpts(text, page_number) if page_number is not None else {}
    if verified:
        return list(verified.values())

    lines = (line.strip() for line in text.splitlines())
    cleaned = " ".join(line for line in lines if not WATERMARK.fullmatch(line))
    cleaned = " ".join(cleaned.split())
    excerpts = []
    for sentence in SENTENCE_BREAK.split(cleaned):
        words = sentence.split()
        excerpt = ""
        for word in words:
            if excerpt and len(excerpt) + len(word) + 1 > MAX_EXCERPT_LENGTH:
                excerpts.append(excerpt)
                excerpt = ""
            excerpt = f"{excerpt} {word}" if excerpt else word
        if excerpt:
            excerpts.append(excerpt)
    return excerpts


def has_broken_characters(text):
    return "\ufffd" in text or any(category(word[0]).startswith("M") for word in text.split())


def looks_like_legacy_kannada(text):
    # Nudi's visual-order glyph codes use these accents in many adjacent words.
    if re.search(r"[\u0c80-\u0cff]", text):
        return False
    words = text.split()
    marked = sum(len(re.findall(r"[ÀÁÂÃÉÊÆÄÅÛÖ£ª¸]", word)) >= 2 for word in words)
    return marked >= 2 and marked * 3 >= len(words)
