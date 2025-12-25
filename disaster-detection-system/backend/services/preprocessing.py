"""Text preprocessing for social media content."""

from __future__ import annotations

import re


_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_MENTION_RE = re.compile(r"@\w+")
_HASHTAG_RE = re.compile(r"#\w+")
_EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F"
    "\U0001F300-\U0001F5FF"
    "\U0001F680-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002702-\U000027B0"
    "]+",
    flags=re.UNICODE,
)


def clean_text(text: str) -> str:
    text = text or ""
    text = _URL_RE.sub(" ", text)
    text = _MENTION_RE.sub(" ", text)
    text = _HASHTAG_RE.sub(" ", text)
    text = _EMOJI_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


class DisasterKeywordFilter:
    def __init__(self, keywords: tuple[str, ...]):
        self.keywords = tuple(k.lower() for k in keywords if k)

    def match(self, text: str) -> bool:
        t = (text or "").lower()
        return any(k in t for k in self.keywords)
