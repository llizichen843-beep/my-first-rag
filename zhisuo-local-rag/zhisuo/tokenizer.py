"""Chinese-aware tokenisation with no third-party dependencies.

English text is split into words.  A run of Han characters contributes both
unigrams and adjacent bigrams: unigrams preserve recall for short queries,
while bigrams capture phrases such as ``检索`` or ``知识库`` without needing a
segmentation dictionary.
"""

from __future__ import annotations

import re
import unicodedata

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_+\-.]*|[\u3400-\u4dbf\u4e00-\u9fff]+")

_EN_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what",
    "when", "where", "which", "who", "why", "with",
}
_ZH_STOP = set("的了是在和与及或就都而及着之也把被让给对从到为以于中上下个这那有无不吗呢吧啊么什怎哪谁何时")
_ZH_QUESTION = {"什么", "怎么", "如何", "为什么", "哪个", "哪些", "是否", "请问", "可以"}


def normalize(text: str) -> str:
    """Normalise width and case while preserving the original meaning."""
    return unicodedata.normalize("NFKC", text).lower()


def tokenize(text: str, *, keep_stopwords: bool = False) -> list[str]:
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(normalize(text)):
        raw = match.group(0)
        if raw.isascii():
            token = raw.strip(".-")
            if token and (keep_stopwords or token not in _EN_STOP):
                tokens.append(token)
            continue
        # Han run: unigrams + bigrams.
        for char in raw:
            if keep_stopwords or char not in _ZH_STOP:
                tokens.append(char)
        for i in range(len(raw) - 1):
            bigram = raw[i : i + 2]
            if keep_stopwords or bigram not in _ZH_QUESTION:
                tokens.append(bigram)
    return tokens


def meaningful_tokens(text: str) -> set[str]:
    """Tokens used for coverage/confidence, favouring phrase-level matches."""
    tokens = tokenize(text)
    phrases = {t for t in tokens if len(t) >= 2}
    return phrases or set(tokens)
