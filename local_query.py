"""Optional direct translation into the document language, via local Sarvam."""

from functools import lru_cache
import json
import logging

import httpx


LANGUAGE_NAMES = {"hi": "Hindi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam"}


@lru_cache(maxsize=96)
def translate_question(question, language):
    target = LANGUAGE_NAMES[language]
    instruction = (
        f"Translate the search question into natural {target}. Preserve the meaning and all subjects and actions. "
        f"{target} only. Return just the translated question; do not answer it."
    )
    schema = {"type": "object", "properties": {"question": {"type": "string"}},
              "required": ["question"], "additionalProperties": False}
    try:
        with httpx.Client(timeout=httpx.Timeout(24, connect=2), trust_env=False) as client:
            response = client.post("http://127.0.0.1:8081/v1/chat/completions", json={
                "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": question},
                             {"role": "assistant", "content": "{"}],
                "chat_template_kwargs": {"enable_thinking": False},
                "response_format": {"type": "json_object", "schema": schema},
                "temperature": 0, "max_tokens": 110, "cache_prompt": True,
            })
            response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].lstrip()
        if not content.startswith("{"):
            content = "{" + content
        translated = json.loads(content)["question"].strip()
        return translated if 0 < len(translated) <= 640 else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        logging.getLogger(__name__).debug("Local query translation unavailable; using the original question.")
        # Do not cache an outage or a malformed response.
        raise ValueError("Local query translation unavailable") from None
