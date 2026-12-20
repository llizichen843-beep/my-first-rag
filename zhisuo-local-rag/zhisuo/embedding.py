"""Optional embedding providers for Zhisuo's hybrid retriever.

Two things live here, and they must not be confused:

* :class:`EmbeddingProvider` — the injection point for a *real* embedding
  model.  Zhisuo itself ships no model weights and makes no network calls;
  a caller who has a local model (or any other vector source) wraps it in
  an object with an ``embed(texts)`` method and passes it to
  ``HybridRetriever`` / ``ZhisuoEngine``.  Only vectors coming from such a
  provider can carry learned semantic similarity (e.g. 汽车 ≈ 轿车).

* :class:`HashingFeatureEmbedder` — a deterministic, zero-dependency,
  offline *lexical* feature hasher (character n-grams hashed into a fixed
  number of dimensions).  It is **not** a semantic model: it only measures
  character-level overlap, so it helps with morphological variants, typos
  and partial phrase matches, and it cannot recognise synonyms that share
  no characters.  It exists so the fusion path can be exercised and
  evaluated end to end without downloading weights, and so users who want
  a third lexical signal can opt in explicitly.  It is never enabled by
  default.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from .tokenizer import normalize

_RUN_RE = re.compile(r"[a-z0-9]+|[\u3400-\u4dbf\u4e00-\u9fff]+")


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Anything that turns texts into fixed-dimension vectors.

    ``embed`` receives a batch of texts and must return exactly one vector
    per text, all with the same dimension.  Vectors need not be normalised;
    the retriever uses cosine similarity.  An optional ``name`` attribute
    is used only for display in engine stats.
    """

    def embed(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        ...  # pragma: no cover - protocol declaration


def validate_embedding_vectors(
    vectors: Sequence[Sequence[float]],
    *,
    expected_count: int,
    expected_dimension: int | None = None,
    context: str = "embedding provider",
) -> list[tuple[float, ...]]:
    """Validate provider output and return it as tuples of floats.

    Raises ``ValueError`` with a specific message for a wrong vector count,
    inconsistent / unexpected / zero dimensions, non-numeric entries, or
    non-finite values (NaN / infinity would silently poison every cosine
    score, so they are rejected rather than propagated).
    """
    if isinstance(vectors, (str, bytes)):
        raise ValueError(f"{context} returned text, expected a sequence of vectors")
    try:
        rows = list(vectors)
    except TypeError as exc:
        raise ValueError(f"{context} returned a non-sequence result") from exc
    if len(rows) != expected_count:
        raise ValueError(
            f"{context} returned {len(rows)} vectors for {expected_count} texts"
        )
    validated: list[tuple[float, ...]] = []
    dimension = expected_dimension
    for position, row in enumerate(rows):
        if isinstance(row, (str, bytes)):
            raise ValueError(f"{context} vector {position} is text, not numbers")
        try:
            values = list(row)
        except TypeError as exc:
            raise ValueError(f"{context} vector {position} is not a sequence") from exc
        if dimension is None:
            dimension = len(values)
            if dimension == 0:
                raise ValueError(f"{context} returned zero-dimensional vectors")
        elif len(values) != dimension:
            raise ValueError(
                f"{context} vector {position} has dimension {len(values)}, "
                f"expected {dimension}"
            )
        converted: list[float] = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(
                    f"{context} vector {position} contains a non-numeric value: {value!r}"
                )
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(
                    f"{context} vector {position} contains a non-finite value"
                )
            converted.append(number)
        validated.append(tuple(converted))
    return validated


class HashingFeatureEmbedder:
    """Deterministic character n-gram feature hashing (lexical, not semantic).

    Each run of ASCII alphanumerics or Han characters contributes its
    character n-grams (default bigrams and trigrams; a one-character run
    contributes itself).  Features are counted with sublinear term
    frequency, signed-hashed with BLAKE2b into ``dimensions`` buckets, and
    L2-normalised, so cosine similarity is a character-overlap measure.
    The same text always produces the same vector, on any machine, with no
    downloads and no randomness (Python's salted ``hash()`` is not used).

    Limitations, stated plainly: hash collisions merge unrelated features
    (more likely at small ``dimensions``), and there is no learned
    semantics — 汽车 and 轿车 share only the character 车, and synonyms
    with no shared characters score near zero.  For real semantic recall,
    inject a provider backed by an actual embedding model instead.
    """

    name = "hashing-char-ngram (lexical, not a semantic model)"

    def __init__(
        self,
        dimensions: int = 256,
        *,
        ngram_min: int = 2,
        ngram_max: int = 3,
    ):
        if isinstance(dimensions, bool) or not isinstance(dimensions, int) or dimensions < 8:
            raise ValueError("dimensions must be an integer of at least 8")
        if (
            isinstance(ngram_min, bool)
            or isinstance(ngram_max, bool)
            or not isinstance(ngram_min, int)
            or not isinstance(ngram_max, int)
            or not 1 <= ngram_min <= ngram_max <= 5
        ):
            raise ValueError("ngram range must satisfy 1 <= ngram_min <= ngram_max <= 5")
        self.dimensions = dimensions
        self.ngram_min = ngram_min
        self.ngram_max = ngram_max

    def _features(self, text: str) -> Counter[str]:
        counts: Counter[str] = Counter()
        for match in _RUN_RE.finditer(normalize(text)):
            run = match.group(0)
            if len(run) < self.ngram_min:
                counts[run] += 1
                continue
            for size in range(self.ngram_min, self.ngram_max + 1):
                for start in range(len(run) - size + 1):
                    counts[run[start : start + size]] += 1
        return counts

    def embed(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        vectors: list[tuple[float, ...]] = []
        for text in texts:
            buckets = [0.0] * self.dimensions
            for feature, count in self._features(text).items():
                digest = hashlib.blake2b(
                    feature.encode("utf-8"), digest_size=8
                ).digest()
                index = int.from_bytes(digest[:4], "little") % self.dimensions
                sign = 1.0 if digest[4] & 1 else -1.0
                buckets[index] += sign * (1.0 + math.log(count))
            norm = math.sqrt(sum(value * value for value in buckets))
            if norm:
                buckets = [value / norm for value in buckets]
            vectors.append(tuple(buckets))
        return vectors
