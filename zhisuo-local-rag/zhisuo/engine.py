"""Small facade tying the store, retriever and answerer together."""

from __future__ import annotations

import threading
from pathlib import Path

from .answer import Answer, extractive_answer, llm_answer
from .embedding import EmbeddingProvider
from .retrieval import HybridRetriever, SearchResult
from .store import IndexReport, KnowledgeStore


class ZhisuoEngine:
    def __init__(
        self,
        db_path: str | Path,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        embedding_weight: float = 1.0,
        embedding_min_score: float = 0.0,
    ):
        """Open (or create) a knowledge base.

        Without ``embedding_provider`` retrieval is the original
        BM25 + TF-IDF fusion, unchanged.  With one, its vector-cosine
        ranking joins the fusion as a third signal; chunk vectors are
        recomputed in memory on every refresh and never persisted.
        """
        self.store = KnowledgeStore(db_path)
        self._lock = threading.RLock()
        self._embedding_provider = embedding_provider
        self._embedding_weight = embedding_weight
        self._embedding_min_score = embedding_min_score
        self._retriever = self._build_retriever()

    def _build_retriever(self) -> HybridRetriever:
        return HybridRetriever(
            self.store.chunks(),
            embedding_provider=self._embedding_provider,
            embedding_weight=self._embedding_weight,
            embedding_min_score=self._embedding_min_score,
        )

    def refresh(self) -> None:
        with self._lock:
            self._retriever = self._build_retriever()

    def index_path(self, path: str | Path) -> IndexReport:
        report = self.store.index_path(path)
        self.refresh()
        return report

    def add_note(self, title: str, content: str) -> str:
        source = self.store.add_note(title, content)
        self.refresh()
        return source

    def search(self, query: str, *, top_k: int = 5) -> list[SearchResult]:
        with self._lock:
            return self._retriever.search(query, top_k=top_k)

    def ask(self, question: str, *, top_k: int = 5, use_llm: bool = False) -> Answer:
        results = self.search(question, top_k=top_k)
        return llm_answer(question, results) if use_llm else extractive_answer(question, results)

    def stats(self) -> dict:
        stats = self.store.stats()
        if self._embedding_provider is not None:
            stats["embedding"] = {
                "provider": getattr(
                    self._embedding_provider,
                    "name",
                    type(self._embedding_provider).__name__,
                ),
                "weight": self._embedding_weight,
                "min_score": self._embedding_min_score,
            }
        return stats

    def close(self) -> None:
        self.store.close()
