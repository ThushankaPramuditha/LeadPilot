"""Small text helpers shared by the agents: word counts and word-limited clipping."""

import re

_WORDS = re.compile(r"\S+")


def word_count(text: str) -> int:
    return len(_WORDS.findall(text))


def clip_words(text: str, limit: int) -> str:
    """At most ``limit`` words, whitespace normalised. Never adds text."""
    words = _WORDS.findall(text)
    return " ".join(words[:limit])


def clip_list(items: list[str], count: int, words: int) -> list[str]:
    """The first ``count`` non-empty items, each clipped to ``words`` words."""
    out = [clip_words(i, words) for i in items if i.strip()]
    return out[:count]
