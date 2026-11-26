"""TF-IDF keyword-retrieval variant of the local DeepSeek RAG.

Same data, same chunking, same LLM and synthesizer as the vector version
(simple-rag-workflow run of 2026-11-25/26). The ONLY difference is the
retriever: instead of embedding similarity, chunks are ranked by the
hand-written TF-IDF scoring from 《RAG检索段数对照实验》:

  - tokens: English words + Chinese single chars and adjacent bigrams
  - idf(t) = log((N + 1) / (df(t) + 1)) + 1
  - score(chunk) = sum over unique query tokens of TF(t, chunk) * IDF(t)

Usage:
  python rag_tfidf.py "Your question"     # answer one question via TF-IDF
  python rag_tfidf.py                     # run the two experiment questions
                                          # and write tfidf_results.json
Everything runs locally (Ollama llama3.2:1b). No API key.
"""

import asyncio
import json
import math
import re
import sys
import time
from collections import Counter

from llama_index.llms.ollama import Ollama
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.core.settings import Settings
from llama_index.core import SimpleDirectoryReader, VectorStoreIndex
from llama_index.core.schema import NodeWithScore
from llama_index.core.response_synthesizers import CompactAndRefine

# 本仓库版本：路径已改为相对路径，嵌入模型用 HuggingFace 名称自动下载
DATA_DIR = "data"
OUT = "tfidf_results.json"
TOP_K = 3

QUESTIONS = [
    "How was DeepSeek R1 trained?",
    "DeepSeek R1 用了什么方法提升推理能力？",
]


# ---------- TF-IDF (hand-written style, same as the comparison doc) ----------

def tokens(text):
    # 英文按词切；中文按单字和相邻两字组切（简易分词）
    words = re.findall(r"[a-z0-9]+", text.lower())
    chars = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
    return words + chars + bigrams


class TfidfRetriever:
    def __init__(self, nodes):
        self.nodes = nodes  # list[Node], docstore order = chunk index
        self.chunk_tokens = [tokens(n.get_content()) for n in nodes]
        n = len(nodes)
        df = Counter()
        for toks in self.chunk_tokens:
            for t in set(toks):
                df[t] += 1
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}

    def search(self, query, top_k=TOP_K):
        """Return (list[NodeWithScore], elapsed_s) for the top_k chunks."""
        t0 = time.time()
        q = set(tokens(query))
        scored = []
        for i, toks in enumerate(self.chunk_tokens):
            tf = Counter(toks)
            s = sum(tf[t] * self.idf.get(t, 0) for t in q)
            scored.append((s, i))
        scored.sort(reverse=True)
        picked = [(s, i) for s, i in scored[:top_k] if s > 0]
        elapsed = time.time() - t0
        return (
            [NodeWithScore(node=self.nodes[i], score=float(s)) for s, i in picked],
            elapsed,
            picked,
        )


# ---------- RAG plumbing (identical settings to the vector baseline) ----------

def build_index():
    llm = Ollama(model="llama3.2:1b", request_timeout=900.0,
                 context_window=2048, temperature=0.0)
    embed = HuggingFaceEmbedding(model_name="BAAI/bge-small-en-v1.5")
    Settings.llm = llm
    Settings.embed_model = embed
    docs = SimpleDirectoryReader(DATA_DIR).load_data()
    t0 = time.time()
    index = VectorStoreIndex.from_documents(docs)
    return index, time.time() - t0


async def ask(synth, retriever, question):
    nodes, retr_s, picked = retriever.search(question)
    t0 = time.time()
    resp = await synth.asynthesize(question, nodes=nodes)
    gen_s = time.time() - t0
    return {
        "question": question,
        "answer": str(resp),
        "retrieval_s": round(retr_s, 4),
        "gen_s": round(gen_s, 1),
        "picked": [
            {
                "chunk_index": i,
                "tfidf_score": round(float(s), 2),
                "chars": len(retriever.nodes[i].get_content()),
                "snippet": retriever.nodes[i].get_content()[:80].replace("\n", " "),
            }
            for s, i in picked
        ],
    }


async def main():
    index, ingest_s = build_index()
    nodes = list(index.docstore.docs.values())
    print(f"ingest {ingest_s:.1f}s, chunks={len(nodes)}", flush=True)

    retriever = TfidfRetriever(nodes)
    synth = CompactAndRefine(streaming=False, verbose=False)

    if len(sys.argv) > 1:
        # single-question mode: the switchable TF-IDF entry point
        rec = await ask(synth, retriever, sys.argv[1])
        print(json.dumps(rec, ensure_ascii=False, indent=2), flush=True)
        return

    results = {"ingest_s": round(ingest_s, 1), "n_chunks": len(nodes), "runs": []}

    # Vector retrieval timing + picks (retrieval only; generation baseline is
    # reused from the 2026-11-26 results.json, not re-run).
    vec_retriever = index.as_retriever(similarity_top_k=TOP_K)
    id_to_index = {n.node_id: i for i, n in enumerate(nodes)}
    for q in QUESTIONS:
        t0 = time.time()
        vnodes = await vec_retriever.aretrieve(q)
        v_retr_s = time.time() - t0
        results.setdefault("vector_retrieval", []).append({
            "question": q,
            "retrieval_s": round(v_retr_s, 4),
            "picked": [
                {
                    "chunk_index": id_to_index.get(n.node.node_id),
                    "score": round(n.score, 4) if n.score is not None else None,
                    "chars": len(n.node.get_content()),
                    "snippet": n.node.get_content()[:80].replace("\n", " "),
                }
                for n in vnodes
            ],
        })
        print(f"vector retrieval done q={q[:24]!r} {v_retr_s:.3f}s", flush=True)

    for q in QUESTIONS:
        rec = await ask(synth, retriever, q)
        results["runs"].append(rec)
        print(f"tfidf done q={q[:24]!r} gen {rec['gen_s']}s", flush=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
