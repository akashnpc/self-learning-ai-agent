"""Small text-retrieval helpers: tokenizer, chunker and BM25 scoring.

Everything is local and dependency-free so memory / document / knowledge-base
search is deterministic and easy to test.
"""

import math
import re
from collections import Counter

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by for from has have how i in is it its of on or that the this "
    "to was what when where which who why will with you your my me do does did can could "
    "should would about into than then them they their there these those we our us".split()
)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def tokenize(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOPWORDS]


class BM25:
    """Okapi BM25 over a small in-memory corpus of pre-tokenized documents."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.freqs = [Counter(d) for d in docs]
        self.avg_len = (sum(len(d) for d in docs) / len(docs)) if docs else 0.0
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for doc, freq in zip(self.docs, self.freqs):
            score = 0.0
            for term in set(query):
                f = freq.get(term, 0)
                if not f:
                    continue
                norm = 1 - self.b + self.b * (len(doc) / (self.avg_len or 1))
                score += self.idf[term] * f * (self.k1 + 1) / (f + self.k1 * norm)
            out.append(score)
        return out


def chunk_text(text: str, max_chars: int = 700) -> list[str]:
    """Split text into paragraph-aligned chunks of roughly `max_chars`."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        while len(p) > max_chars * 1.3:
            cut = p.rfind(". ", 0, max_chars)
            cut = cut + 1 if cut > max_chars // 3 else max_chars
            pieces.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            pieces.append(p)
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) + 2 > max_chars:
            chunks.append(current)
            current = piece
        else:
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks
