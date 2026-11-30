"""The mega brain: 1,043 oil and geopolitics rules, metrics and historical
examples extracted from 40 books. Phase 1 uses it as a searchable
reference: every alert shows the closest book rules. Phase 2 turns the
testable rules into backtested signals.
"""
from __future__ import annotations

import csv
import math
import re
from collections import Counter
from functools import lru_cache

from .core import DATA

STOP = set("""a an and are as at be by for from has have in into is it its of on or that the this to was were will with
not but they their than then there these those can could would should may might also more most such which who what
when where how all any each other some per over under after before about between during oil price prices market markets""".split())


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z+\-]{2,}", text.lower()) if w not in STOP]


class Brain:
    def __init__(self, path=DATA / "mega_brain" / "oil_geopolitics_core.csv") -> None:
        with open(path, encoding="utf-8") as fh:
            self.rows = list(csv.DictReader(fh))
        self.docs = []
        df: Counter = Counter()
        for r in self.rows:
            # name and trigger count double: they say when the rule applies
            toks = tokens(" ".join([r["name"], r["name"], r["trigger"], r["trigger"], r["effect"], r["detail"], r["event_types"]]))
            c = Counter(toks)
            self.docs.append(c)
            df.update(c.keys())
        n = len(self.rows)
        self.idf = {w: math.log(n / (1 + d)) + 1 for w, d in df.items()}

    def _brief(self, r: dict, score: float) -> dict:
        return {
            "id": r["id"], "book": r["book"], "author": r["author"], "type": r["type"],
            "name": r["name"], "trigger": r["trigger"], "effect": r["effect"],
            "direction": r["direction"], "horizon": r["horizon"], "evidence": r["evidence"],
            "detail": r["detail"][:600], "score": round(score, 2),
        }

    def match(self, text: str, limit: int = 5, types: tuple[str, ...] | None = None) -> list[dict]:
        q = Counter(tokens(text))
        if not q:
            return []
        scored = []
        for r, d in zip(self.rows, self.docs):
            if types and r["type"] not in types:
                continue
            s = sum(self.idf.get(w, 0) * min(d[w], 3) for w in q if w in d)
            if s:
                length = math.sqrt(sum(d.values()))
                scored.append((s / length, r))
        scored.sort(key=lambda x: -x[0])
        return [self._brief(r, s) for s, r in scored[:limit] if s > 1.1]

    def get(self, ids: list[str]) -> list[dict]:
        want = set(ids)
        return [self._brief(r, 0) for r in self.rows if r["id"] in want]

    def stats(self) -> dict:
        return {"items": len(self.rows), "books": len({r["book"] for r in self.rows}),
                "by_type": Counter(r["type"] for r in self.rows).most_common()}


@lru_cache(maxsize=1)
def brain() -> Brain:
    return Brain()
