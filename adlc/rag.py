"""Dependency-free BM25 retrieval over markdown knowledge (standards, ADRs, past specs).

Swap for pgvector / OpenSearch / Azure AI Search / Vertex Search by keeping the same
`KnowledgeBase.search()` contract.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

STOP = set("a an the and or of to in for on with is are be by as at it this that shall should must".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


class KnowledgeBase:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self._tf = [Counter(tokenize(c["heading"] + " " + c["text"])) for c in chunks]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 0.0
        df: Counter = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    @classmethod
    def from_dir(cls, path: str | Path) -> "KnowledgeBase":
        chunks: list[dict] = []
        for f in sorted(Path(path).rglob("*.md")):
            heading, buf = f.stem, []

            def flush():
                text = "\n".join(buf).strip()
                if text:
                    chunks.append({"source": f.name, "heading": heading, "text": text})

            for line in f.read_text(encoding="utf-8").splitlines():
                if line.startswith("#"):
                    flush()
                    heading, buf = line.lstrip("# ").strip(), []
                else:
                    buf.append(line)
            flush()
        return cls(chunks)

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = tokenize(query)
        scored = []
        for i, tf in enumerate(self._tf):
            score = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    denom = f + 1.5 * (1 - 0.75 + 0.75 * self._len[i] / (self._avg or 1))
                    score += self._idf[t] * f * 2.5 / denom
            if score > 0:
                scored.append((score, i))
        scored.sort(reverse=True)
        return [{**self.chunks[i], "score": round(s, 3)} for s, i in scored[:k]]

    @staticmethod
    def as_context(hits: list[dict]) -> str:
        return "\n\n".join(f"[{h['source']} › {h['heading']}]\n{h['text']}" for h in hits)
