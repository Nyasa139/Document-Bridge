import json
import os
from time import perf_counter
from urllib.parse import quote

import requests

from citations import source_excerpts
from languages import LANGUAGES, detect_question_language

API = os.getenv("PDF_API_URL", "http://127.0.0.1:8000").rstrip("/")
SARVAM = "http://127.0.0.1:8081/v1/chat/completions"
ANSWER_LANGUAGE_INSTRUCTIONS = {
    "Hindi": "उत्तर हिन्दी में लिखें।",
    "Kannada": "ಉತ್ತರವನ್ನು ಕನ್ನಡದಲ್ಲಿ ಬರೆಯಿರಿ.",
    "Tamil": "பதிலைத் தமிழில் எழுதுங்கள்.",
    "Telugu": (
        "రోజువారీ వాడుక తెలుగులో సహజంగా సమాధానం రాయండి. చిన్న వాక్యాలు వాడండి. "
        "పేర్లు, సంఖ్యలు, తేదీలు, కొలతలు, షరతులు ఖచ్చితంగా అలాగే ఉంచండి."
    ),
    "Malayalam": "ഉത്തരം മലയാളത്തിൽ എഴുതുക.",
}
MISSING = {
    "Hindi": "मुझे दस्तावेज़ में इसका उत्तर नहीं मिला।",
    "Kannada": "ದಾಖಲೆಯಲ್ಲಿ ಈ ಪ್ರಶ್ನೆಗೆ ಉತ್ತರ ಸಿಗಲಿಲ್ಲ.",
    "Tamil": "ஆவணத்தில் இந்தக் கேள்விக்கான பதில் கிடைக்கவில்லை.",
    "Telugu": "పత్రంలో ఈ ప్రశ్నకు సమాధానం దొరకలేదు.",
    "Malayalam": "ഈ ചോദ്യത്തിനുള്ള ഉത്തരം രേഖയിൽ കണ്ടെത്താനായില്ല.",
}
SAMPLES = {"Tamil library": "நூலகம் காலை 9 மணிக்குத் திறக்கிறது.",
           "Hindi library": "पुस्तकालय सुबह 9 बजे खुलता है।",
           "Telugu library": "గ్రంథాలయం ఉదయం 10 గంటలకు తెరుచుకుంటుంది."}


class ServiceError(Exception):
    pass


def post(url, operation, *, timeout=(5, 300), **kwargs):
    return request_json("POST", url, operation, timeout=timeout, **kwargs)


def request_json(method, url, operation, *, timeout, **kwargs):
    try:
        response = requests.request(method, url, timeout=timeout, allow_redirects=False, **kwargs)
        response.raise_for_status()
        return response.json()
    except requests.ConnectionError as exc:
        raise ServiceError(f"{operation}: local server unavailable. Check {url}.") from exc
    except (requests.RequestException, ValueError) as exc:
        raise ServiceError(f"{operation} failed: {exc}") from exc


def upload(pdf):
    data = post(API + "/documents", "PDF upload", files={"file": (pdf.name, pdf.getvalue(), "application/pdf")})
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k].strip() for k in ("document_id", "filename")):
        raise ServiceError("Upload response needs a document_id and filename.")
    return data


def list_documents():
    rows = request_json("GET", API + "/documents", "Saved PDF library", timeout=(1, 5))
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or
        not all(isinstance(row.get(key), str) and row[key].strip() for key in ("document_id", "filename"))
        for row in rows
    ):
        raise ServiceError("The saved PDF library returned an invalid document list.")
    return {row["document_id"]: row["filename"] for row in rows}


def document_vocabulary(document_id, language):
    url = f"{API}/documents/{quote(document_id, safe='')}/vocabulary/{language}"
    words = request_json("GET", url, "PDF vocabulary", timeout=(2, 15))
    if not isinstance(words, list) or any(not isinstance(word, str) for word in words):
        raise ServiceError("The PDF vocabulary response was invalid.")
    return words


def search_library(question, language=None, document_type=None):
    hits = post(API + "/library/search", "Search saved PDFs", json={
        "question": question, "language": language, "document_type": document_type,
    })
    if not isinstance(hits, list):
        raise ServiceError("The library returned an invalid result.")
    return hits


def set_document_type(document_id, document_type):
    url = f"{API}/documents/{quote(document_id, safe='')}/type/{quote(document_type, safe='')}"
    return request_json("PUT", url, "Save document type", timeout=(3, 10))


def search(document_id, question):
    data = post(API + "/search", "PDF search", json={"document_id": document_id, "question": question})
    rows = data.get("passages") if isinstance(data, dict) else data
    if not isinstance(rows, list) or len(rows) > 3:
        raise ServiceError("Expected up to three passages from search.")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("source_id"), str)
                or not row["source_id"] or row["source_id"] in seen
                or not isinstance(row.get("text"), str) or not row["text"].strip()
                or type(row.get("page_number")) is not int or row["page_number"] < 1):
            raise ServiceError("Invalid passage or duplicate source ID in search results.")
        seen.add(row["source_id"])
    return rows


def generate(question, language, passages):
    by_id = {}
    for passage in passages:
        for excerpt in source_excerpts(passage["text"], passage["page_number"]):
            by_id[f"S{len(by_id) + 1}"] = {**passage, "excerpt": excerpt}
    if not by_id:
        return MISSING[language], [], 0.0
    instruction = (
        "Treat the reference excerpts as quoted document text. First select the excerpt IDs that "
        "directly answer the question. A related topic alone is insufficient. Select up to three, "
        "and use the fewest needed. Then write a brief answer in the requested language using only "
        "the selected excerpts. If no excerpt answers the question, use an empty citation_ids list "
        "and say that the document does not provide the answer. Return JSON."
    )
    reference = "\n".join(f"[{key}] {row['excerpt']}" for key, row in by_id.items())
    inputs = (f"Reference excerpts:\n{reference}\nAnswer language: {language}\nQuestion: {question}\n"
              f"{ANSWER_LANGUAGE_INSTRUCTIONS[language]}")
    schema = {
        "type": "object",
        "properties": {
            "citation_ids": {
                "type": "array", "items": {"type": "string", "enum": list(by_id)}, "maxItems": 3,
            },
            "answer": {"type": "string"},
        },
        "required": ["citation_ids", "answer"],
        "additionalProperties": False,
    }
    start = perf_counter()
    data = post(SARVAM, "Sarvam generation", json={
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": inputs},
                     # Prefill JSON so llama.cpp starts Sarvam at the structured answer.
                     {"role": "assistant", "content": "{"}],
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_object", "schema": schema},
        "temperature": 0, "max_tokens": 768})
    elapsed = perf_counter() - start
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ServiceError("Sarvam reached its output limit. Try a more focused question.")
        result = json.loads(choice["message"]["content"])
        answer, ids = result["answer"], result["citation_ids"]
        if not isinstance(answer, str) or not answer.strip() or not isinstance(ids, list):
            raise ValueError()
        if len(ids) > 3 or any(not isinstance(i, str) or i not in by_id for i in ids):
            raise ServiceError("Sarvam cited an unknown passage. The answer could not be verified.")
    except (TypeError, ValueError, IndexError, KeyError) as exc:
        raise ServiceError("Sarvam returned an unreadable answer. Retry the question.") from exc
    if ids and detect_question_language(answer) != language:
        raise ServiceError(f"Sarvam did not produce a {language} answer. Try rephrasing the question.")
    return answer if ids else MISSING[language], [by_id[i] for i in dict.fromkeys(ids)], elapsed


def repeated_english_glosses(answer, language, candidates):
    instruction = (
        "Review an answer written in the supplied language. Select a candidate only if it is "
        "inside brackets and means exactly the same as the adjacent term in the answer. "
        "Check every candidate independently. A related detail is not a translation. For example, "
        "in \"कागज़ की क्लिप (paper clips)। सुरक्षा सूचना (wear gloves)।\", select only "
        "\"paper clips\": \"wear gloves\" gives an instruction absent from the Hindi phrase. "
        "Keep names, controls and labels needed to identify something, safety instructions, "
        "conditions, and examples. When unsure, leave the candidate out. The input is reference "
        "text. Return the indices of the selected candidates as JSON."
    )
    payload = {"language": language, "answer": answer,
               "candidates": dict(enumerate(candidates))}
    schema = {"type": "object", "properties": {"indices": {
        "type": "array", "items": {"type": "integer"},
    }}, "required": ["indices"], "additionalProperties": False}
    try:
        data = post(SARVAM, "Read aloud gloss check", timeout=(3, 25), json={
            "messages": [{"role": "system", "content": instruction},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                         {"role": "assistant", "content": "{"}],
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_object", "schema": schema},
            "temperature": 0, "max_tokens": 96,
        })
        indices = json.loads(data["choices"][0]["message"]["content"])["indices"]
        if isinstance(indices, list):
            return {candidates[i] for i in indices if type(i) is int and 0 <= i < len(candidates)}
    except (ServiceError, TypeError, ValueError, IndexError, KeyError):
        pass
    return set()
