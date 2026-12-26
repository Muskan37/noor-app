"""
Project Noor — conversation topic (intent) and writing-script detection.

Why: a reply only feels right if it answers what the person actually said,
in the way they wrote it. This module tells the rest of the app:
  - the TOPIC of the message (exam stress, sleep, loneliness, family …), and
  - the SCRIPT it was written in: Bangla script, Banglish (Roman Bangla)
    or English.
The LLM gets both as guidance; when the LLM is unavailable, the fallback
reply is picked from replies written for that topic and script.

Two detectors:
  - lexical (always on, no extra packages, fine on Render's free plan):
    character n-gram TF-IDF + nearest examples. Robust to spelling
    variants like "bhalo/valo", "kosto/koshto".
  - semantic (only when the LaBSE layer is enabled, SEMANTIC_SAFETY=1):
    centred LaBSE nearest-neighbours; understands meaning, not spelling.
Accuracy on the held-out test set is measured by scripts/eval_intents.py.
"""
from __future__ import annotations

import json
import math
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

INTENTS_PATH = Path(__file__).parent / "content" / "intents.json"

# ---------------------------------------------------------------------------
# Script detection
# ---------------------------------------------------------------------------
# Common Roman-Bangla words, matched as WHOLE words. (The old check matched
# substrings, so "family" contained "ami" and "kind" contained "ki" and
# English speakers got Bangla replies.)
BANGLISH_WORDS = set("""
ami amar amake amr tumi tomar tomake tor tui apni apnar ki keno kemon kamon khub onek ektu
bhalo valo bhallo kharap lagche lage laglo lagtese kichu kichui kotha hobe hoy hoise hoyeche hocche
korbo korchi korte kori korse korsi korechi koro chai chaina nai nei na ache achi acho asi
ekhon ajke aj kal kalke mon kosto koshto chinta bondhu basay basa bari sob shob sobai keu eka
ghum raat rat pari parchi parbo jani jano bujhte bujhi bolo bolte dibo jabo theke sathe jonno
kintu abar emon eta oita shudhu pora porte bhai apu vai mama dost tension lagtese jhamela
hasi kanna valobasi bhalobashi kemne kivabe kothay kokhon keu kono kichukkhon onekdin
er e ta ti te re ra gula guli niye diye dey dise gese gesi gelo holo hoilo korche cholche ashche
ashte jacche achen ke keno din sara protidin matha mathay chap chobi darun peye salam ek duita
raat baje atke fete kaj kaje kotha shono shunbe hok hoye hoyni lagtese lagtase pari parina
naki tobe tai jodi jokhon tokhon ekta ekti amra tomra ora tara oke take tader amader tomader
nanu nani nana dadu dadi chacha khala mama mami bhaiya apa amma abba ammu abbu baba
mara gesen gelen geche gechi gesilo chilo chilam chilen hoilo hoise korlam korlo korsilam
bollo bolse bolechi dekhlam dekhi dekhte khabo khaisi khete ghumabo ghumai uthi uthte bosi
jachhi jacchi jaitesi aschi asbo ashbo thakbo thaki thake parlam parsi lagse laglo valoi bhaloi
nijer nije nijeke upor rag raag boka dilo dilen bokse bokche mone hoise korse shobai sobaike karo
keu kauke bujhina bujhtesi bujhchi parlam pari thik ase accha acha achha hmm haa ji
""".split())


def detect_script(text: str) -> str:
    """Return 'bn' (Bangla script), 'banglish' (Roman Bangla) or 'en'."""
    if not text:
        return "en"
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    bengali = sum(1 for c in letters if "ঀ" <= c <= "৿")
    if bengali / len(letters) >= 0.3:
        return "bn"
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return "en"
    hits = sum(1 for w in words if w in BANGLISH_WORDS)
    # Short messages ("kemon acho") need fewer hits; long ones need a share.
    if hits >= 2 and hits / len(words) >= 0.2:
        return "banglish"
    if len(words) <= 3 and hits >= 1:
        return "banglish"
    return "en"


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_intents(path: Path = INTENTS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class IntentResult:
    intent: str = "other"
    label: str = "Other"
    confidence: float = 0.0
    method: str = "lexical"      # lexical | semantic
    script: str = "en"


# ---------------------------------------------------------------------------
# Lexical detector: character n-gram TF-IDF
# ---------------------------------------------------------------------------
def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").replace("ঁ", "")   # drop ঁ
    t = t.lower()
    # Keep Bangla vowel signs (া ি ে …): they are not "\w" in Python regex,
    # so a plain [^\w\s] filter turned "মামা" into "ম ম".
    t = re.sub(r"[^\w\s\u0980-\u09ff]", " ", t)
    return " ".join(t.split())


def _ngrams(text: str) -> Counter:
    c = Counter()
    for w in _norm(text).split():
        w = f" {w} "
        for n in (2, 3, 4):
            for i in range(len(w) - n + 1):
                c[w[i:i + n]] += 1
    return c


class LexicalIntentMatcher:
    def __init__(self, data: dict, k: int = 2, min_score: float = 0.18,
                 cue_weight: float = 0.3):
        self.k = k
        self.min_score = min_score
        self.cue_weight = cue_weight
        self.cues = CueScorer(data)
        self.labels = {i: v["label"] for i, v in data["intents"].items()}
        docs: List[Tuple[str, Counter]] = []
        for intent, v in data["intents"].items():
            for ex in v["examples"]:
                docs.append((intent, _ngrams(ex)))
        df = Counter()
        for _, c in docs:
            df.update(set(c))
        n = len(docs)
        self.idf = {g: math.log((1 + n) / (1 + d)) + 1.0 for g, d in df.items()}
        self.docs = [(intent, self._vec(c)) for intent, c in docs]

    def _vec(self, counts: Counter) -> Dict[str, float]:
        v = {g: (1 + math.log(cnt)) * self.idf.get(g, 0.0) for g, cnt in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {g: x / norm for g, x in v.items()}

    def scores(self, text: str) -> Dict[str, float]:
        q = self._vec(_ngrams(text))
        per = defaultdict(list)
        for intent, d in self.docs:
            small, big = (q, d) if len(q) < len(d) else (d, q)
            per[intent].append(sum(x * big.get(g, 0.0) for g, x in small.items()))
        return {i: sum(sorted(s)[-self.k:]) / min(self.k, len(s)) for i, s in per.items()}

    def predict(self, text: str) -> Tuple[str, float]:
        sc = _combine(self.scores(text), self.cues.hits(text), self.cue_weight)
        if not sc:
            return "other", 0.0
        best = max(sc, key=sc.get)
        return (best, sc[best]) if sc[best] >= self.min_score else ("other", sc[best])


# ---------------------------------------------------------------------------
# Topic cue words (both detectors add these)
# ---------------------------------------------------------------------------
class CueScorer:
    """Counts topic cue words: ঘুম/ghum/sleep -> sleep, মারা/mara/died -> grief.

    Every cue must start at the beginning of a word, so "মা" (mother) does not
    fire inside "মামা" and "rag" (anger) does not fire inside "ragging".
    Longer cues match word prefixes ("ঘুম" -> ঘুমাতে, "worr" -> worried);
    Latin cues of 1-3 letters must be the whole word ("ex", "ai", "gf").
    Multi-word cues must match whole consecutive words from a word start.
    """

    def __init__(self, data: dict):
        self.rules = {}
        for intent, v in data["intents"].items():
            pats = []
            for cue in v.get("cues", []):
                c = _norm(cue)
                if not c:
                    continue
                latin = all(ord(ch) < 0x0980 for ch in c)
                # Whole-word only: short Latin cues, very short Bangla cues
                # ("মা"), and any cue written with a trailing space ("ma ").
                exact = " " not in c and (cue.endswith(" ") or
                                          (latin and len(c) <= 3) or
                                          (not latin and len(c) <= 2))
                pats.append((c, exact))
            self.rules[intent] = pats

    @staticmethod
    def _match(cue: str, exact: bool, words, padded: str) -> bool:
        if " " in cue:
            return (" " + cue) in padded
        if exact:
            return cue in words
        return any(w.startswith(cue) for w in words)

    def hits(self, text: str) -> Dict[str, int]:
        t = _norm(text)
        words = t.split()
        wset = set(words)
        padded = " " + t + " "
        out = {}
        for intent, pats in self.rules.items():
            n = sum(1 for c, exact in pats
                    if self._match(c, exact, wset if exact else words, padded))
            if n:
                out[intent] = n
        return out


# Feelings vs. situations: "My family is kind but I feel alone" mentions
# family (situation) and loneliness (feeling). The reply should meet the
# feeling first, so when both kinds have cue words, feelings get a nudge.
FEELINGS = {"anxiety", "panic", "loneliness", "sadness", "anger", "self_worth",
            "overthinking", "burnout"}
SITUATIONS = {"family", "relationship", "study_stress", "future_career", "sleep"}


def _combine(base: Dict[str, float], cues: Dict[str, int], weight: float, cap: int = 2,
             feeling_bonus: float = 0.15):
    out = dict(base)
    for intent, n in cues.items():
        out[intent] = out.get(intent, 0.0) + weight * min(n, cap)
    if any(i in FEELINGS for i in cues) and any(i in SITUATIONS for i in cues):
        for i in cues:
            if i in FEELINGS:
                out[i] += feeling_bonus
    return out


# ---------------------------------------------------------------------------
# Semantic detector: centred LaBSE nearest neighbours (optional)
# ---------------------------------------------------------------------------
class SemanticIntentMatcher:
    def __init__(self, data: dict, encode, k: int = 3, min_score: float = 0.25,
                 cue_weight: float = 0.2):
        import numpy as np
        self.k, self.min_score, self.encode = k, min_score, encode
        self.cue_weight = cue_weight
        self.cues = CueScorer(data)
        texts, labels = [], []
        for intent, v in data["intents"].items():
            texts += v["examples"]
            labels += [intent] * len(v["examples"])
        X = np.asarray(encode(texts), dtype="float32")
        self.mu = X.mean(axis=0)
        self.Z = self._centre(X)
        self.labels = np.array(labels)
        self.intents = sorted(set(labels))

    def _centre(self, X):
        import numpy as np
        X = X - self.mu
        n = np.linalg.norm(X, axis=-1, keepdims=True)
        n[n == 0] = 1.0
        return X / n

    def predict(self, text: str) -> Tuple[str, float]:
        import numpy as np
        v = self._centre(np.asarray(self.encode([text]), dtype="float32"))[0]
        sims = self.Z @ v
        base = {i: float(np.sort(sims[self.labels == i])[-self.k:].mean()) for i in self.intents}
        sc = _combine(base, self.cues.hits(text), self.cue_weight)
        best = max(sc, key=sc.get)
        return (best, sc[best]) if sc[best] >= self.min_score else ("other", sc[best])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
_data: Optional[dict] = None
_lexical: Optional[LexicalIntentMatcher] = None
_semantic: Optional[SemanticIntentMatcher] = None
_lock = threading.Lock()


def _ensure_lexical():
    global _data, _lexical
    if _lexical is None:
        with _lock:
            if _lexical is None:
                _data = load_intents()
                _lexical = LexicalIntentMatcher(_data)
    return _lexical


def enable_semantic(encode) -> None:
    """Called once the LaBSE encoder is loaded (see semantic_safety.py)."""
    global _semantic
    _ensure_lexical()
    try:
        _semantic = SemanticIntentMatcher(_data, encode)
    except Exception:
        _semantic = None


def detect(text: str) -> IntentResult:
    """Topic + script for one message. Never raises."""
    script = detect_script(text)
    try:
        lex = _ensure_lexical()
        if _semantic is not None:
            intent, conf = _semantic.predict(text)
            method = "semantic"
        else:
            intent, conf = lex.predict(text)
            method = "lexical"
    except Exception:
        intent, conf, method = "other", 0.0, "lexical"
    label = (_data or {}).get("intents", {}).get(intent, {}).get("label", "Other")
    return IntentResult(intent=intent, label=label, confidence=round(conf, 3),
                        method=method, script=script)


def fallback_reply(intent: str, script: str, turn: int = 0) -> str:
    """A reply written for this topic and script (used when the AI is down)."""
    _ensure_lexical()
    block = (_data["intents"].get(intent) or _data["fallback"])["replies"]
    pool = block.get(script) or block.get("en")
    return pool[turn % len(pool)]


def topic_replies(intent: str, script: str) -> list:
    """All written replies for a topic in this script (empty if unknown)."""
    _ensure_lexical()
    if intent == "other":
        block = _data["fallback"]["replies"]
    else:
        block = (_data["intents"].get(intent) or {}).get("replies") or {}
    return list(block.get(script) or block.get("en") or [])
