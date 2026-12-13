"""Small facade tying the store, retriever and answerer together."""

from __future__ import annotations

import threading
from pathlib import Path

from .answer import Answer, extractive_answer, llm_answer
from .retrieval import HybridRetriever, SearchResult
from .store import IndexReport, KnowledgeStore


class ZhisuoEngine:
    def __init__(self, db_path: str | Path):
        self.store = KnowledgeStore(db_path)
        self._lock = threading.RLock()
        self._retriever = HybridRetriever(self.store.chunks())

    def refresh(self) -> None:
        with self._lock:
            self._retriever = HybridRetriever(self.store.chunks())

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
        return self.store.stats()

    def close(self) -> None:
        self.store.close()
