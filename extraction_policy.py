"""Decide whether native page text needs OCR without running an OCR engine."""
import regex

FONTS = {
    "hin": ("amar-", "aavishal", "devlys", "krutidev", "kruti dev"),
    "kan": ("nudi", "baraha kannada"),
    "tam": ("bamini", "tscii", "tam-", "tab-"),
    "tel": ("anu telugu", "shree-tel", "sree-tel"),
    "mal": ("ml-tt", "ml-revathi", "ml-karthika"),
}
INDIC = regex.compile(r"[\u0900-\u097f\u0b80-\u0d7f]")


def broken_font_run(run, font):
    if not font or INDIC.search(run) or not regex.search(r"[A-Za-zÀ-ÿ]{3}", run):
        return None
    name = str(font.get("/BaseFont", "")).split("+")[-1].lstrip("/").lower()
    return next((lang for lang, prefixes in FONTS.items() if name.startswith(prefixes)), None)


def needs_ocr(text, has_image=False, legacy=None):
    if legacy:
        return True
    visible = regex.sub(r"\s+", "", text)
    if not visible:
        return has_image
    if has_image and regex.fullmatch(r"(?i)(?:page)?[-(]*\d{1,4}[)-]*", visible):
        return True
    bad = len(regex.findall(r"[\ufffd\p{Co}\p{Cc}]", visible))
    if bad and bad * 12 >= len(visible):
        return True
    if regex.search(r"(?i)\(cid:\d+\)", visible):
        return True
    if len(regex.findall(r"(?:^|\s)\p{M}", text)) >= 2:
        return True
    return not any(c.isalnum() for c in visible) and (has_image or len(visible) >= 6)
