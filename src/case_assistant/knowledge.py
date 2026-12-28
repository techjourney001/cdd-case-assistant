"""Search in the Money Laundering Regulations 2017, for questions about the rules and not about the customer.

Two searches are combined: words (BM25), which finds "beneficial owner", and meaning (vectors), which finds "how long do we
keep files" under "Record-keeping". A paragraph that the question names, such as 33(6), always comes first.
The vectors are in PostgreSQL with pgvector, or in memory.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import numpy as np

from case_assistant.config import KNOWLEDGE, KNOWLEDGE_DATABASE_URL
from case_assistant.embedding import Embedder
from case_assistant.telemetry import span

CANDIDATES = 30                # how many results of each search are combined
RESULTS = 8                    # how many passages one search gives
COMMON = set("a an and are as at be by do does for from has have how i if in is it must of on or our should that the their "
             "there they this to was we what when where which who will with you".split())

# The law has its own words for what an analyst says. They are added to the search by words
GLOSSARY = {r"we|us|our|banks?|firms?": "relevant person", r"politicians?|ministers?|peps?": "politically exposed person",
            r"checks?|checked": "customer due diligence measures", r"owns?|owners?|ownership": "beneficial owner",
            r"stricter|extra": "enhanced customer due diligence", r"one-off": "occasional transaction",
            r"identity": "verify", r"documents?": "records information", r"watch|monitor": "ongoing monitoring",
            r"prison|crimes?|criminal": "offence imprisonment", r"wife|husband|spouse|family": "family member",
            r"employees?|staff": "relevant employee"}


@dataclass(frozen=True)
class Passage:
    id: str                    # 33(1) part 1
    regulation: str
    part: str
    heading: str
    text: str
    url: str

    @property
    def paragraph(self) -> str:
        return self.id.split(" ")[0]


class Vectors(Protocol):
    def nearest(self, question: np.ndarray, count: int) -> list[int]: ...


class InMemory:
    def __init__(self, vectors: np.ndarray):
        self.vectors = vectors

    def nearest(self, question: np.ndarray, count: int) -> list[int]:
        return np.argsort(-(self.vectors @ question), kind="stable")[:count].tolist()


class PgVector:
    """The table is written again when the passages change. With fewer than 1,000 rows an exact scan is fast enough, and
    an approximate index would only lose results. With far more documents, add an HNSW index."""

    def __init__(self, vectors: np.ndarray, url: str):
        import psycopg
        from pgvector.psycopg import register_vector
        self.psycopg, self.register, self.url = psycopg, register_vector, url
        self.version = hashlib.sha256(vectors.tobytes()).hexdigest()[:16]
        with psycopg.connect(url, connect_timeout=10) as db:
            db.execute("SELECT pg_advisory_xact_lock(692017)")          # two processes may start at the same moment
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
            db.execute("CREATE TABLE IF NOT EXISTS regulation_vectors (version text, position integer, "
                       f"embedding vector({vectors.shape[1]}) NOT NULL, PRIMARY KEY (version, position))")
            register_vector(db)
            rows = db.execute("SELECT count(*) FROM regulation_vectors WHERE version = %s", [self.version]).fetchone()[0]
            if rows != len(vectors):
                db.execute("DELETE FROM regulation_vectors")
                with db.cursor() as cursor:
                    cursor.executemany("INSERT INTO regulation_vectors VALUES (%s, %s, %s)",
                                       [(self.version, n, v) for n, v in enumerate(vectors)])

    def nearest(self, question: np.ndarray, count: int) -> list[int]:
        with self.psycopg.connect(self.url, connect_timeout=10) as db:
            self.register(db)
            return [row[0] for row in db.execute(
                "SELECT position FROM regulation_vectors WHERE version = %s ORDER BY embedding <=> %s, position LIMIT %s",
                [self.version, question.astype(np.float32), count])]


class Words:
    """BM25 with its usual settings."""

    def __init__(self, texts: list[str]):
        self.documents = [Counter(words(t)) for t in texts]
        self.lengths = [sum(d.values()) for d in self.documents]
        self.average = sum(self.lengths) / len(self.lengths)
        seen = Counter(w for d in self.documents for w in d)
        self.weight = {w: math.log(1 + (len(texts) - n + 0.5) / (n + 0.5)) for w, n in seen.items()}

    def nearest(self, question: str, count: int) -> list[int]:
        terms = [w for w in words(in_words_of_the_law(question)) if w in self.weight]
        scores = [sum(self.weight[w] * d[w] * 2.2 / (d[w] + 1.2 * (0.25 + 0.75 * length / self.average)) for w in terms if w in d)
                  for d, length in zip(self.documents, self.lengths, strict=True)]
        return [i for i in sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:count] if scores[i] > 0]


def words(text: str) -> list[str]:
    found = [w for w in re.findall(r"\d+[a-z]*(?:\(\w+\))+|[a-z]+|\d[\d,.]*\d|\d+[a-z]*", text.lower()) if w not in COMMON]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found]


def in_words_of_the_law(question: str) -> str:
    return " ".join([question, *(law for said, law in GLOSSARY.items() if re.search(rf"\b(?:{said})\b", question, re.I))])


class Knowledge:
    def __init__(self, passages: list[Passage], vectors: Vectors | None, embedder: Embedder | None):
        self.passages, self.vectors, self.embedder = passages, vectors, embedder
        self.words = Words([f"{p.paragraph} {p.heading} {p.heading} {p.text}" for p in passages])

    @property
    def mode(self) -> str:
        return "hybrid" if self.vectors and self.embedder else "words"

    def search(self, question: str, count: int = RESULTS, mode: str | None = None) -> list[Passage]:
        mode = mode or self.mode
        with span("search_regulations", **{"retrieval.mode": mode, "retrieval.count": count}) as current:
            lists = []
            if mode in ("words", "hybrid"):
                lists.append(self.words.nearest(question, CANDIDATES))
            if mode in ("vectors", "hybrid"):
                lists.append(self.vectors.nearest(self.embedder.question(question), CANDIDATES))
            named = {n.upper() for n in re.findall(r"\d+[A-Za-z]*\(\w+\)", question)}
            first = [i for i, p in enumerate(self.passages) if p.paragraph.upper() in named]     # asked for by its number
            found = [self.passages[i] for i in [*first, *(i for i in combine(lists) if i not in first)][:count]]
            current.set_attribute("retrieval.passages", [p.id for p in found])
            return found


def combine(lists: list[list[int]]) -> list[int]:
    """Reciprocal rank fusion: a passage that is high in both lists comes first. No scores have to be compared."""
    points: Counter = Counter()
    for ranked in lists:
        for place, i in enumerate(ranked, start=1):
            points[i] += 1 / (60 + place)
    return sorted(points, key=lambda i: (-points[i], i))


@lru_cache(1)
def corpus() -> dict:
    return json.loads((KNOWLEDGE / "regulations.json").read_text(encoding="utf-8"))


def load_passages() -> list[Passage]:
    return [Passage(**p) for p in corpus()["passages"]]


@lru_cache(1)
def load_knowledge() -> Knowledge:
    """Without the embedding model the search by words still works, so the application starts on any computer."""
    passages = load_passages()
    if not Embedder.available():
        return Knowledge(passages, None, None)
    vectors = np.load(KNOWLEDGE / "vectors.npy").astype(np.float32)
    if len(vectors) != len(passages):
        raise ValueError("knowledge/vectors.npy does not belong to regulations.json: run knowledge/build.py")
    store = PgVector(vectors, KNOWLEDGE_DATABASE_URL) if KNOWLEDGE_DATABASE_URL else InMemory(vectors)
    return Knowledge(passages, store, Embedder())
