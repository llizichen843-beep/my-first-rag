"""Chinese-aware tokenisation with no third-party dependencies.

English text is split into words.  A run of Han, kana or Hangul characters
contributes both unigrams and adjacent bigrams: unigrams preserve recall for
short queries, while bigrams capture phrases such as ``检索`` or ``知識庫``
without needing a segmentation dictionary.  Kana and Hangul used to fall
outside the token pattern entirely, so a purely kana query such as ``さくら``
tokenised to nothing and could never match a document containing it.
"""

from __future__ import annotations

import re
import unicodedata

# Han (incl. extension A and the supplementary-plane extensions B-I),
# hiragana, katakana (incl. the long-vowel mark), the iteration mark
# ``々`` and Hangul syllables share one run so mixed Japanese text such
# as ``東京の天気`` also yields the cross-script bigrams ``京の`` /
# ``の天``.  Without ``々`` a word like ``人々`` tokenised to just
# ``人`` and lost its bigram, and without the extension ranges a name
# like ``𠮷野家`` silently dropped its first character.
_TOKEN_RE = re.compile(
    r"[a-z0-9][a-z0-9_+\-.]*|"
    r"[\u3005\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff"
    r"\uf900-\ufaff\uac00-\ud7a3\U00020000-\U0002fa1f]+"
)

_EN_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what",
    "when", "where", "which", "who", "why", "with",
}
_ZH_STOP = set("的了是在和与及或就都而及着之也把被让给对从到为以于中上下个这那有无不吗呢吧啊么什怎哪谁何时")
_ZH_QUESTION = {"什么", "怎么", "如何", "为什么", "哪个", "哪些", "是否", "请问", "可以"}
# Single-kana Japanese particles: dropped as unigrams (like the Chinese
# stop characters above) but still part of adjacent bigrams.
_JA_STOP = set("はがをにのへとでもやかねよわ")
_CJK_STOP = _ZH_STOP | _JA_STOP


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
        # Han/kana/Hangul run: unigrams + bigrams.
        for char in raw:
            if keep_stopwords or char not in _CJK_STOP:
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
