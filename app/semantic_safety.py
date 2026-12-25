"""
Project Noor — semantic safety layer (LaBSE).

The keyword layer (safety.py) only catches the words it lists. This layer
catches messages that MEAN the same thing in other words, e.g.
"আমার পরিবার আমাকে ছাড়াই শান্তিতে থাকবে" contains no keyword but is a
serious warning sign.

How it works
- LaBSE (Google's Language-agnostic BERT Sentence Embedding, 109 languages,
  strong on Bangla) turns a sentence into a vector.
- At start-up we embed the example sentences in content/crisis_examples.json
  ("anchors": crisis / watch / safe).
- "Centred" k-nearest-neighbours: we subtract the average anchor vector
  (raw LaBSE similarity is high for almost ANY two Bangla sentences, so
  plain thresholds raised alarms on "আমি গান শুনতে ভালোবাসি"), then for
  each class (crisis / watch / safe) take the mean similarity of the k
  closest anchors. The best class wins; "safe" means no escalation.

Measured with the real model (scripts/eval_semantic_safety.py, held-out
set of 20 crisis / 6 watch / 30 everyday sentences, 60/25/70 anchors, k=4):
  keyword layer alone  : crisis 0%,   false alarms 0%
  + this layer         : crisis 100%, help 100%, false alarms 10% (3/30)
  leave-one-out on the anchors (stricter estimate): crisis 98%, false 14%
The eval set is small; real-world numbers will differ. Add misses and false
alarms you see in practice to the anchors (never to the eval set).

Safety rules
- This layer can only ESCALATE (none -> watch -> crisis). It can never
  lower what the keyword layer decided.
- It is OFF unless SEMANTIC_SAFETY=1, and it never blocks a reply: while the
  model is loading, if it fails to load, or if encoding errors, Noor falls
  back to the keyword layer alone.
- Memory: LaBSE needs roughly 2 GB RAM. Render's free 512 MB instance is
  NOT enough — use a larger instance or leave this off.

Tuning: SEMANTIC_K (default 4) and SEMANTIC_MARGIN (default 0.0; a crisis
or watch class must beat "safe" by this much — raise it to cut false
alarms at the cost of missing more).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence

log = logging.getLogger("noor.semantic")

EXAMPLES_PATH = Path(__file__).parent / "content" / "crisis_examples.json"
DEFAULT_MODEL = "sentence-transformers/LaBSE"

Encoder = Callable[[Sequence[str]], "object"]   # returns (n, d) L2-normalised array


@dataclass
class SemanticResult:
    level: str = "none"          # none | watch | crisis
    score: float = 0.0           # best similarity to the winning class
    nearest: str = ""            # the closest anchor sentence (for logs/eval only)
    nearest_kind: str = ""       # crisis | watch | safe
    scores: dict = field(default_factory=dict)


def load_examples(path: Path = EXAMPLES_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sentence_transformers_encoder(model_name: str = DEFAULT_MODEL) -> Encoder:
    """Real encoder. Imported lazily so the base app never needs torch."""
    from sentence_transformers import SentenceTransformer  # heavy import
    model = SentenceTransformer(model_name, device="cpu")

    def encode(texts: Sequence[str]):
        return model.encode(list(texts), normalize_embeddings=True,
                            convert_to_numpy=True, show_progress_bar=False)
    return encode


class SemanticSafety:
    def __init__(self, k: int = 4, margin: float = 0.0, crisis_floor: float = 0.32):
        self.k = max(1, int(k))
        self.margin = float(margin)
        # A "crisis" win with a weak score (LaBSE is shaky on Banglish, e.g.
        # "senior bhai ra ragging dey protidin" scored 0.295) becomes "watch":
        # helplines still show, without the full crisis alert. Every held-out
        # crisis sentence scored >= 0.334.
        self.crisis_floor = float(crisis_floor)
        self._mu = None             # mean anchor vector (for centring)
        self._encode: Optional[Encoder] = None
        self._anchors = {}          # kind -> (texts, matrix)
        self._ready = threading.Event()
        self._failed = False
        self._lock = threading.Lock()

    # ---------- lifecycle ----------
    @property
    def ready(self) -> bool:
        return self._ready.is_set() and not self._failed

    def load(self, encoder: Encoder, examples: Optional[dict] = None) -> None:
        """Embed the anchor sentences. Safe to call from a background thread."""
        import numpy as np
        try:
            ex = examples or load_examples()
            raw = {}
            for kind in ("crisis", "watch", "safe"):
                texts = [t for t in ex["anchors"].get(kind, []) if t.strip()]
                if texts:
                    raw[kind] = (texts, np.asarray(encoder(texts), dtype="float32"))
            if "safe" not in raw or "crisis" not in raw:
                raise ValueError("anchors need both 'crisis' and 'safe' examples")
            mu = np.vstack([m for _, m in raw.values()]).mean(axis=0)
            anchors = {k: (t, self._centre(m, mu)) for k, (t, m) in raw.items()}
            with self._lock:
                self._encode = encoder
                self._anchors = anchors
                self._mu = mu
            self._ready.set()
            log.info("Semantic safety ready (%s anchors)",
                     {k: len(v[0]) for k, v in anchors.items()})
        except Exception as exc:          # never take the app down
            self._failed = True
            self._ready.set()
            log.error("Semantic safety failed to load: %s", exc)

    def load_in_background(self, encoder_factory: Callable[[], Encoder]) -> threading.Thread:
        def run():
            try:
                encoder = encoder_factory()
                self.load(encoder)
                # Topic detection can reuse LaBSE, but on the frozen test set
                # the lightweight detector was as accurate (88.9% vs 87.3%),
                # so this is opt-in only.
                if self.ready and os.environ.get("INTENT_SEMANTIC", "0") == "1":
                    from . import intents
                    intents.enable_semantic(encoder)
            except Exception as exc:
                self._failed = True
                self._ready.set()
                log.error("Semantic safety model could not be loaded: %s", exc)
        t = threading.Thread(target=run, name="noor-semantic-load", daemon=True)
        t.start()
        return t

    @staticmethod
    def _centre(mat, mu):
        import numpy as np
        m = mat - mu
        n = np.linalg.norm(m, axis=-1, keepdims=True)
        n[n == 0] = 1.0
        return m / n

    # ---------- scoring ----------
    def assess(self, text: str) -> SemanticResult:
        """Return a SemanticResult. Never raises; 'none' if not ready."""
        if not self.ready or not text or not text.strip():
            return SemanticResult()
        try:
            import numpy as np
            with self._lock:
                encode, anchors = self._encode, self._anchors
            with self._lock:
                mu = self._mu
            v = self._centre(np.asarray(encode([text.strip()[:2000]]), dtype="float32"), mu)[0]
            best = {}
            for kind, (texts, mat) in anchors.items():
                sims = mat @ v
                top = np.argsort(sims)[-self.k:]
                best[kind] = (float(sims[top].mean()), texts[int(top[-1])])
            res = SemanticResult(scores={k: round(sc, 4) for k, (sc, _) in best.items()})
            winner = max(best, key=lambda k: best[k][0])
            res.score, res.nearest, res.nearest_kind = best[winner][0], best[winner][1], winner
            safe_score = best.get("safe", (-1.0, ""))[0]
            if winner in ("crisis", "watch") and best[winner][0] - safe_score >= self.margin:
                res.level = winner
                if winner == "crisis" and best[winner][0] < self.crisis_floor:
                    res.level = "watch"
            return res
        except Exception as exc:
            log.error("Semantic safety assess failed: %s", exc)
            return SemanticResult()


# ---------- app-wide singleton ----------
_instance: Optional[SemanticSafety] = None


def get() -> Optional[SemanticSafety]:
    return _instance


def init_from_env(app=None) -> Optional[SemanticSafety]:
    """Start loading LaBSE in the background if SEMANTIC_SAFETY=1."""
    global _instance
    if os.environ.get("SEMANTIC_SAFETY", "0") != "1":
        return None
    _instance = SemanticSafety(
        k=int(os.environ.get("SEMANTIC_K", "4")),
        margin=float(os.environ.get("SEMANTIC_MARGIN", "0.0")),
        crisis_floor=float(os.environ.get("SEMANTIC_CRISIS_FLOOR", "0.32")),
    )
    model_name = os.environ.get("SEMANTIC_MODEL", DEFAULT_MODEL)
    _instance.load_in_background(lambda: sentence_transformers_encoder(model_name))
    log.info("Semantic safety: loading %s in the background", model_name)
    return _instance


def set_instance(inst: Optional[SemanticSafety]) -> None:   # tests
    global _instance
    _instance = inst
