"""Triage: how heavy does this message sound? (green / yellow / red)

A small depression-severity model trained on real Bangla posts
(Kabir et al. corpus, 4,897 posts labelled minimal / mild / moderate /
severe; see EVIDENCE.md). It runs in pure Python, no ML library needed:
character n-gram TF-IDF + logistic regression, ~350 KB.

How Noor uses it — it can only ADD care, never remove it:
  * red (severe) with no crisis words  -> helplines are shown gently (watch)
  * a crisis found by the safety layer always stays a crisis
  * the level is returned to the page so the summary / referral can use it
This is a screening signal for a support app, not a diagnosis.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Dict, Optional

_PATH = Path(__file__).parent / "content" / "severity_model.json.gz"
_model: Optional[Dict] = None

LEVELS = {1: "green", 2: "green", 3: "yellow", 4: "red"}
LABELS = {1: "minimal", 2: "mild", 3: "moderate", 4: "severe"}


def _load() -> Dict:
    global _model
    if _model is None:
        with gzip.open(_PATH, "rt", encoding="utf-8") as f:
            _model = json.load(f)
    return _model


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", str(t or "")).replace("\u0981", "").lower()
    t = re.sub(r"[^\w\s\u0980-\u09ff]", " ", t)
    return " ".join(t.split())


def _char_wb(text: str, lo: int, hi: int):
    """Same n-grams as scikit-learn's analyzer='char_wb'."""
    for w in text.split():
        w = " " + w + " "
        L = len(w)
        for n in range(lo, hi + 1):
            off = 0
            yield w[off:off + n]
            while off + n < L:
                off += 1
                yield w[off:off + n]
            if off == 0:
                break


def predict(text: str) -> Dict:
    """{'label': 1-4, 'severity': 'mild', 'level': 'green', 'probs': {...}}"""
    m = _load()
    vocab, idf = m["vocab"], m["idf"]
    lo, hi = m["ngram"]
    counts = Counter(g for g in _char_wb(_norm(text), lo, hi) if g in vocab)
    feats = {}
    for g, c in counts.items():
        j = vocab[g]
        feats[j] = (1.0 + math.log(c)) * idf[j]
    norm = math.sqrt(sum(v * v for v in feats.values())) or 1.0
    scores = []
    for row, b in zip(m["coef"], m["intercept"]):
        scores.append(b + sum(row[j] * v / norm for j, v in feats.items()))
    top = max(scores)
    exps = [math.exp(s - top) for s in scores]
    z = sum(exps)
    probs = {c: e / z for c, e in zip(m["classes"], exps)}
    label = max(probs, key=probs.get)
    return {"label": label, "severity": LABELS[label], "level": LEVELS[label],
            "probs": {LABELS[c]: round(p, 3) for c, p in probs.items()}}
