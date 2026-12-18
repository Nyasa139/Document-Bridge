"""Small lexical reranker for BGE-M3 PDF results."""
from collections import Counter
from math import log
from unicodedata import decimal, normalize

import regex

TOKENS = regex.compile(r"\p{Nd}+(?:[.,]\p{Nd}+)*|[\p{L}\p{M}]+")
JOINERS = dict.fromkeys((0x200C, 0x200D), None)


def terms(text):
    text = normalize("NFC", text).translate(JOINERS).casefold()
    return {
        "".join(str(decimal(c)) if c.isdecimal() else c for c in token)
        for token in TOKENS.findall(text)
        if len(token) >= 3 or token[0].isdecimal()
    }


def trigrams(token):
    return {token[i:i + 3] for i in range(len(token) - 2)}


def lexical_scores(question, texts):
    query = terms(question)
    docs = [terms(text) for text in texts]
    if not query or not docs:
        return [0.0] * len(docs)
    counts = Counter(token for doc in docs for token in doc)
    weights = {
        token: 1 + log((len(docs) + 1) / (counts[token] + 1))
        for token in query
    }
    total = sum(weights.values())
    query_grams = {token: trigrams(token) for token in query if len(token) >= 4 and not token[0].isdecimal()}
    doc_grams = [{gram for token in doc if not token[0].isdecimal() for gram in trigrams(token)} for doc in docs]
    scores = []
    for doc, grams in zip(docs, doc_grams, strict=True):
        score = 0.0
        for token, weight in weights.items():
            if token in doc:
                score += weight
            elif token in query_grams:
                related = query_grams[token]
                score += weight * 0.65 * len(related & grams) / len(related)
        scores.append(score / total)
    return scores


def rank_candidates(question, texts, pages, distances, *, weight=0.12, limit=3):
    evidence = lexical_scores(question, texts)
    order = sorted(range(len(texts)), key=lambda i: distances[i] - weight * evidence[i])
    picked, deferred = [], []
    words = [terms(text) for text in texts]
    for i in order:
        duplicate = any(
            pages[i] == pages[j] and words[i] and words[j]
            and len(words[i] & words[j]) / len(words[i] | words[j]) >= 0.8
            for j in picked
        )
        if duplicate:
            deferred.append(i)
        else:
            picked.append(i)
        if len(picked) == limit:
            break
    return (picked + deferred)[:limit]
