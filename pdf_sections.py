"""Partition a PDF page without crossing an identified heading or page boundary."""

import regex


BREAK = regex.compile(r"(?<=[।॥!?！？])\s+|(?<=\.)\s+(?=\D)")
PAGE_LABEL = regex.compile(r"^\s*[(\[]?\p{Nd}{1,4}[)\]]?\s*$")
NUMBERED_HEADING = regex.compile(r"^(?:\(\p{Nd}+\)|\p{Nd}+(?:\.\p{Nd}+)*[.)])\s+\p{L}")
WATERMARK = regex.compile(r"(?i)^(?:downloaded\s+from\s+)?(?:https?://)?(?:www\.)?instapdf\.in/?$")
CHUNK_LIMIT = 600


def looks_like_heading(line: str) -> bool:
    words = line.split()
    return (
        4 <= len(line) <= 90 and 1 <= len(words) <= 10 and sum(c.isalpha() for c in line) >= 4
        and line[-1] not in ".!?।॥！？,;:" and ":" not in line
    )


def page_sections(text: str, page_number: int, active: tuple[str, str]):
    """Return (section ID, heading, body) records and the heading carried to the next page."""
    blocks = []
    for paragraph in regex.split(r"\n[ \t\r]*\n", text):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip() and not WATERMARK.fullmatch(line.strip())]
        if lines:
            blocks.append(lines)
    records = []
    previous = ""
    for i, lines in enumerate(blocks):
        page_marker = i < 2 and (len(blocks) > 1 or len(lines) > 1) and PAGE_LABEL.fullmatch(lines[0])
        if page_marker:
            lines = lines[1:]
        if not lines:
            continue
        body_lines = []
        for j, line in enumerate(lines):
            following = lines[j + 1] if j + 1 < len(lines) else (blocks[i + 1][0] if i + 1 < len(blocks) else "")
            numbered = NUMBERED_HEADING.match(line)
            body_follows = len(following) >= (24 if numbered else max(44, len(line) + 12))
            at_top = (i == 0 and j == 0) or (i <= 1 and j == 0 and PAGE_LABEL.fullmatch(blocks[0][0]))
            at_boundary = not previous or previous[-1] in ".!?।॥！？" or (j == 0 and len(lines) == 1)
            if (at_top or (at_boundary and j == 0) or page_marker and j == 0 or numbered) and body_follows and looks_like_heading(line):
                if body_lines:
                    records.append((*active, " ".join(body_lines)))
                    body_lines = []
                # Keep the title on its physical page, including false positives.
                body_lines.append(line)
                active = (f"p{page_number}:s{i + 1}.{j + 1}", line)
            else:
                body_lines.append(" ".join(line.split()))
            previous = line
        body = " ".join(body_lines)
        if body and any(c.isalnum() for c in body):
            records.append((*active, body))
    return records, active


def split_long_sentence(sentence: str):
    """Prefer word boundaries, then grapheme boundaries for a single oversized token."""
    while len(sentence) > CHUNK_LIMIT:
        cut = sentence.rfind(" ", CHUNK_LIMIT // 2, CHUNK_LIMIT + 1)
        if cut < 0:
            cut = 0
            for cluster in regex.finditer(r"\X", sentence):
                if cluster.end() > CHUNK_LIMIT:
                    cut = cut or cluster.end()
                    break
                cut = cluster.end()
        yield sentence[:cut].strip()
        sentence = sentence[cut:].lstrip()
    if sentence:
        yield sentence


def section_chunks(paragraphs):
    block = []
    length = 0
    for paragraph in paragraphs:
        for sentence in BREAK.split(paragraph):
            for part in split_long_sentence(sentence):
                if block and length + len(part) + 1 > CHUNK_LIMIT:
                    yield " ".join(block)
                    # Carry a short complete sentence within the section to preserve local context.
                    last = block[-1]
                    block = [last] if len(block) > 1 and len(last) <= 140 and len(last) + len(part) + 1 <= CHUNK_LIMIT else []
                    length = len(last) if block else 0
                length += len(part) + bool(block)
                block.append(part)
    if block:
        yield " ".join(block)


def evidence_text(text):
    """Exclude standalone exercise questions from relevance scoring."""
    parts = regex.split(r"(?<=[।॥!?！？])\s*|(?<=\.)\s+", text.strip())
    return " ".join(part for part in parts if part and not part.endswith(("?", "？"))).strip()
