"""Lightweight knowledge graph for end-to-end traceability.

requirement -> story -> (task | code | test), design -> requirement, standard -> design.
Persisted as JSON; the same model maps 1:1 to Neo4j / Neptune / Cosmos Gremlin when you scale up.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path


class KnowledgeGraph:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.edges: list[tuple[str, str, str]] = []

    def add_node(self, id: str, type: str, **attrs):
        self.nodes[id] = {"id": id, "type": type, **attrs}

    def add_edge(self, src: str, rel: str, dst: str):
        if src not in self.nodes or dst not in self.nodes:
            raise KeyError(f"Unknown node in edge {src} -{rel}-> {dst}")
        if (src, rel, dst) not in self.edges:
            self.edges.append((src, rel, dst))

    def downstream(self, id: str) -> list[dict]:
        seen, q, out = {id}, deque([id]), []
        while q:
            cur = q.popleft()
            for s, _, d in self.edges:
                if s == cur and d not in seen:
                    seen.add(d)
                    out.append(self.nodes[d])
                    q.append(d)
        return out

    def upstream(self, id: str) -> list[dict]:
        seen, q, out = {id}, deque([id]), []
        while q:
            cur = q.popleft()
            for s, _, d in self.edges:
                if d == cur and s not in seen:
                    seen.add(s)
                    out.append(self.nodes[s])
                    q.append(s)
        return out

    def coverage(self) -> list[dict]:
        rows = []
        for n in self.nodes.values():
            if n["type"] != "requirement":
                continue
            down = self.downstream(n["id"])
            types = {d["type"] for d in down}
            tests = [d for d in down if d["type"] == "test"]
            rows.append(
                {
                    "requirement": n["id"],
                    "title": n.get("title", ""),
                    "story": "story" in types,
                    "task": "task" in types,
                    "code": "code" in types,
                    "test": "test" in types,
                    "complete": {"story", "code", "test"} <= types,
                    "verified": {"story", "code", "test"} <= types and all(t.get("passed") is True for t in tests),
                }
            )
        return rows

    def impact(self, id: str) -> dict:
        """What is affected if this node changes (downstream) and why it exists (upstream)."""
        return {"affects": self.downstream(id), "because_of": self.upstream(id)}

    def to_markdown(self) -> str:
        lines = [
            "# Traceability",
            "",
            "| Requirement | Story | Task | Code | Test | Tests passing |",
            "|---|---|---|---|---|---|",
        ]
        tick = lambda b: "✅" if b else "❌"  # noqa: E731
        for r in self.coverage():
            lines.append(
                f"| {r['requirement']} {r['title']} | {tick(r['story'])} | {tick(r['task'])} | "
                f"{tick(r['code'])} | {tick(r['test'])} | {tick(r['verified'])} |"
            )
        return "\n".join(lines) + "\n"

    def save(self, path: str | Path):
        Path(path).write_text(
            json.dumps({"nodes": list(self.nodes.values()), "edges": self.edges}, indent=2), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: str | Path) -> "KnowledgeGraph":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        g = cls()
        for n in d["nodes"]:
            g.add_node(**n)
        for s, r, t in d["edges"]:
            g.add_edge(s, r, t)
        return g
