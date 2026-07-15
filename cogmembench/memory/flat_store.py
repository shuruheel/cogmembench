from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Any

WORD = re.compile(r"[a-z0-9]+")


@dataclass
class FlatRecord:
    memory_id: str
    text: str
    session_id: str
    metadata: dict[str, Any]


class FlatMemoryStore:
    """Small auditable Okapi BM25 baseline; no cognitive types or relations."""

    backend_label = "flat-bm25"

    def __init__(self):
        self.records: list[FlatRecord] = []

    def reset(self) -> None:
        self.records.clear()

    def add(self, text: str, session_id: str, metadata: dict[str, Any] | None = None) -> FlatRecord:
        record = FlatRecord(f"flat-{len(self.records):06d}", text, session_id, metadata or {})
        self.records.append(record)
        return record

    @staticmethod
    def _terms(text: str) -> list[str]:
        return WORD.findall(text.lower())

    def search(self, query: str, k: int = 5) -> list[dict[str, Any]]:
        if not self.records:
            return []
        docs = [self._terms(record.text) for record in self.records]
        qterms = set(self._terms(query))
        avgdl = sum(map(len, docs)) / len(docs) or 1
        scores: list[tuple[float, int]] = []
        for i, terms in enumerate(docs):
            score = 0.0
            for term in qterms:
                tf = terms.count(term)
                if not tf:
                    continue
                df = sum(term in doc for doc in docs)
                idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
                score += idf * tf * 2.5 / (tf + 1.5 * (1 - 0.75 + 0.75 * len(terms) / avgdl))
            if score:
                scores.append((score, i))
        scores.sort(key=lambda item: (-item[0], self.records[item[1]].memory_id))
        return [{**asdict(self.records[i]), "score": score} for score, i in scores[:k]]

    def snapshot(self) -> dict[str, Any]:
        return {"backend": self.backend_label, "records": [asdict(record) for record in self.records], "node_count": len(self.records), "edge_count": 0}

